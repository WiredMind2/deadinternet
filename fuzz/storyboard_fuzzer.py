"""Atheris harness for storyboard paths and boards (US-043).

check_segment(), storyboard_path(), and video_path() only ever needed
their blanket except removed — UnsafeId is their documented refusal for
an unsafe segment and is caught narrowly; the path builders construct a
Path and write nothing, so a fuzzed media_dir cannot touch the
filesystem. canonical_bytes() now gets real Beats built from a fuzzed
JSON document instead of a string, so it stops dying on AttributeError.
Pure functions, no store, no filesystem writes.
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

from deadinternet.domain.experiment import Beat  # noqa: E402
from deadinternet.storyboard import (  # noqa: E402
    UnsafeId,
    canonical_bytes,
    check_segment,
    storyboard_path,
    video_path,
)


def _beats(items) -> tuple[Beat, ...]:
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
        payload = {}  # unparseable input still fuzzes the segments below
    if not isinstance(payload, dict):
        payload = {}
    canonical_bytes(_beats(payload.get("beats")))
    media_dir = str(payload.get("media_dir", "media"))
    theme = str(payload.get("theme", "theme-1"))
    niche = str(payload.get("niche", "niche-1"))
    segments = payload.get("segments", [])
    for segment in segments[:8] if isinstance(segments, list) else ():
        segment = str(segment)
        try:
            check_segment(segment)
        except UnsafeId:
            pass  # the guard's documented refusal is the expected outcome
        try:
            storyboard_path(media_dir, theme, niche, segment)
            video_path(media_dir, theme, niche, segment)
        except UnsafeId:
            pass


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
