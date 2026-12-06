"""US-047: /results never dresses an unmeasured experiment up as a
measured zero. `_views_for` serves null when nothing was measured — no
publications, publications without snapshots, or a latest snapshot that
left views blank — and only measured numbers count toward the sum."""

from fastapi.testclient import TestClient

from deadinternet.api import create_app
from tests.helpers import experiment_body, open_store

NOW = "2026-10-31T12:00:00Z"


def _series(store, niche_id="niche-1", theme_id="history", name="Series"):
    store.upsert_theme(theme_id, "History")
    store.upsert_niche(niche_id, theme_id, name)


def _create_approved(client, experiment_id):
    assert client.post("/experiments", json=experiment_body(id=experiment_id)).status_code == 200
    assert client.post(f"/experiments/{experiment_id}/approve-board").status_code == 200
    assert client.post(f"/experiments/{experiment_id}/render").status_code == 200
    assert client.post(f"/experiments/{experiment_id}/approve", json={"now": NOW}).status_code == 200


def _publish(client, experiment_id, platform="tiktok"):
    posted = client.post(
        f"/experiments/{experiment_id}/publications",
        json={"platform": platform, "account_id": "acct-1", "token": "secret"},
    )
    assert posted.status_code == 200
    return posted.json()


def _results_by_id(client):
    rows = client.get("/results").json()
    return {row["id"]: row for row in rows}


def test_results_serve_null_views_when_nothing_was_measured(tmp_path):
    """A draft with no publications at all reads unmeasured, not 0."""
    store = open_store(tmp_path)
    _series(store)
    with TestClient(create_app(store)) as client:
        assert client.post("/experiments", json=experiment_body(id="exp-bare")).status_code == 200
        by_id = _results_by_id(client)
    assert by_id["exp-bare"]["views"] is None


def test_results_serve_null_views_for_a_publication_without_snapshots(tmp_path):
    store = open_store(tmp_path)
    _series(store)
    with TestClient(create_app(store)) as client:
        _create_approved(client, "exp-unshot")
        _publish(client, "exp-unshot")
        by_id = _results_by_id(client)
    assert by_id["exp-unshot"]["views"] is None


def test_results_keep_a_measured_zero_as_zero(tmp_path):
    store = open_store(tmp_path)
    _series(store)
    with TestClient(create_app(store)) as client:
        _create_approved(client, "exp-zero")
        publication = _publish(client, "exp-zero")
        assert client.post(
            "/snapshots", json={"publication_id": publication["id"], "views": 0}
        ).status_code == 200
        by_id = _results_by_id(client)
    assert by_id["exp-zero"]["views"] == 0


def test_results_count_only_measured_publications_toward_views(tmp_path):
    """One measured publication and one without snapshots: the measured
    number counts, the bare one contributes nothing, and the row stays a
    number."""
    store = open_store(tmp_path)
    _series(store)
    with TestClient(create_app(store)) as client:
        _create_approved(client, "exp-mixed")
        posted = _publish(client, "exp-mixed", platform="tiktok")
        assert client.post(
            "/snapshots", json={"publication_id": posted["id"], "views": 100}
        ).status_code == 200
        assert client.post(
            "/snapshots", json={"publication_id": posted["id"], "views": 400}
        ).status_code == 200
        _publish(client, "exp-mixed", platform="youtube")
        by_id = _results_by_id(client)
    assert by_id["exp-mixed"]["views"] == 400


def test_results_serve_null_views_when_the_latest_snapshot_left_views_blank(tmp_path):
    """US-038: a snapshot with absent views is "not measured". When the
    latest snapshot measured nothing, the row is unmeasured — the older
    100 no longer describes the post."""
    store = open_store(tmp_path)
    _series(store)
    with TestClient(create_app(store)) as client:
        _create_approved(client, "exp-blank")
        publication = _publish(client, "exp-blank")
        assert client.post(
            "/snapshots", json={"publication_id": publication["id"], "views": 100}
        ).status_code == 200
        assert client.post(
            "/snapshots", json={"publication_id": publication["id"]}
        ).status_code == 200
        by_id = _results_by_id(client)
    assert by_id["exp-blank"]["views"] is None
