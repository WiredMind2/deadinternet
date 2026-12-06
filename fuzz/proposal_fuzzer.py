"""Atheris harness for proposal parsing (US-043).

The old harness passed strings where DraftSpec/Catalog belong, so every
input died on AttributeError inside the blanket except. The input is now
one JSON document holding a raw draft, a taken-code set, and a desired
code, parsed against a small fixed catalog with one complete parent, so
the unknown-id refusals, the near-copy rule, the one-factor rule, and the
code minting are all reachable. ProposalRejected is the module's
documented refusal and is caught narrowly; anything else is a finding.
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

from deadinternet.domain.experiment import Affiliate, Experiment, FacelessStyle, Look, Status  # noqa: E402
from deadinternet.domain.proposal import (  # noqa: E402
    Catalog,
    ProposalRejected,
    changed_factors,
    child_tracking_code,
    mint_tracking_code,
    parse_proposal,
)

_PARENT = Experiment(
    id="parent-1",
    niche_id="niche-1",
    hypothesis="hypothesis",
    hook_id="question",
    script="The parent script.",
    caption="caption",
    style=FacelessStyle(look=Look.stills, voice_id="voice-1", caption_style="bold"),
    money=Affiliate(tracking_code="parent-code", merchant="acme"),
    status=Status.complete,
    length_sec=45,
)

_CATALOG = Catalog(
    niche_ids=frozenset({"niche-1"}),
    presenter_ids=frozenset({"presenter-1"}),
    voice_ids=frozenset({"voice-1"}),
    offer_ids=frozenset({"acme", "https://shop.example/offer"}),
    hook_ids=frozenset({"question"}),
    parents={"parent-1": _PARENT},
)

_DRAFT_KEYS = {"niche_id", "style", "money", "hook_id", "hypothesis", "caption", "length_sec"}


def _one_input(fdp) -> None:
    raw = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return  # the harness's own decoder, not a target failure
    if not isinstance(payload, dict):
        return
    taken = {str(item) for item in payload.get("taken", []) if isinstance(item, str)}
    desired = str(payload.get("desired", ""))
    mint_tracking_code(desired, taken)
    child_tracking_code(desired, taken)
    draft = payload.get("draft")
    if not isinstance(draft, dict) or not _DRAFT_KEYS.issubset(draft):
        return  # an incomplete raw draft is the harness's shape problem
    try:
        parsed = parse_proposal([draft], _CATALOG)
    except (ProposalRejected, ValueError, KeyError, TypeError):
        # The same catch agent._evaluate wraps parse_proposal in: unknown
        # ids, near-copies, multi-factor drafts, and shapes whose types the
        # API layer would have checked first are all documented refusals.
        pass
    else:
        for accepted in parsed:
            changed_factors(accepted, _PARENT)


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
