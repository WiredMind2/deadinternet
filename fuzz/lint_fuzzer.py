"""Atheris harness for the proposal lints (US-043).

The four lint checks are pure string functions and were the one harness
whose argument types already matched; only the blanket except needed to
go, so the fuzzer can see a crash instead of hiding it. These functions
do not touch the filesystem or any store, so there is no real state to
protect — a crash on any string is a genuine finding.
"""
import sys
from pathlib import Path

try:
    import atheris
except ImportError:  # only ClusterFuzz ships atheris; tests stub the module
    atheris = None

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "src"))

from deadinternet.propose.lint import check_length, check_specificity, check_stakes, check_frontload  # noqa: E402


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    text = fdp.ConsumeUnicodeNoSurrogates(min(fdp.RemainingBytes(), 4096))
    check_length(text)
    check_specificity(text)
    check_stakes(text)
    check_frontload(text)


def main() -> None:
    if atheris is None:
        raise SystemExit("atheris is required to run this harness (pip install -r fuzz/requirements.txt)")
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
