"""Atheris harness for `python -m deadinternet --public` (US-043).

main_public() opens the REAL lab database and blocks in uvicorn.run, so
this harness never calls it. It rebuilds the same pipeline — a Store on a
temp directory, create_public_app, then the /r/{code} route's hit() call —
against throwaway state and without any server loop, so a fuzz run can
never open, lock, or write data/deadinternet.sqlite. KeyError (unknown or
unconfigured code) is the route's 404 contract and is caught narrowly;
anything else is a finding the fuzzer is meant to see.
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

from deadinternet.public_app import create_public_app  # noqa: E402
from deadinternet.store import Store  # noqa: E402
from deadinternet.track.redirect import hit  # noqa: E402


def _one_input(fdp) -> None:
    root = Path(tempfile.mkdtemp(prefix="fuzz-main-public-"))
    store = Store(str(root / "lab.sqlite"))
    try:
        # The app main_public would serve, minus uvicorn.run (which blocks
        # forever and would point at the real database if we called it).
        create_public_app(store)
        code = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
        try:
            hit(store, code)  # exactly what the /r/{code} route runs
        except KeyError:
            pass  # the public route answers 404 for any code it cannot resolve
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
