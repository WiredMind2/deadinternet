import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from deadinternet.__main__ import backup
from deadinternet.api.app import create_app
from deadinternet.domain.experiment import Platform, Publication, PublicationStatus
from deadinternet.store import Store
from tests.helpers import experiment, open_store


def _point_db_at(monkeypatch, tmp_path) -> Path:
    """Point the CLI's database path into the test's temp dir; every
    backup helper re-reads _db_path, so one patch covers them all."""
    db = tmp_path / "data" / "deadinternet.sqlite"
    monkeypatch.setattr("deadinternet.__main__._db_path", lambda: db)
    return db


def _seeded_store(tmp_path) -> Store:
    store = Store(str(tmp_path / "data" / "deadinternet.sqlite"))
    store.upsert_theme("theme-1", "Theme One", "en")
    store.upsert_niche("niche-1", "theme-1", "Niche One")
    store.insert_experiment(experiment())
    store.add_publication(
        Publication(
            id="pub-1",
            experiment_id="exp-1",
            platform=Platform.tiktok,
            account_id="acct-1",
            status=PublicationStatus.posted,
            post_url="https://tiktok.example/acct-1/exp-1",
        )
    )
    store.add_snapshot("pub-1", "2026-01-02T00:00:00Z", 10, 30, 1, 0, None)
    store.add_click("abc")
    store.record_revenue("exp-1", 500, "first payout", "2026-01-03T00:00:00Z")
    store.record_render_start("exp-1", "2026-01-03")
    store.set_setting("render_cap", 3)
    return store


def _sqlite_tables(store) -> set[str]:
    rows = store._conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows} - {"sqlite_sequence"}


def test_backup_snapshots_the_database_and_media(monkeypatch, tmp_path):
    db = _point_db_at(monkeypatch, tmp_path)
    store = _seeded_store(tmp_path)
    store.close()
    media = db.parent / "media"
    media.mkdir()
    (media / "exp-1.mp4").write_bytes(b"mp4-bytes")

    backup()

    snapshots = list((db.parent / "backups").glob("deadinternet-*"))
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    backup_db = snapshot / "deadinternet.sqlite"
    assert backup_db.is_file()
    # The copy is a real database with the lab's rows, not a stray file.
    check = sqlite3.connect(str(backup_db))
    try:
        rows = check.execute("SELECT id FROM experiments").fetchall()
    finally:
        check.close()
    assert ("exp-1",) in rows
    assert (snapshot / "media" / "exp-1.mp4").read_bytes() == b"mp4-bytes"


def test_backup_refuses_without_a_database(monkeypatch, tmp_path, capsys):
    db = _point_db_at(monkeypatch, tmp_path)

    with pytest.raises(SystemExit) as raised:
        backup()

    assert raised.value.code == 1
    assert "no database" in capsys.readouterr().err
    assert not (db.parent / "backups").exists()


def test_backup_keeps_only_the_newest_fourteen(monkeypatch, tmp_path):
    db = _point_db_at(monkeypatch, tmp_path)
    Store(str(db)).close()
    backups = db.parent / "backups"
    backups.mkdir()
    for n in range(1, 17):
        (backups / f"deadinternet-20260101T0000{n:02d}").mkdir()
    # The prune only owns deadinternet-* snapshot dirs.
    (backups / "operator-notes").mkdir()

    backup()

    snapshots = sorted(path.name for path in backups.glob("deadinternet-*"))
    assert len(snapshots) == 14
    assert "deadinternet-20260101T000001" not in snapshots
    assert "deadinternet-20260101T000003" not in snapshots
    assert "deadinternet-20260101T000016" in snapshots
    assert (backups / "operator-notes").is_dir()


def test_export_serves_every_table_and_every_row(tmp_path):
    store = _seeded_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.get("/export")
    assert response.status_code == 200
    body = response.json()
    # Coverage is judged against the live schema: a table the lab keeps
    # but the export forgets would make a rebuild impossible.
    assert set(body) == _sqlite_tables(store)
    for name in (
        "experiments",
        "publications",
        "clicks",
        "snapshots",
        "revenue_ledger",
        "settings",
        "render_starts",
    ):
        assert name in set(body)
    for table in body:
        count = store._conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
        assert len(body[table]) == count, table
    assert [row["id"] for row in body["experiments"]] == ["exp-1"]
    assert body["clicks"][0]["tracking_code"] == "abc"
    assert body["revenue_ledger"][0]["amount_cents"] == 500
    assert body["snapshots"][0]["shares"] is None  # US-038: not-measured stays absent
    assert body["publications"][0]["post_url"] == "https://tiktok.example/acct-1/exp-1"
    assert ("render_cap", "3") in {
        (row["key"], row["value"]) for row in body["settings"]
    }
    assert len(body["render_starts"]) == 1
    store.close()


def test_export_refuses_when_the_database_file_is_missing(tmp_path):
    store = open_store(tmp_path)
    app = create_app(store)
    # A file can vanish under a running server (moved, unmounted); the
    # route must say so instead of exporting a half-empty document.
    store.path = str(tmp_path / "ghost.sqlite")
    with TestClient(app) as client:
        response = client.get("/export")
    assert response.status_code == 503
    assert "missing" in response.json()["detail"]
    store.close()
