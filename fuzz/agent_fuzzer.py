"""Atheris harness for the proposer's offline glue (US-043).

chat_from_env() and run_agent() used to get strings for their Mapping,
builder, and factory arguments, so every input died on a TypeError the
blanket except hid. They now run fully offline: a fuzzed env mapping, a
recording client builder (no langchain import, no network), and a stub
agent factory whose invoke raises a fuzzed message, so the documented
ProposerUnavailable/ProposerFailed wrapping is what the fuzzer sees.
make_tools() only builds tool objects over an empty ProposeRun, and the
three argless tools are invoked for real against that empty run.
"""
import sys
from pathlib import Path

try:
    import atheris
except ImportError:  # only ClusterFuzz ships atheris; tests stub the module
    atheris = None

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "src"))

from deadinternet.domain.proposal import Catalog  # noqa: E402
from deadinternet.propose.agent import (  # noqa: E402
    ProposeRun,
    ProposerFailed,
    ProposerUnavailable,
    chat_from_env,
    make_tools,
    model_is_diverted,
    run_agent,
)


class _StubBuilder:
    """Stands in for the ChatOpenAI builder: records, builds, never dials."""

    def __call__(self, **kwargs):
        return self


class _StubAgent:
    """An agent whose invoke raises, exercising run_agent's wrapping."""

    def __init__(self, message: str):
        self._message = message

    def invoke(self, payload, config=None):
        raise RuntimeError(self._message)


def _one_input(fdp) -> None:
    model_is_diverted(fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 4, 512)))
    env = {
        "DEADINTERNET_LLM_API_KEY": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 3, 512)),
        "DEADINTERNET_LLM_MODEL": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512)),
        "DEADINTERNET_LLM_BASE_URL": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512)),
        "CF_ACCESS_CLIENT_ID": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512)),
        "CF_ACCESS_CLIENT_SECRET": fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512)),
    }
    try:
        chat_from_env(env, _StubBuilder())
    except ProposerUnavailable:
        pass  # missing key/model, or a diverted model: the documented refusal
    run = ProposeRun(experiments=(), catalog=Catalog(
        niche_ids=frozenset(),
        presenter_ids=frozenset(),
        voice_ids=frozenset(),
        offer_ids=frozenset(),
        hook_ids=frozenset(),
        parents={},
    ))
    tools = make_tools(run)
    # list_finished and get_catalog take no args; read_parent takes the
    # fuzzed id. The draft tools are schema-validated by langchain itself,
    # so their rejection surface is parse_proposal's, covered elsewhere.
    tools[0].invoke({})
    tools[1].invoke({})
    parent_id = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes() // 2, 512))
    tools[2].invoke({"experiment_id": parent_id})
    message = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 512))
    try:
        run_agent(
            "fuzz-model",
            tools,
            "system prompt",
            run,
            agent_factory=lambda model, tools_, prompt: _StubAgent(message),
        )
    except ProposerFailed:
        pass  # a failed model call with no submitted draft: the documented wrap


def TestOneInput(data: bytes) -> None:
    _one_input(atheris.FuzzedDataProvider(data))


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
