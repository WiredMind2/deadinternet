"""Atheris harness for the avatar renderer (US-043).

render_avatar() used to be called without its keyword-only client, so
every input died on a TypeError the blanket except hid. It now drives
both outcomes through a stub client — fuzzed bytes to write, or a
provider refusal — over a temp media dir. render_avatar itself turns any
client failure into a render_failed experiment (its documented
contract), so nothing is swallowed here either. An id the API itself
would refuse (check_segment) is skipped, so the fuzz stays inside the
temp dir.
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

from deadinternet.domain.experiment import Affiliate, AvatarStyle, Experiment, Status  # noqa: E402
from deadinternet.render.avatar import render_avatar  # noqa: E402
from deadinternet.storyboard import UnsafeId, check_segment  # noqa: E402


class _StubClient:
    """Fuzzed provider bytes, or a refusal when there are none."""

    def __init__(self, payload: bytes | None):
        self._payload = payload

    def create(self, script, presenter_id, voice_id) -> bytes:
        if self._payload is None:
            raise RuntimeError("provider refused the request")
        return self._payload


def _one_input(fdp) -> None:
    experiment_id = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 128))
    try:
        check_segment(experiment_id)
    except UnsafeId:
        return  # the API refuses these ids before any renderer sees them
    payload = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512))
    client = _StubClient(payload.encode("utf-8", "replace") if payload else None)
    experiment = Experiment(
        id=experiment_id,
        niche_id="niche-1",
        hypothesis="hypothesis",
        hook_id="hook",
        script="script",
        caption="caption",
        style=AvatarStyle(presenter_id="presenter-1", voice_id="voice-1"),
        money=Affiliate(tracking_code="fuzz-code", merchant="acme"),
        status=Status.rendering,
        length_sec=45,
    )
    root = Path(tempfile.mkdtemp(prefix="fuzz-avatar-"))
    try:
        rendered = render_avatar(experiment, root, client=client)
        # Both outcomes are returns, never raises — assert the contract held.
        assert rendered.status in (Status.in_review, Status.render_failed), (
            f"render_avatar landed in {rendered.status.value}"
        )
    finally:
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
