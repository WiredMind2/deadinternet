"""Atheris harness for the faceless renderer (US-043).

The old harness handed a fuzzed string to default_runner — asking
subprocess to EXECUTE fuzz input — and env_speaker only read an env var,
all inside a blanket except. It now runs render_faceless with a no-op
runner (ffmpeg never starts) and a stub speaker returning fuzzed bytes,
over a temp media dir, so the wave parsing, caption filter building, and
concat paths are actually exercised. The unknown-look ValueError is the
module's own programming-error contract and is caught narrowly; every
speaker/runner failure becomes render_failed inside render_faceless.
An id the API itself would refuse (check_segment) is skipped.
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

from deadinternet.domain.experiment import Affiliate, Experiment, FacelessStyle, Look, Status  # noqa: E402
from deadinternet.render.faceless import render_faceless  # noqa: E402
from deadinternet.storyboard import UnsafeId, check_segment  # noqa: E402


class _StubSpeaker:
    """Fuzzed audio bytes, whatever container they claim to be."""

    def __init__(self, payload: bytes):
        self._payload = payload

    def __call__(self, text: str) -> bytes:
        return self._payload


def _noop_runner(cmd: list[str]) -> None:
    """Stand-in for ffmpeg: runs nothing."""


def _one_input(fdp) -> None:
    experiment_id = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 3, 128))
    try:
        check_segment(experiment_id)
    except UnsafeId:
        return  # the API refuses these ids before any renderer sees them
    look = Look.stills if fdp.ConsumeIntInRange(0, 1) else Look.clips
    caption_style = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 3, 64))
    audio = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512))
    experiment = Experiment(
        id=experiment_id,
        niche_id="niche-1",
        hypothesis="hypothesis",
        hook_id="hook",
        script="script",
        caption="caption",
        style=FacelessStyle(look=look, voice_id="voice-1", caption_style=caption_style),
        money=Affiliate(tracking_code="fuzz-code", merchant="acme"),
        status=Status.rendering,
        length_sec=45,
    )
    root = Path(tempfile.mkdtemp(prefix="fuzz-faceless-"))
    try:
        try:
            rendered = render_faceless(
                experiment,
                root,
                runner=_noop_runner,
                speaker=_StubSpeaker(audio.encode("utf-8", "replace")),
            )
        except ValueError:
            return  # an unknown look is the module's programming-error refusal
        assert rendered.status in (Status.in_review, Status.render_failed), (
            f"render_faceless landed in {rendered.status.value}"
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
