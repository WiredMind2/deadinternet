"""Atheris harness for the posting registry (US-043).

publish() used to get strings for its experiment and platform, so every
input died on a ValueError or AttributeError the blanket except hid. It
now builds a real Experiment (fuzzed status) and a fuzzed platform name
and token, with a stub client that refuses to post — publish catches the
client failure itself and returns a failed publication, its documented
contract. PublishRefused (not approved/live, or a token with no client)
and the platform ValueError are the documented refusals and are caught
narrowly; anything else is a finding. publish is pure: no store, no
filesystem.
"""
import sys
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
    Status,
)
from deadinternet.publish.registry import PublishRefused, publish  # noqa: E402


class _StubClient:
    """A posting client that always fails: publish must turn that into a
    failed publication, never leak the exception."""

    def post(self, platform, token, experiment, disclosure) -> str:
        raise RuntimeError("the platform refused the post")


def _one_input(fdp) -> None:
    status = (Status.approved, Status.live, Status.draft, Status.complete)[
        fdp.ConsumeIntInRange(0, 3)
    ]
    platform = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 3, 128))
    account_id = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 128))
    token = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512)) or None
    experiment = Experiment(
        id="fuzz-exp",
        niche_id="niche-1",
        hypothesis="hypothesis",
        hook_id="hook",
        script="script",
        caption="caption",
        style=FacelessStyle(look=Look.stills, voice_id="voice-1", caption_style="bold"),
        money=Affiliate(tracking_code="fuzz-code", merchant="acme"),
        status=status,
        length_sec=45,
        file_path="clip.mp4",
    )
    try:
        result = publish(experiment, platform, account_id, token=token, client=_StubClient())
    except (PublishRefused, ValueError):
        return  # not approved/live, unknown platform, token with no client
    assert result.publication.status.value in ("failed", "manual_needed", "posted"), (
        f"publish landed in {result.publication.status.value}"
    )


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
