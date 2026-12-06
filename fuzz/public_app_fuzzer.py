"""Atheris harness for the public click app (US-043).

create_public_app() used to get a STRING where a Store belongs, so every
input died on AttributeError inside the blanket except. It now gets a
real temporary Store, and the /r/{code} route is exercised through
TestClient when httpx is available, else through the same hit() call the
route makes. Only the route's documented 404 contract (KeyError, or a
status outside 302/404 turning into an assertion) is handled; everything
else propagates to the fuzzer.
"""
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

try:
    import atheris
except ImportError:  # only ClusterFuzz ships atheris; tests stub the module
    atheris = None

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "src"))

from deadinternet.public_app import create_public_app  # noqa: E402
from deadinternet.store import Store  # noqa: E402
from deadinternet.track.redirect import hit  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # httpx is a dev extra; not every fuzz bot has it
    TestClient = None


def _one_input(fdp) -> None:
    root = Path(tempfile.mkdtemp(prefix="fuzz-public-app-"))
    store = Store(str(root / "lab.sqlite"))
    try:
        app = create_public_app(store)
        code = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
        if TestClient is not None:
            response = TestClient(app).get(f"/r/{quote(code, safe='')}")
            # 302 = resolved, 404 = unknown or unconfigured; a 5xx is a finding.
            assert response.status_code in (302, 404), (
                f"GET /r/{code!r} answered {response.status_code}"
            )
        else:
            try:
                hit(store, code)
            except KeyError:
                pass  # the route's 404 contract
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
