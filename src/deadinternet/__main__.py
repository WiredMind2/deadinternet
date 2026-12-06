"""The lab's entrypoints.

`python -m deadinternet` serves the admin API on 127.0.0.1:8000 — the
local dashboard's write surface, keep it off the internet. `python -m
deadinternet --public [port]` serves the click redirect on its own
process and port (US-034) — the one an operator exposes to the open
internet. `python -m deadinternet --backup` snapshots the database and
media tree into data/backups (US-041), keeping the newest 14.
"""

import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from deadinternet.api.app import create_app
from deadinternet.propose.agent import RepairProposer
from deadinternet.public_app import create_public_app
from deadinternet.runtime import LivePublisher, LiveRenderer
from deadinternet.store import Store


def _db_path() -> Path:
    """The lab database under the repo root, whatever the current directory is.

    The package lives at <repo>/src/deadinternet/__main__.py, so the repo
    root is three levels up from this file.
    """
    return Path(__file__).resolve().parents[2] / "data" / "deadinternet.sqlite"


def main() -> None:
    store = Store(str(_db_path()))
    app = create_app(
        store,
        renderer=LiveRenderer(),
        publisher=LivePublisher(),
        proposer=RepairProposer.from_env(),
    )
    uvicorn.run(app, host="127.0.0.1", port=8000)


def main_public(port: int | None = None) -> None:
    """Serve the public click app (US-034) as its own process and port.

    This runs beside the admin app against the SAME repo-rooted lab
    database, in a separate process. The store opens the file in WAL
    journal mode with a raised busy timeout (store/db.py sets both at
    boot; create_public_app raises the busy timeout again on the
    reopened connection), so a click this process commits is visible to
    the admin process immediately, and simultaneous writers queue on the
    file lock instead of corrupting. The host
    defaults to loopback like the admin app: expose this process through
    a reverse proxy, or set DEADINTERNET_PUBLIC_HOST when the box itself
    is the front door.
    """
    store = Store(str(_db_path()))
    app = create_public_app(store)
    if port is None:
        raw = os.environ.get("DEADINTERNET_PUBLIC_PORT", "")
        port = int(raw) if raw.strip() else 8001
    uvicorn.run(
        app,
        host=os.environ.get("DEADINTERNET_PUBLIC_HOST") or "127.0.0.1",
        port=port,
    )


def _snapshot_dir(stamp: str) -> Path:
    """One snapshot directory under data/backups, named for its stamp.

    Name order is time order, which is what the prune reads. The suffix
    loop only fires when two backups land within one second.
    """
    backups = _db_path().parent / "backups"
    dest = backups / f"deadinternet-{stamp}"
    suffix = 2
    while dest.exists():
        dest = backups / f"deadinternet-{stamp}-{suffix}"
        suffix += 1
    return dest


def backup() -> None:
    """Snapshot the lab into data/backups (US-041), keeping the newest 14.

    The database copy goes through sqlite's backup API
    (Connection.backup), which reads a consistent snapshot through the
    running servers' file locks — not a file copy of a database a writer
    may be halfway through. The media tree is copied with shutil: files
    are only rewritten by a re-render of their own experiment, so a copy
    is faithful for every file ffmpeg is not writing this second. A
    missing database refuses loudly rather than writing an empty backup
    that looks like a good one.
    """
    db_path = _db_path()
    if not db_path.exists():
        print(f"no database to back up: {db_path}", file=sys.stderr)
        raise SystemExit(1)
    dest = _snapshot_dir(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    dest.mkdir(parents=True)
    source = sqlite3.connect(str(db_path))
    try:
        target = sqlite3.connect(str(dest / "deadinternet.sqlite"))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    media = db_path.parent / "media"
    if media.is_dir():
        shutil.copytree(media, dest / "media")
    _prune_backups()
    print(f"backed up the lab to {dest}")


def _prune_backups(keep: int = 14) -> None:
    """Keep only the newest 14 deadinternet-* snapshot directories."""
    snapshots = sorted((_db_path().parent / "backups").glob("deadinternet-*"))
    for stale in snapshots[:-keep]:
        shutil.rmtree(stale, ignore_errors=True)


def _dispatch(argv: list[str]) -> None:
    """--public [port] serves the click app, --backup snapshots the lab;
    no flag serves the admin API."""
    if argv and argv[0] == "--public":
        main_public(port=int(argv[1]) if len(argv) > 1 else None)
    elif argv and argv[0] == "--backup":
        backup()
    else:
        main()


if __name__ == "__main__":
    _dispatch(sys.argv[1:])
