"""Atheris harness for the redirect logic (US-043).

destination_for() and hit() used to get a STRING where a Store belongs,
so every input died on AttributeError inside the blanket except. They now
run against a temporary store seeded with one fuzzed experiment (own-offer
or affiliate path), and hit() may write its one click row — into the temp
store only. KeyError (unknown code) and UnconfiguredDestination (a
KeyError subclass: the merchant has no saved offer url) are the redirect
route's documented 404 contract and are caught narrowly; anything else is
a finding.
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

from deadinternet.domain.experiment import (  # noqa: E402
    Affiliate,
    Experiment,
    FacelessStyle,
    Look,
    OwnOffer,
    Status,
)
from deadinternet.store import Store  # noqa: E402
from deadinternet.track.redirect import destination_for, hit  # noqa: E402


def _seed(store, fdp) -> None:
    code = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512))
    if fdp.ConsumeIntInRange(0, 1):
        money = OwnOffer(
            tracking_code=code,
            offer_url=fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512)),
        )
    else:
        # The affiliate path resolves through the merchant's saved offer url;
        # a fuzzed url exercises both the configured and Unconfigured sides.
        store.upsert_offer(
            "acme",
            "acme",
            fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512)),
        )
        money = Affiliate(tracking_code=code, merchant="acme")
    store.insert_experiment(
        Experiment(
            id="fuzz-seed",
            niche_id="niche-1",
            hypothesis="hypothesis",
            hook_id="hook",
            script="script",
            caption="caption",
            style=FacelessStyle(look=Look.stills, voice_id="voice-1", caption_style="bold"),
            money=money,
            status=Status.approved,
            length_sec=45,
        )
    )


def _one_input(fdp) -> None:
    root = Path(tempfile.mkdtemp(prefix="fuzz-redirect-"))
    store = Store(str(root / "lab.sqlite"))
    try:
        _seed(store, fdp)
        code = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
        try:
            destination_for(store, code)
            hit(store, code)
        except KeyError:
            pass  # unknown code, or a merchant with no saved offer url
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
