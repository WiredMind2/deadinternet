"""SQLite persistence for experiments, posts, and catalog rows."""

from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from deadinternet.domain.experiment import (
    Affiliate,
    AvatarStyle,
    Experiment,
    FacelessStyle,
    FactorDiff,
    Look,
    Money,
    Niche,
    OwnOffer,
    Platform,
    PlatformPayout,
    Publication,
    PublicationStatus,
    Status,
    Style,
    Theme,
)
from deadinternet.domain.proposal import Catalog, mint_tracking_code

_SCHEMA = """
CREATE TABLE IF NOT EXISTS themes (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    language TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS niches (
    id TEXT PRIMARY KEY,
    theme_id TEXT NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS presenters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    merchant TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    handle TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hooks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    id TEXT PRIMARY KEY,
    niche_id TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    hook_id TEXT NOT NULL,
    script TEXT NOT NULL,
    caption TEXT NOT NULL,
    style_json TEXT NOT NULL,
    money_json TEXT NOT NULL,
    status TEXT NOT NULL,
    length_sec INTEGER NOT NULL,
    proposal_id TEXT,
    approved_at TEXT,
    first_posted_at TEXT,
    measurement_window_days INTEGER NOT NULL,
    file_path TEXT,
    render_error TEXT,
    language TEXT NOT NULL,
    clicks INTEGER NOT NULL DEFAULT 0,
    revenue_cents INTEGER NOT NULL DEFAULT 0,
    board_hash TEXT,
    parent_ids_json TEXT,
    factor_diffs_json TEXT
);

CREATE TABLE IF NOT EXISTS render_starts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    experiment_id TEXT NOT NULL,
    day TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS render_starts_day ON render_starts (day);

CREATE TABLE IF NOT EXISTS publications (
    id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    account_id TEXT NOT NULL,
    status TEXT NOT NULL,
    post_url TEXT,
    error TEXT,
    payout_cents INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS publications_experiment_post_url
ON publications (experiment_id, post_url)
WHERE post_url IS NOT NULL;

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    publication_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    views INTEGER,
    watch_time_seconds INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER
);

CREATE TABLE IF NOT EXISTS revenue_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    experiment_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reverses_entry_id INTEGER
);

CREATE INDEX IF NOT EXISTS revenue_ledger_experiment ON revenue_ledger (experiment_id);

CREATE TABLE IF NOT EXISTS clicks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tracking_code TEXT NOT NULL,
    experiment_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS clicks_experiment ON clicks (experiment_id);

CREATE TABLE IF NOT EXISTS tracking_codes (
    tracking_code TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL UNIQUE
);
"""

# US-041: every table GET /export serves, in rebuild order. The allowlist
# keeps export_rows a read-only dump of known tables, like _ids above.
_EXPORT_TABLES = (
    "themes",
    "niches",
    "presenters",
    "voices",
    "offers",
    "accounts",
    "hooks",
    "settings",
    "experiments",
    "render_starts",
    "publications",
    "snapshots",
    "revenue_ledger",
    "clicks",
    "tracking_codes",
)


def _dump_style(style: Style) -> str:
    if isinstance(style, FacelessStyle):
        payload: dict[str, str] = {
            "kind": style.kind,
            "look": style.look.value,
            "voice_id": style.voice_id,
            "caption_style": style.caption_style,
        }
    elif isinstance(style, AvatarStyle):
        payload = {
            "kind": style.kind,
            "presenter_id": style.presenter_id,
            "voice_id": style.voice_id,
        }
    else:
        raise TypeError(f"unknown style {type(style)!r}")
    return json.dumps(payload)


def _load_style(payload: str) -> Style:
    raw = json.loads(payload)
    kind = raw["kind"]
    if kind == "faceless":
        return FacelessStyle(
            look=Look(raw["look"]),
            voice_id=raw["voice_id"],
            caption_style=raw["caption_style"],
        )
    if kind == "avatar":
        return AvatarStyle(presenter_id=raw["presenter_id"], voice_id=raw["voice_id"])
    raise ValueError(f"unknown style {kind}")


def _dump_money(money: Money) -> str:
    if isinstance(money, Affiliate):
        payload: dict[str, str] = {
            "kind": money.kind,
            "tracking_code": money.tracking_code,
            "merchant": money.merchant,
        }
    elif isinstance(money, PlatformPayout):
        payload = {"kind": money.kind, "platform": money.platform.value}
    elif isinstance(money, OwnOffer):
        payload = {
            "kind": money.kind,
            "tracking_code": money.tracking_code,
            "offer_url": money.offer_url,
        }
    else:
        raise TypeError(f"unknown money path {type(money)!r}")
    return json.dumps(payload)


def _load_money(payload: str) -> Money:
    raw = json.loads(payload)
    kind = raw["kind"]
    if kind == "affiliate":
        return Affiliate(tracking_code=raw["tracking_code"], merchant=raw["merchant"])
    if kind == "platform_payout":
        return PlatformPayout(platform=Platform(raw["platform"]))
    if kind == "own_offer":
        return OwnOffer(tracking_code=raw["tracking_code"], offer_url=raw["offer_url"])
    raise ValueError(f"unknown money path {kind}")


def _platform_text(platform: Platform | str) -> str:
    if isinstance(platform, Platform):
        return platform.value
    return str(platform)


