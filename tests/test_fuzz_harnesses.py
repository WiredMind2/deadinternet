"""Every fuzz harness runs clean against throwaway state (US-043).

Atheris only exists on ClusterFuzz, so these tests drive each harness's
TestOneInput with a stub FuzzedDataProvider and assert two things: no
exception escapes (the blanket excepts are gone, so a crash here means
the harness itself is broken), and the repo's data/ directory — the only
copy of the lab — is untouched (size and mtime) by any harness run.
"""
import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
FUZZ = REPO / "fuzz"
HARNESS_PATHS = sorted(FUZZ.glob("*_fuzzer.py"))
HARNESS_NAMES = [path.stem for path in HARNESS_PATHS]

# The inventory this story audited: a new harness must land with its own
# entry in these tests, not silently outside them.
EXPECTED_HARNESSES = {
    "agent_fuzzer",
    "avatar_fuzzer",
    "experiment_fuzzer",
    "faceless_fuzzer",
    "lint_fuzzer",
    "main_fuzzer",
    "proposal_fuzzer",
    "public_app_fuzzer",
    "pull_fuzzer",
    "rank_fuzzer",
    "redirect_fuzzer",
    "registry_fuzzer",
    "storyboard_fuzzer",
}

_ROW = {
    "status": "complete",
    "niche_id": "niche-1",
    "id": "row-1",
    "style": {
        "kind": "faceless",
        "look": "stills",
        "voice_id": "voice-1",
        "caption_style": "bold",
    },
    "money": {"kind": "affiliate", "tracking_code": "code-1", "merchant": "acme"},
}

# One rich, well-typed payload per JSON-driven harness so the happy paths
# are exercised too, not just the decode-miss paths.
TARGETED_PAYLOADS = {
    "experiment_fuzzer": {
        "status": "draft",
        "event": "approve_board",
        "beats": [{"spoken": "Line one.", "on_screen": "Text"}],
        "board_hash": "deadbeef",
    },
    "proposal_fuzzer": {
        "desired": "abc",
        "taken": ["abc", "abc-2"],
        "draft": {
            "parent_ids": ["parent-1"],
            "factor_diffs": [],
            "niche_id": "niche-1",
            "style": {
                "kind": "faceless",
                "look": "clips",
                "voice_id": "voice-1",
                "caption_style": "bold",
            },
            "money": {"kind": "affiliate", "tracking_code": "child", "merchant": "acme"},
            "hook_id": "question",
            "hypothesis": "Switch the look",
            "script": "A fresh script.",
            "caption": "Watch this.",
            "length_sec": 45,
        },
    },
    "rank_fuzzer": [
        _ROW,
        {**_ROW, "id": "row-2", "money": {**_ROW["money"], "tracking_code": "code-2"}},
        {**_ROW, "id": "row-3", "money": {**_ROW["money"], "tracking_code": "code-3"}},
        {"status": "complete", "style": "not-a-dict"},
    ],
    "storyboard_fuzzer": {
        "media_dir": "../outside",
        "theme": "theme-1",
        "niche": "niche-1",
        "segments": ["ok", "../escape", "CON", ""],
        "beats": [{"spoken": "Line one."}],
    },
}

GENERIC_PAYLOADS = [
    b"",
    b"\x00" * 64,
    b"\xff" * 96,
    "héllo — wörld".encode("utf-8"),
]


class _FakeFDP:
    """Stand-in for atheris.FuzzedDataProvider: strings and clamped ints,
    both taken from the front of the buffer, deterministic."""

    def __init__(self, data: bytes):
        self._data = bytes(data)

    def RemainingBytes(self) -> int:
        return len(self._data)

    def ConsumeIntInRange(self, low: int, high: int) -> int:
        if high <= low:
            return low
        chunk = self._data[:4] or b"\x00"
        self._data = self._data[4:]
        return low + int.from_bytes(chunk, "big") % (high - low + 1)

    def ConsumeUnicodeNoSurrogates(self, count: int) -> str:
        count = max(0, min(int(count), len(self._data)))
        chunk, self._data = self._data[:count], self._data[count:]
        return chunk.decode("utf-8", "replace")


