"""Atheris harness for the experiment state machine (US-043).

The old harness fed raw strings to transition()/approve_board(), which
only ever died on AttributeError inside the blanket except. The input is
now one JSON document: a fuzzed status, event, beats, and board hash
build a real Experiment, and the whole transition table is driven.
Status()/Event() ValueError, InvalidTransition, and InvalidBoard are the
domain's documented refusals and are caught narrowly; anything else is a
finding. Pure domain, no store, no filesystem.
"""
import json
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
    Beat,
    Event,
    Experiment,
    FacelessStyle,
    InvalidBoard,
    InvalidTransition,
    Look,
    Status,
    approve_board,
    require_approvable,
    script_from_beats,
    transition,
)


def _beats(items) -> tuple[Beat, ...]:
    """Beats from a fuzzed JSON list; malformed items are the harness's
    own decode problem and are skipped, not swallowed findings."""
    beats = []
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and "spoken" in item:
            beats.append(
                Beat(
                    spoken=str(item["spoken"]),
                    on_screen=str(item.get("on_screen") or ""),
                    visual_note=str(item.get("visual_note") or ""),
                )
            )
    return tuple(beats)


def _one_input(fdp) -> None:
    raw = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return  # the harness's own decoder, not a target failure
    if not isinstance(payload, dict):
        return
    beats = _beats(payload.get("beats"))
    board_hash = str(payload.get("board_hash", ""))
    event_text = str(payload.get("event", ""))
    try:
        experiment = Experiment(
            id="fuzz-exp",
            niche_id="niche-1",
            hypothesis="hypothesis",
            hook_id="hook",
            script="script",
            caption="caption",
            style=FacelessStyle(look=Look.stills, voice_id="voice-1", caption_style="bold"),
            money=Affiliate(tracking_code="fuzz-code", merchant="acme"),
            status=Status(str(payload.get("status", "draft"))),
            length_sec=45,
        )
    except ValueError:
        return  # Status() refuses an unknown status — the domain's contract
    try:
        event: Event | str = Event(event_text)
    except ValueError:
        event = event_text  # a non-Event event exercises the table miss
    script_from_beats(beats)
    try:
        require_approvable(beats)
        transition(experiment, event)
        approve_board(experiment, beats, board_hash)
    except (InvalidBoard, InvalidTransition):
        pass  # the state machine's documented refusals


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