def _dump_factor_diffs(diffs: tuple[FactorDiff, ...]) -> str:
    return json.dumps(
        [
            {"field": diff.field, "parent_value": diff.parent_value, "next_value": diff.next_value}
            for diff in diffs
        ]
    )


def _load_factor_diffs(payload: str | None) -> tuple[FactorDiff, ...]:
    if not payload:
        return ()
    return tuple(FactorDiff(**item) for item in json.loads(payload))


def _load_parent_ids(payload: str | None) -> tuple[str, ...]:
    if not payload:
        return ()
    return tuple(str(item) for item in json.loads(payload))


# US-042: one click per visitor per code per half hour counts; later hits
# from the same visitor still redirect and land in the log uncounted.
_DEDUPE_WINDOW = timedelta(minutes=30)


def _parse_iso(value: str) -> datetime | None:
    """The one parse the API (api.app._parse_iso) applies to stored
    timestamps, copied rather than imported so the store layer does not
    pull FastAPI in. A value without an offset reads as UTC."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _canonical_time(moment: datetime) -> str:
    """Whole-second UTC Z-form — the shape the API writes for new
    snapshots (api.app's /snapshots route), so ORDER BY captured_at is
    true time order."""
    return (
        moment.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _experiment_values(experiment: Experiment) -> tuple:
    return (
        experiment.id,
        experiment.niche_id,
        experiment.hypothesis,
        experiment.hook_id,
        experiment.script,
        experiment.caption,
        _dump_style(experiment.style),
        _dump_money(experiment.money),
        experiment.status.value,
        experiment.length_sec,
        experiment.proposal_id,
        experiment.approved_at,
        experiment.first_posted_at,
        experiment.measurement_window_days,
        experiment.file_path,
        experiment.render_error,
        experiment.language,
        experiment.clicks,
        experiment.revenue_cents,
        experiment.board_hash,
        json.dumps(list(experiment.parent_ids)),
        _dump_factor_diffs(experiment.factor_diffs),
    )


def _experiment_from_row(row: sqlite3.Row) -> Experiment:
    return Experiment(
        id=row["id"],
        niche_id=row["niche_id"],
        hypothesis=row["hypothesis"],
        hook_id=row["hook_id"],
        script=row["script"],
        caption=row["caption"],
        style=_load_style(row["style_json"]),
        money=_load_money(row["money_json"]),
        status=Status(row["status"]),
        length_sec=row["length_sec"],
        proposal_id=row["proposal_id"],
        approved_at=row["approved_at"],
        first_posted_at=row["first_posted_at"],
        measurement_window_days=row["measurement_window_days"],
        file_path=row["file_path"],
        render_error=row["render_error"],
        language=row["language"],
        clicks=row["clicks"],
        revenue_cents=row["revenue_cents"],
        board_hash=row["board_hash"],
        parent_ids=_load_parent_ids(row["parent_ids_json"]),
        factor_diffs=_load_factor_diffs(row["factor_diffs_json"]),
    )


def _publication_values(publication: Publication) -> tuple:
    return (
        publication.id,
        publication.experiment_id,
        publication.platform.value,
        publication.account_id,
        publication.status.value,
        publication.post_url,
        publication.error,
        publication.payout_cents,
    )


def _publication_from_row(row: sqlite3.Row) -> Publication:
    return Publication(
        id=row["id"],
        experiment_id=row["experiment_id"],
        platform=Platform(row["platform"]),
        account_id=row["account_id"],
        status=PublicationStatus(row["status"]),
        post_url=row["post_url"],
        error=row["error"],
        payout_cents=row["payout_cents"],
    )


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # The raised busy timeout lets the admin and public processes queue
        # on one file through a simultaneous boot (US-048) or a click burst
        # instead of failing at SQLite's 5s default.
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        if path != ":memory:":
            # WAL is a property of the file, so the reopened connections the
            # apps use (api.app._share_sqlite) stay in it too: readers no
            # longer block the other process's writer.
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._migrate_legacy_niches()
        self._conn.executescript(_SCHEMA)
        self._ensure_board_hash()
        self._ensure_lineage()
        self._ensure_first_posted_at()
        self._ensure_unique_tracking_codes()
        self._ensure_click_log()
        self._ensure_reversal_link()
        self._ensure_nullable_snapshot_counts()
        self._ensure_snapshot_time_order()
        self._ensure_tracking_code_index()
        self._ensure_click_audit()
        self._ensure_click_salt()

    @contextmanager
    def _locked_write(self):
        """One read+write unit under SQLite's write lock (US-048).

        Python's sqlite3 legacy transaction control opens the transaction
        at the first DML statement, so a plain `with self._conn:` block
        runs its reads in autocommit first. Two processes booting together
        against one file would both read the same pre-migration state and
        both write it. BEGIN IMMEDIATE takes the write lock before the
        first read instead: the second process waits out the first's
        commit and then reads the settled state. Never call _write or
        set_setting inside — they commit the transaction themselves.

        A transaction already open at entry is rolled back first (review
        fix): a legacy-path write (execute + commit) that failed on
        SQLITE_BUSY after its implicit BEGIN leaves the transaction open,
        and without this rollback every later locked unit would die on
        "cannot start a transaction within a transaction". The abandoned
        unit's uncommitted work is discarded with it — it was already
        given up by whatever failed.
        """
        if self._conn.in_transaction:
            self._conn.rollback()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.rollback()
            raise
        else:
            self._conn.commit()

    def _ensure_click_log(self) -> None:
        """US-025: the counter and the log must agree. Clicks recorded before
        the log existed have no rows; each missing row is backfilled as one
        synthetic click stamped at migration time, so the counter always
        equals the log count without touching the counter. The read and the
        backfill are one unit under the write lock (US-048): a second
        process booting alongside waits and sees the first's rows instead
        of reading the same pre-backfill state and double-inserting.
        Idempotent."""
        with self._locked_write():
            stamp = datetime.now(timezone.utc).isoformat()
            for row in self._conn.execute(
                """
                SELECT id,
                       json_extract(money_json, '$.tracking_code') AS code,
                       clicks
                FROM experiments
                """
            ).fetchall():
                logged = self._conn.execute(
                    "SELECT COUNT(*) AS n FROM clicks WHERE experiment_id = ?",
                    (row["id"],),
                ).fetchone()["n"]
                missing = int(row["clicks"]) - int(logged)
                if missing > 0:
                    self._conn.executemany(
                        "INSERT INTO clicks (tracking_code, experiment_id, created_at) VALUES (?, ?, ?)",
                        ((row["code"] or "", row["id"], stamp),) * missing,
                    )

    def close(self) -> None:
        """Tests close their stores so no sqlite handle outlives them; the
        app itself shares one long-lived connection."""
        self._conn.close()

    def _column_names(self, table: str) -> set[str]:
        row = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        if row is None:
            return set()
        info = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {item["name"] for item in info}

    def _migrate_legacy_niches(self) -> None:
        if "language" not in self._column_names("niches"):
            return
        with self._conn:
            self._conn.execute("ALTER TABLE niches RENAME TO themes")
            self._conn.execute(
                """
                CREATE TABLE niches (
                    id TEXT PRIMARY KEY,
                    theme_id TEXT NOT NULL,
                    name TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                INSERT INTO niches (id, theme_id, name)
                SELECT id, id, name FROM themes
                """
            )

    def _ensure_board_hash(self) -> None:
        columns = self._column_names("experiments")
        if columns and "board_hash" not in columns:
            self._conn.execute("ALTER TABLE experiments ADD COLUMN board_hash TEXT")
            self._conn.commit()

    def _ensure_lineage(self) -> None:
        """US-031: rows saved before lineage existed read back with no
        parents and no factor diffs. Idempotent."""
        columns = self._column_names("experiments")
        if not columns:
            return
        if "parent_ids_json" not in columns:
            self._conn.execute("ALTER TABLE experiments ADD COLUMN parent_ids_json TEXT")
            self._conn.commit()
        if "factor_diffs_json" not in columns:
            self._conn.execute("ALTER TABLE experiments ADD COLUMN factor_diffs_json TEXT")
            self._conn.commit()

    def _ensure_reversal_link(self) -> None:
        """US-037: ledger rows saved before reversals existed read back
        with no link. Idempotent."""
        columns = self._column_names("revenue_ledger")
        if not columns:
            return
        if "reverses_entry_id" not in columns:
            self._conn.execute("ALTER TABLE revenue_ledger ADD COLUMN reverses_entry_id INTEGER")
            self._conn.commit()

    def _ensure_first_posted_at(self) -> None:
        """US-035: the measurement window anchors to the first post, and
        the stamp is the server's. Rows saved before the stamp existed
        read back with none, so their window falls back to approved_at.
        Idempotent."""
        columns = self._column_names("experiments")
        if not columns:
            return
        if "first_posted_at" not in columns:
            self._conn.execute("ALTER TABLE experiments ADD COLUMN first_posted_at TEXT")
            self._conn.commit()

    def _ensure_nullable_snapshot_counts(self) -> None:
        """US-038: a blank count is absent (NULL), never a measured zero.
        SQLite cannot drop NOT NULL with ALTER, so a legacy snapshots table
        is rebuilt once with nullable counts. Recorded zeros keep their
        meaning — a stored 0 was what the operator sent at the time.
        Idempotent."""
        columns = self._column_names("snapshots")
        if not columns:
            return
        counts = ("views", "watch_time_seconds", "likes", "comments", "shares")
        info = self._conn.execute("PRAGMA table_info(snapshots)").fetchall()
        if all(not row["notnull"] for row in info if row["name"] in counts):
            return
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE snapshots_upgrade (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    publication_id TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    views INTEGER,
                    watch_time_seconds INTEGER,
                    likes INTEGER,
                    comments INTEGER,
                    shares INTEGER
                )
                """
            )
            self._conn.execute(
                """
                INSERT INTO snapshots_upgrade (
                    id, publication_id, captured_at, views, watch_time_seconds,
                    likes, comments, shares
                )
                SELECT id, publication_id, captured_at, views, watch_time_seconds,
                       likes, comments, shares
                FROM snapshots
                """
            )
            self._conn.execute("DROP TABLE snapshots")
            self._conn.execute("ALTER TABLE snapshots_upgrade RENAME TO snapshots")

    def _ensure_unique_tracking_codes(self) -> None:
        """One video, one code (US-024).

        A legacy database may already hold duplicate codes. No row is
        deleted: the earliest row keeps the code and every later duplicate
        is renamed with a `-2`/`-3` suffix, then a unique index refuses any
        new duplicate at the store level. An empty code means "no tracking"
        and never takes part. Each rename is recorded under the
        `tracking_code_renames` settings key (US-039) so the upgrade never
        silently re-credits a published /r/{old} link. The duplicate scan
        and the renames are one unit under the write lock (US-048): two
        processes booting together cannot both read the duplicates and mint
        a second rename or a doubled log entry.
        """
        with self._locked_write():
            rows = self._conn.execute(
                """
                SELECT rowid AS rid, id, json_extract(money_json, '$.tracking_code') AS code
                FROM experiments
                WHERE json_extract(money_json, '$.tracking_code') IS NOT NULL
                  AND json_extract(money_json, '$.tracking_code') != ''
                ORDER BY rowid
                """
            ).fetchall()
            taken = {row["code"] for row in rows}
            kept: set[str] = set()
            renames: list[tuple[int, str, str, str]] = []
            for row in rows:
                code = row["code"]
                if code in kept:
                    fresh = mint_tracking_code(code, taken)
                    taken.add(fresh)
                    renames.append((row["rid"], row["id"], code, fresh))
                    continue
                kept.add(code)
            for rid, _experiment_id, _old, fresh in renames:
                self._conn.execute(
                    """
                    UPDATE experiments
                    SET money_json = json_set(money_json, '$.tracking_code', ?)
                    WHERE rowid = ?
                    """,
                    (fresh, rid),
                )
            if renames:
                # Same transaction as the renames themselves: the log lands
                # with the codes it describes, or neither does.
                recorded = self.get_setting("tracking_code_renames") or []
                recorded.extend(
                    {"experiment_id": experiment_id, "old_code": old, "new_code": fresh}
                    for _rid, experiment_id, old, fresh in renames
                )
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    ("tracking_code_renames", json.dumps(recorded)),
                )
            self._conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS experiments_tracking_code
                ON experiments (json_extract(money_json, '$.tracking_code'))
                WHERE json_extract(money_json, '$.tracking_code') IS NOT NULL
                  AND json_extract(money_json, '$.tracking_code') != ''
                """
            )

    def _ensure_snapshot_time_order(self) -> None:
        """US-048: legacy captured_at values sort as raw strings, so mixed
        offsets and space separators misorder the history and leave the
        latest snapshot — the /results "latest views" — stale. Every
        parseable value is rewritten to the canonical UTC Z-form the API
        writes for new snapshots, which sorts lexicographically in true
        time order. A value that cannot be parsed keeps its stored form —
        no knowable time may be invented for it — and list_snapshots sorts
        such rows before every canonical row, at the oldest end of the
        history, so one of them can never read as the latest. The read and
        the rewrite are one unit under the write lock (US-048). Idempotent."""
        with self._locked_write():
            rows = self._conn.execute(
                "SELECT id, captured_at FROM snapshots"
            ).fetchall()
            updates = []
            for row in rows:
                parsed = _parse_iso(row["captured_at"])
                if parsed is None:
                    continue
                canonical = _canonical_time(parsed)
                if canonical != row["captured_at"]:
                    updates.append((canonical, row["id"]))
            if updates:
                self._conn.executemany(
                    "UPDATE snapshots SET captured_at = ? WHERE id = ?", updates
                )

    def _ensure_tracking_code_index(self) -> None:
        """US-042: code lookups resolve through the tracking_codes table —
        one row per code, kept in step by insert_experiment and
        save_experiment on every money write. Boot rebuilds it from
        money_json under the write lock, so a file upgraded from before the
        table existed is backfilled and any drift is healed; the US-024
        dedupe has already made the codes unique, so the rebuild cannot
        clash. Idempotent."""
        with self._locked_write():
            self._conn.execute("DELETE FROM tracking_codes")
            self._conn.execute(
                """
                INSERT INTO tracking_codes (tracking_code, experiment_id)
                SELECT json_extract(money_json, '$.tracking_code'), id
                FROM experiments
                WHERE json_extract(money_json, '$.tracking_code') IS NOT NULL
                  AND json_extract(money_json, '$.tracking_code') != ''
                """
            )

    def _ensure_click_audit(self) -> None:
        """US-042: the dedupe needs a salted visitor hash and the user agent
        on every log row, and an uncounted hit must be visible as such.
        Legacy rows read back with no hash or agent and counted=1, so every
        pre-existing row keeps its meaning. Column checks run inside the
        write lock (US-048): two processes booting together cannot both
        ALTER the same column. Idempotent.

        The dedupe index is created here rather than in _SCHEMA because the
        legacy columns it names do not exist until the ALTERs above have
        run — _SCHEMA executes before them, so an index there would fail
        every legacy boot with "no such column: ip_hash".
        """
        with self._locked_write():
            columns = self._column_names("clicks")
            if not columns:
                return
            if "ip_hash" not in columns:
                self._conn.execute("ALTER TABLE clicks ADD COLUMN ip_hash TEXT")
            if "user_agent" not in columns:
                self._conn.execute("ALTER TABLE clicks ADD COLUMN user_agent TEXT")
            if "counted" not in columns:
                self._conn.execute(
                    "ALTER TABLE clicks ADD COLUMN counted INTEGER NOT NULL DEFAULT 1"
                )
            # The per-hit dedupe query filters (tracking_code, ip_hash,
            # created_at) inside the write lock on every public hit; the
            # index keeps that a seek instead of a full scan of the log.
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS clicks_dedupe
                ON clicks (tracking_code, ip_hash, created_at)
                """
            )

    def _ensure_click_salt(self) -> None:
        """US-042: the public app hashes visitor IPs with a per-lab random
        salt, so the dedupe key is stable across boots without the store
        ever holding a raw address. Generated once and persisted under the
        `click_ip_salt` settings key; the boot that finds no salt wins the
        write lock and mints it, and a boot racing alongside keeps that
        value instead of writing its own. self.click_salt caches it for the
        hit path."""
        salt = self.get_setting("click_ip_salt")
        if not salt:
            with self._locked_write():
                salt = self.get_setting("click_ip_salt")
                if not salt:
                    salt = secrets.token_hex(16)
                    self._conn.execute(
                        """
                        INSERT INTO settings (key, value) VALUES (?, ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        ("click_ip_salt", json.dumps(salt)),
                    )
        self.click_salt = salt

    def _sync_tracking_code(self, experiment_id: str, money: Money) -> None:
        """Point the tracking_codes index at this row's current code, or
        drop its row when the money path carries none. Called inside the
        same locked transaction as the money_json write, so the index can
        never disagree with the experiments table."""
        code = money.tracking_code if isinstance(money, (Affiliate, OwnOffer)) else None
        self._conn.execute(
            "DELETE FROM tracking_codes WHERE experiment_id = ?", (experiment_id,)
        )
        if code:
            self._conn.execute(
                "INSERT INTO tracking_codes (tracking_code, experiment_id) VALUES (?, ?)",
                (code, experiment_id),
            )

    def upsert_theme(self, id: str, name: str, language: str = "en") -> None:
        self._write(
            """
            INSERT INTO themes (id, name, language) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                language = excluded.language
            """,
            (id, name, language),
        )

    def upsert_niche(self, id: str, theme_id: str, name: str) -> None:
        if self.get_theme(theme_id) is None:
            raise KeyError(theme_id)
        self._write(
            """
            INSERT INTO niches (id, theme_id, name) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                theme_id = excluded.theme_id,
                name = excluded.name
            """,
            (id, theme_id, name),
        )

    def get_theme(self, id: str) -> Theme | None:
        row = self._conn.execute(
            "SELECT id, name, language FROM themes WHERE id = ?",
            (id,),
        ).fetchone()
        if row is None:
            return None
        return Theme(id=row["id"], name=row["name"], language=row["language"])

    def list_themes(self) -> list[Theme]:
        rows = self._conn.execute(
            "SELECT id, name, language FROM themes ORDER BY id"
        ).fetchall()
        return [Theme(id=row["id"], name=row["name"], language=row["language"]) for row in rows]

    def get_niche(self, id: str) -> Niche | None:
        row = self._conn.execute(
            "SELECT id, theme_id, name FROM niches WHERE id = ?",
            (id,),
        ).fetchone()
        if row is None:
            return None
        return Niche(id=row["id"], theme_id=row["theme_id"], name=row["name"])

    def list_niches(self) -> list[Niche]:
        rows = self._conn.execute(
            "SELECT id, theme_id, name FROM niches ORDER BY id"
        ).fetchall()
        return [
            Niche(id=row["id"], theme_id=row["theme_id"], name=row["name"]) for row in rows
        ]

    def upsert_presenter(self, id: str, name: str, provider: str) -> None:
        self._write(
            """
            INSERT INTO presenters (id, name, provider) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                provider = excluded.provider
            """,
            (id, name, provider),
        )

    def upsert_voice(self, id: str, name: str, provider: str) -> None:
        self._write(
            """
            INSERT INTO voices (id, name, provider) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                provider = excluded.provider
            """,
            (id, name, provider),
        )

    def upsert_offer(self, id: str, name: str, url: str, merchant: str = "") -> None:
        # An empty url never erases a url an operator already saved.
        self._write(
            """
            INSERT INTO offers (id, name, url, merchant) VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                url = CASE WHEN excluded.url = '' THEN offers.url ELSE excluded.url END,
                merchant = excluded.merchant
            """,
            (id, name, url, merchant),
        )

    def get_offer(self, id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT id, name, url, merchant FROM offers WHERE id = ?", (id,)
        ).fetchone()
        return dict(row) if row else None

    def upsert_account(self, id: str, platform: Platform | str, handle: str) -> None:
        self._write(
            """
            INSERT INTO accounts (id, platform, handle) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                platform = excluded.platform,
                handle = excluded.handle
            """,
            (id, _platform_text(platform), handle),
        )

    def upsert_hook(self, id: str, name: str) -> None:
        self._write(
            """
            INSERT INTO hooks (id, name) VALUES (?, ?)
            ON CONFLICT(id) DO UPDATE SET name = excluded.name
            """,
            (id, name),
        )

    def set_setting(self, key: str, value: Any) -> None:
        self._write(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, json.dumps(value)),
        )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            return default
        return json.loads(row["value"])

    def insert_experiment(self, experiment: Experiment) -> None:
        with self._locked_write():
            self._conn.execute(
                """
                INSERT INTO experiments (
                    id, niche_id, hypothesis, hook_id, script, caption,
                    style_json, money_json, status, length_sec,
                    proposal_id, approved_at, first_posted_at, measurement_window_days,
                    file_path, render_error, language, clicks, revenue_cents, board_hash,
                    parent_ids_json, factor_diffs_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _experiment_values(experiment),
            )
            self._sync_tracking_code(experiment.id, experiment.money)

    def get_experiment(self, id: str) -> Experiment:
        row = self._conn.execute(
            "SELECT * FROM experiments WHERE id = ?",
            (id,),
        ).fetchone()
        if row is None:
            raise KeyError(id)
        return _experiment_from_row(row)

    def save_experiment(self, experiment: Experiment) -> None:
        # clicks and revenue_cents are owned by add_click and
        # record_revenue alone: a save from a stale in-memory copy must
        # never erase them.
        self._require_experiment(experiment.id)
        with self._locked_write():
            self._conn.execute(
                """
                UPDATE experiments SET
                    niche_id = ?,
                    hypothesis = ?,
                    hook_id = ?,
                    script = ?,
                    caption = ?,
                    style_json = ?,
                    money_json = ?,
                    status = ?,
                    length_sec = ?,
                    proposal_id = ?,
                    approved_at = ?,
                    first_posted_at = ?,
                    measurement_window_days = ?,
                    file_path = ?,
                    render_error = ?,
                    language = ?,
                    board_hash = ?,
                    parent_ids_json = ?,
                    factor_diffs_json = ?
                WHERE id = ?
                """,
                (
                    experiment.niche_id,
                    experiment.hypothesis,
                    experiment.hook_id,
                    experiment.script,
                    experiment.caption,
                    _dump_style(experiment.style),
                    _dump_money(experiment.money),
                    experiment.status.value,
                    experiment.length_sec,
                    experiment.proposal_id,
                    experiment.approved_at,
                    experiment.first_posted_at,
                    experiment.measurement_window_days,
                    experiment.file_path,
                    experiment.render_error,
                    experiment.language,
                    experiment.board_hash,
                    json.dumps(list(experiment.parent_ids)),
                    _dump_factor_diffs(experiment.factor_diffs),
                    experiment.id,
                ),
            )
            self._sync_tracking_code(experiment.id, experiment.money)

    def list_experiments(self) -> list[Experiment]:
        rows = self._conn.execute(
            "SELECT * FROM experiments ORDER BY rowid"
        ).fetchall()
        return [_experiment_from_row(row) for row in rows]

    def renders_started_today(self, day: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM render_starts WHERE day = ?",
            (day,),
        ).fetchone()
        return int(row["n"])

    def record_render_start(self, experiment_id: str, day: str) -> None:
        self._write(
            "INSERT INTO render_starts (experiment_id, day) VALUES (?, ?)",
            (experiment_id, day),
        )

    def add_publication(self, publication: Publication) -> Publication:
        if publication.post_url is not None:
            existing = self.publication_by_url(publication.experiment_id, publication.post_url)
            if existing is not None:
                return existing
        try:
            self._conn.execute(
                """
                INSERT INTO publications (
                    id, experiment_id, platform, account_id, status,
                    post_url, error, payout_cents
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _publication_values(publication),
            )
        except sqlite3.IntegrityError:
            self._conn.rollback()
            if publication.post_url is not None:
                existing = self.publication_by_url(
                    publication.experiment_id, publication.post_url
                )
                if existing is not None:
                    return existing
            raise
        self._conn.commit()
        return publication

    def publication_by_url(self, experiment_id: str, url: str) -> Publication | None:
        row = self._conn.execute(
            """
            SELECT * FROM publications
            WHERE experiment_id = ? AND post_url = ?
            """,
            (experiment_id, url),
        ).fetchone()
        if row is None:
            return None
        return _publication_from_row(row)

    def list_publications(self, experiment_id: str) -> list[Publication]:
        rows = self._conn.execute(
            """
            SELECT * FROM publications
            WHERE experiment_id = ?
            ORDER BY rowid
            """,
            (experiment_id,),
        ).fetchall()
        return [_publication_from_row(row) for row in rows]

    def save_publication(self, publication: Publication) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM publications WHERE id = ?",
            (publication.id,),
        ).fetchone()
        if row is None:
            raise KeyError(publication.id)
        try:
            self._write(
                """
                UPDATE publications SET
                    experiment_id = ?,
                    platform = ?,
                    account_id = ?,
                    status = ?,
                    post_url = ?,
                    error = ?,
                    payout_cents = ?
                WHERE id = ?
                """,
                _publication_values(publication)[1:] + (publication.id,),
            )
        except sqlite3.IntegrityError:
            self._conn.rollback()
            raise

    def add_snapshot(
        self,
        publication_id: str,
        captured_at: str,
        views: int | None,
        watch_time_seconds: int | None,
        likes: int | None,
        comments: int | None,
        shares: int | None,
    ) -> None:
        """Insert one snapshot. A count of None is "not measured" and is
        stored absent (US-038); a real 0 stays a measured 0. captured_at is
        stored in canonical UTC Z-form (US-048) so string order stays time
        order; a value the clock cannot read is kept as sent and sorts at
        the oldest end of the history."""
        parsed = _parse_iso(captured_at)
        stored = _canonical_time(parsed) if parsed is not None else captured_at
        self._write(
            """
            INSERT INTO snapshots (
                publication_id, captured_at, views, watch_time_seconds,
                likes, comments, shares
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                publication_id,
                stored,
                views,
                watch_time_seconds,
                likes,
                comments,
                shares,
            ),
        )

    def list_snapshots(self, publication_id: str) -> list[dict]:
        # The canonical Z-form (US-048) sorts lexicographically in true time
        # order. The GLOB guard splits off any value that is not in that
        # shape (a legacy row the clock cannot read): such rows sort before
        # every canonical one, at the oldest end, so snapshots[-1] — the
        # "latest" the results page reports — is always the newest row with
        # a knowable time.
        rows = self._conn.execute(
            """
            SELECT publication_id, captured_at, views, watch_time_seconds,
                   likes, comments, shares
            FROM snapshots
            WHERE publication_id = ?
            ORDER BY (captured_at GLOB
                      '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'),
                     captured_at,
                     id
            """,
            (publication_id,),
        ).fetchall()
        return [
            {
                "publication_id": row["publication_id"],
                "captured_at": row["captured_at"],
                "views": row["views"],
                "watch_time_seconds": row["watch_time_seconds"],
                "likes": row["likes"],
                "comments": row["comments"],
                "shares": row["shares"],
            }
            for row in rows
        ]

    def add_click(
        self,
        tracking_code: str,
        ip_hash: str | None = None,
        user_agent: str | None = None,
    ) -> int:
        """Count one click and append its log row in a single transaction.

        The code resolves through the tracking_codes index (US-042), not a
        scan of every experiment's money_json, and the whole unit — lookup,
        dedupe check, counter, log row — runs under the write lock. With
        ip_hash set (the public app's path), a hit from the same visitor on
        the same code within _DEDUPE_WINDOW still gets its log row for
        audit (salted hash and user agent) but is marked counted=0 and
        moves no counter, so the counter always equals the number of
        counted log rows (US-025). The plain path (the admin app) counts
        every hit. If the INSERT throws, the counter UPDATE rolls back with
        it instead of waiting in an open transaction for the next write to
        commit it.
        """
        with self._locked_write():
            found = self._conn.execute(
                "SELECT experiment_id FROM tracking_codes WHERE tracking_code = ?",
                (tracking_code,),
            ).fetchone()
            if found is None:
                raise KeyError(tracking_code)
            experiment_id = found["experiment_id"]
            now = datetime.now(timezone.utc)
            counted = 1
            if ip_hash is not None:
                cutoff = (now - _DEDUPE_WINDOW).isoformat()
                recent = self._conn.execute(
                    """
                    SELECT 1 FROM clicks
                    WHERE tracking_code = ? AND ip_hash = ? AND created_at >= ?
                    LIMIT 1
                    """,
                    (tracking_code, ip_hash, cutoff),
                ).fetchone()
                if recent is not None:
                    counted = 0
            total: int | None = None
            if counted:
                cur = self._conn.execute(
                    """
                    UPDATE experiments SET clicks = clicks + 1
                    WHERE id = ?
                    RETURNING clicks
                    """,
                    (experiment_id,),
                )
                total = int(cur.fetchone()["clicks"])
            self._conn.execute(
                """
                INSERT INTO clicks (
                    tracking_code, experiment_id, created_at, ip_hash, user_agent, counted
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tracking_code, experiment_id, now.isoformat(), ip_hash, user_agent, counted),
            )
        if total is None:
            # An uncounted hit: the counter stands still, and the response
            # echoes the total as it is.
            total = int(
                self._conn.execute(
                    "SELECT clicks FROM experiments WHERE id = ?", (experiment_id,)
                ).fetchone()["clicks"]
            )
        return total

    def experiment_id_for_code(self, code: str) -> str | None:
        """The experiment whose money_json carries this tracking code, found
        through the tracking_codes index (US-042) instead of a scan over
        every experiment. None when no row holds the code."""
        row = self._conn.execute(
            "SELECT experiment_id FROM tracking_codes WHERE tracking_code = ?",
            (code,),
        ).fetchone()
        if row is None:
            return None
        return str(row["experiment_id"])

    def list_click_times(self, experiment_id: str) -> list[str]:
        """Timestamps of every counted logged click for one experiment,
        oldest first. Uncounted rows (US-042's dedupe) stay in the log for
        audit but never enter the window math, so this list and the counter
        keep agreeing (US-025)."""
        rows = self._conn.execute(
            """
            SELECT created_at FROM clicks
            WHERE experiment_id = ? AND counted = 1
            ORDER BY id
            """,
            (experiment_id,),
        ).fetchall()
        return [row["created_at"] for row in rows]

    def mint_tracking_code(self, desired: str) -> str:
        """`desired`, or a `-2`/`-3` variant no stored experiment carries."""
        rows = self._conn.execute(
            """
            SELECT DISTINCT json_extract(money_json, '$.tracking_code') AS code
            FROM experiments
            """
        ).fetchall()
        taken = {row["code"] for row in rows if row["code"]}
        return mint_tracking_code(desired, taken)

    def add_revenue(self, experiment_id: str, cents: int) -> None:
        self._require_experiment(experiment_id)
        self._write(
            """
            UPDATE experiments
            SET revenue_cents = revenue_cents + ?
            WHERE id = ?
            """,
            (cents, experiment_id),
        )

    def record_revenue(
        self, experiment_id: str, amount_cents: int, note: str, created_at: str
    ) -> dict:
        """Raise the total and append one ledger row in a single transaction
        (US-026). Two separate commits could leave the total raised with no
        ledger row behind it; here both land or neither does."""
        self._require_experiment(experiment_id)
        with self._conn:
            self._conn.execute(
                """
                UPDATE experiments
                SET revenue_cents = revenue_cents + ?
                WHERE id = ?
                """,
                (int(amount_cents), experiment_id),
            )
            cur = self._conn.execute(
                """
                INSERT INTO revenue_ledger (experiment_id, amount_cents, note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (experiment_id, int(amount_cents), note or "", created_at),
            )
        return {
            "id": int(cur.lastrowid),
            "experiment_id": experiment_id,
            "amount_cents": int(amount_cents),
            "note": note or "",
            "created_at": created_at,
        }

    def reverse_revenue(
        self, experiment_id: str, entry_id: int, note: str, created_at: str
    ) -> dict:
        """Lower the total and append one linked reversal row in a single
        transaction (US-037). The reversal carries the original amount as a
        negative number and points back at the entry it corrects. One entry
        is reversed at most once, and the total never drops below 0. Two
        separate commits could leave the total lowered with no reversal row
        behind it; here both land or neither does."""
        self._require_experiment(experiment_id)
        original = self._conn.execute(
            """
            SELECT id, amount_cents
            FROM revenue_ledger
            WHERE id = ? AND experiment_id = ?
            """,
            (int(entry_id), experiment_id),
        ).fetchone()
        if original is None:
            raise KeyError(entry_id)
        amount = int(original["amount_cents"])
        if amount <= 0:
            raise ValueError(f"entry {entry_id} is a reversal, not a payout")
        reversal = self._conn.execute(
            """
            SELECT id FROM revenue_ledger
            WHERE experiment_id = ? AND reverses_entry_id = ?
            """,
            (experiment_id, int(entry_id)),
        ).fetchone()
        if reversal is not None:
            raise ValueError(f"entry {entry_id} is already reversed by entry {reversal['id']}")
        total = self._conn.execute(
            "SELECT revenue_cents FROM experiments WHERE id = ?",
            (experiment_id,),
        ).fetchone()
        remaining = int(total["revenue_cents"])
        if amount > remaining:
            raise ValueError(
                f"the total is {remaining} cents; reversing entry {entry_id} "
                f"({amount} cents) would take it below 0"
            )
        with self._conn:
            self._conn.execute(
                """
                UPDATE experiments
                SET revenue_cents = revenue_cents - ?
                WHERE id = ?
                """,
                (amount, experiment_id),
            )
            cur = self._conn.execute(
                """
                INSERT INTO revenue_ledger (
                    experiment_id, amount_cents, note, created_at, reverses_entry_id
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (experiment_id, -amount, note or "", created_at, int(entry_id)),
            )
        return {
            "id": int(cur.lastrowid),
            "experiment_id": experiment_id,
            "amount_cents": -amount,
            "note": note or "",
            "created_at": created_at,
            "reverses_entry_id": int(entry_id),
        }

    def list_revenue_entries(self, experiment_id: str) -> list[dict]:
        rows = self._conn.execute(
            """
            SELECT id, experiment_id, amount_cents, note, created_at, reverses_entry_id
            FROM revenue_ledger
            WHERE experiment_id = ?
            ORDER BY id DESC
            """,
            (experiment_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def catalog(self) -> Catalog:
        offer_ids: set[str] = set()
        for row in self._conn.execute("SELECT id, url, merchant FROM offers"):
            offer_ids.add(row["id"])
            if row["url"]:
                offer_ids.add(row["url"])
            if row["merchant"]:
                offer_ids.add(row["merchant"])
        parents = {experiment.id: experiment for experiment in self.list_experiments()}
        return Catalog(
            niche_ids=self._ids("niches"),
            presenter_ids=self._ids("presenters"),
            voice_ids=self._ids("voices"),
            offer_ids=frozenset(offer_ids),
            hook_ids=self._ids("hooks"),
            parents=parents,
            theme_ids=self._ids("themes"),
        )

    def _ids(self, table: str) -> frozenset[str]:
        if table not in {"themes", "niches", "presenters", "voices", "hooks"}:
            raise ValueError(table)
        rows = self._conn.execute(f"SELECT id FROM {table}").fetchall()
        return frozenset(row["id"] for row in rows)

    def _require_experiment(self, experiment_id: str) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM experiments WHERE id = ?",
            (experiment_id,),
        ).fetchone()
        if row is None:
            raise KeyError(experiment_id)

    def _write(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return cur

    def export_rows(self, table: str) -> list[dict]:
        """Every row of one table as JSON-ready dicts (US-041).

        Read-only by construction: the table must be in _EXPORT_TABLES,
        anything else raises instead of reaching SQL.
        """
        if table not in _EXPORT_TABLES:
            raise ValueError(table)
        rows = self._conn.execute(f"SELECT * FROM {table}").fetchall()
        return [dict(row) for row in rows]

    def export_all(self) -> dict[str, list[dict]]:
        """One rebuildable snapshot of every table (US-041), in schema order."""
        return {table: self.export_rows(table) for table in _EXPORT_TABLES}
