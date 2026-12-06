"""Atheris harness for the ranking domain (US-043).

below_sample_floor() was the only call whose argument types matched; the
rest got strings where experiment lists belong and died on AttributeError
inside the blanket except. The input is now one JSON document listing
typed experiment rows (status, niche, style, money), built into real
Experiments and run through the cell/parent/suggest pipeline. A row the
domain cannot type is the harness's decode problem and is skipped;
ProposalRejected (the ranker refuses drafts the catalog cannot parse) is
caught narrowly; anything else is a finding.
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
    Experiment,
    FacelessStyle,
    Look,
    Status,
)
from deadinternet.domain.proposal import Catalog, ProposalRejected, _money_from, _style_from  # noqa: E402
from deadinternet.domain.rank import (  # noqa: E402
    below_sample_floor,
    cell_size,
    eligible_parents,
    suggest,
)


def _row(item: dict) -> Experiment | None:
    """One fuzzed JSON object as a real Experiment, or None if the domain
    refuses its shape — a decode problem, not a swallowed finding."""
    try:
        status = Status(str(item.get("status", "draft")))
        style = _style_from(item["style"]) if "style" in item else FacelessStyle(
            look=Look.stills, voice_id="voice-1", caption_style="bold"
        )
        money = _money_from(item["money"]) if "money" in item else Affiliate(
            tracking_code="fuzz-code", merchant="acme"
        )
    except (TypeError, ValueError, KeyError, ProposalRejected):
        # A shape the domain cannot type (a style that is not a dict, an
        # unknown status) is the harness's decode problem, not a finding:
        # the API layer type-checks these before the ranker ever sees them.
        return None
    try:
        revenue = int(item.get("revenue_cents", 0))
        clicks = int(item.get("clicks", 0))
    except (TypeError, ValueError):
        revenue, clicks = 0, 0
    return Experiment(
        id=str(item.get("id", "fuzz-row")),
        niche_id=str(item.get("niche_id", "niche-1")),
        hypothesis="hypothesis",
        hook_id=str(item.get("hook_id", "question")),
        script="script",
        caption="caption",
        style=style,
        money=money,
        status=status,
        length_sec=45,
        revenue_cents=revenue,
        clicks=clicks,
    )


def _one_input(fdp) -> None:
    raw = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return  # the harness's own decoder, not a target failure
    rows = [_row(item) for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []
    rows = [row for row in rows if row is not None]
    catalog = Catalog(
        niche_ids=frozenset({"niche-1"}),
        presenter_ids=frozenset({"presenter-1"}),
        voice_ids=frozenset({"voice-1"}),
        offer_ids=frozenset({"acme"}),
        hook_ids=frozenset({"question"}),
        parents={row.id: row for row in rows},
    )
    below_sample_floor(fdp.ConsumeIntInRange(-10**6, 10**6))
    if rows:
        cell_size(rows, rows[0])
    eligible_parents(rows)
    try:
        suggest(rows, catalog)
    except ProposalRejected:
        pass  # a draft the fixed catalog cannot parse: documented refusal


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
