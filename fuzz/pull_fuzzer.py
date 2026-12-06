"""Atheris harness for snapshot recording (US-043).

record_snapshot() used to get a STRING where a Store belongs, so every
input died on AttributeError inside the blanket except. It now gets a
temporary store and a typed metrics dict — failed flag, fuzzed
captured_at, and each count either absent (None, the US-038 "not
measured" case) or a bounded integer — so the insert paths are actually
exercised. Nothing is swallowed: with typed inputs any exception is a
genuine finding, including sqlite refusing an out-of-range count.
"""
import shutil
import sys
import tempfile
from pathlib import Path

try:
    import atheris
except ImportError:  # only ClusterFuzz ships atheris; tests stub the module
    atheris = None

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "src"))

from deadinternet.metrics.pull import record_snapshot  # noqa: E402
from deadinternet.store import Store  # noqa: E402


def _count(fdp) -> int | None:
    value = fdp.ConsumeIntInRange(-1, 10**6)
    return None if value < 0 else value


def _one_input(fdp) -> None:
    root = Path(tempfile.mkdtemp(prefix="fuzz-pull-"))
    store = Store(str(root / "lab.sqlite"))
    try:
        publication_id = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512))
        metrics = {
            "failed": bool(fdp.ConsumeIntInRange(0, 1)),
            "captured_at": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512)),
            "views": _count(fdp),
            "watch_time_seconds": _count(fdp),
            "likes": _count(fdp),
            "comments": _count(fdp),
            "shares": _count(fdp),
        }
        # No foreign keys on snapshots, so a fuzzed publication id is as
        # reachable as a real one and lands in the temp store either way.
        record_snapshot(store, publication_id, metrics)
    finally:
        store.close()
        shutil.rmtree(root, ignore_errors=True)


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