def _load_harness(name: str):
    spec = importlib.util.spec_from_file_location(name, FUZZ / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_harness(monkeypatch, name: str, payload: bytes) -> None:
    module = _load_harness(name)
    monkeypatch.setattr(
        module,
        "atheris",
        SimpleNamespace(FuzzedDataProvider=_FakeFDP),
        raising=False,
    )
    module.TestOneInput(payload)


def _data_state():
    data = REPO / "data"
    if not data.exists():
        return None
    return {
        str(path.relative_to(data)): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in sorted(data.rglob("*"))
        if path.is_file()
    }


def test_the_audited_harness_inventory_is_present():
    assert set(HARNESS_NAMES) == EXPECTED_HARNESSES


@pytest.mark.parametrize("name", HARNESS_NAMES)
def test_harness_runs_every_payload_without_raising_or_touching_the_lab(
    monkeypatch, tmp_path, name
):
    payloads = list(GENERIC_PAYLOADS)
    if name in TARGETED_PAYLOADS:
        payloads.append(json.dumps(TARGETED_PAYLOADS[name], sort_keys=True).encode("utf-8"))
    monkeypatch.chdir(tmp_path)  # any accidental relative write lands in tmp
    before = _data_state()

    for payload in payloads:
        _run_harness(monkeypatch, name, payload)

    assert _data_state() == before


def test_main_fuzzer_never_starts_a_server_or_imports_the_real_entrypoint():
    tree = ast.parse((FUZZ / "main_fuzzer.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name != "uvicorn" for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module not in {"uvicorn", "deadinternet.__main__"}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "main_public"


@pytest.mark.parametrize("path", HARNESS_PATHS, ids=lambda path: path.stem)
def test_no_harness_swallows_every_exception(path):
    """US-043 AC3: no bare `except:`, no `except Exception`/BaseException.
    Narrow, domain-documented catches stay; everything else reaches the
    fuzzer."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        text = "" if node.type is None else ast.unparse(node.type)
        if text == "":
            pytest.fail(f"{path.name} has a bare `except:`")
        for part in text.replace("(", ",").replace(")", ",").split(","):
            if part.strip() in {"Exception", "BaseException"}:
                pytest.fail(f"{path.name} catches {part.strip()}")


# Every .py under fuzz/, not only the *_fuzzer.py harnesses, so a future
# ClusterFuzz scaffold fails these generic bans the moment it lands.
FUZZ_PY_PATHS = sorted(FUZZ.glob("*.py"))


def _docstring_constants(tree) -> set[int]:
    """ids() of the Constant nodes that hold docstrings.

    A docstring may NAME the real tree (main_fuzzer.py's promise that a
    fuzz run never opens data/deadinternet.sqlite); only code may not
    reference it.
    """
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.add(id(body[0].value))
    return found


def _dotted_name(node):
    """`deadinternet.__main__` from an Attribute/Name chain, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


@pytest.mark.parametrize("path", FUZZ_PY_PATHS, ids=lambda path: path.stem)
def test_no_harness_references_the_real_lab_tree(path):
    """US-049 AC2: generic bans across every fuzz/ .py file — no import or
    reference of the CLI entrypoint (deadinternet.__main__), of its
    database-path helper (_db_path), and no code string touching the
    repo's data/ tree. Today only main_fuzzer is specifically banned; this
    test generalizes the ban so any future harness is covered at birth."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = _docstring_constants(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                assert alias.name != "deadinternet.__main__", (
                    f"{path.name} imports deadinternet.__main__"
                )
                assert alias.name != "_db_path", f"{path.name} imports _db_path"
        if isinstance(node, ast.ImportFrom):
            assert node.module != "deadinternet.__main__", (
                f"{path.name} imports from deadinternet.__main__"
            )
        if isinstance(node, ast.Name):
            assert node.id != "_db_path", f"{path.name} references _db_path"
        if isinstance(node, ast.Attribute):
            assert node.attr != "_db_path", f"{path.name} references _db_path"
            assert _dotted_name(node) != "deadinternet.__main__", (
                f"{path.name} references deadinternet.__main__"
            )
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            assert "deadinternet.__main__" not in node.value, (
                f"{path.name} names deadinternet.__main__ in a code string"
            )
            assert "data/" not in node.value, (
                f"{path.name} names the data/ tree in a code string"
            )
