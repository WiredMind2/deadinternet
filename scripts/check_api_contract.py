"""Cross-check the dashboard's API references against the FastAPI route table.

US-046. The dashboard talks to the backend through relative paths (the
api() and fetch() helpers in web/src/App.jsx), and web/vite.config.js
proxies a fixed list of prefixes to the API server in dev. This script
re-derives both sides and exits non-zero when they drift:

  - every slash-leading string literal in web/src/App.jsx must match at
    least one route registered on create_app(), shape for shape: a literal
    segment must be equal, a route {param} segment serves any segment the
    dashboard puts in its place (so the dashboard's /settings/render_cap
    is served by the backend's /settings/{key}), and a dashboard ${...}
    interpolation only matches a route {param} — an interpolation where
    the backend has a fixed literal segment is drift and fails;
  - when a call passes its HTTP method inline (method: "POST"), a backend
    route must serve that method for the matched shape;
  - every proxied prefix in web/vite.config.js must be a path-prefix of at
    least one backend route;
  - every dashboard path must be covered by a proxied prefix: the dev
    server only forwards proxied prefixes, so a dashboard call the proxy
    list forgot 404s in dev no matter what the backend serves (this is
    the gap that let a dead /settings call pass the earlier rules).

What this catches: path drift — a route renamed or removed on the backend
while the dashboard still calls it, a method the backend never served for
that path, and a proxy prefix that stopped pointing at anything.

What this does NOT catch: payload drift (request/response field names and
body shapes — the route exists but no longer speaks the dashboard's
dialect), query parameters, response status handling, the declared type of
a {param} segment (an int path param reads as any param), and paths the
dashboard builds at runtime from variables rather than a string literal
(a bare `fetch(path)` is invisible here; the fetch() call inside the api()
helper itself is exactly that and is skipped by design).

Known parser limits, accepted on purpose: nested template literals,
regex literals containing quotes, and unterminated strings confuse the
literal scanner (it stops at the first unterminated literal and the
counts printed below would look wrong); the vite.config.js parser expects
the current `"/prefix": { target: ... }` shape. FastAPI's automatic doc
routes (/openapi.json, /docs, /docs/oauth2-redirect, /redoc) are excluded
from the backend side. Stdlib only.
"""

import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "web" / "src" / "App.jsx"
VITE_CONFIG = ROOT / "web" / "vite.config.js"

# FastAPI registers these on every app; the dashboard never calls them.
DOCS_ROUTES = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}

CALL_SITES = re.compile(r"\b(?:api|fetch)\s*\(")
INLINE_METHOD = re.compile(r"\bmethod\s*:\s*['\"]([A-Za-z]+)['\"]")
INTERPOLATION = re.compile(r"\$\{[^{}]*\}")
PROXY_KEY = re.compile(r'"([^"]+)"\s*:\s*\{\s*target\s*:')


def _skip_string(text: str, start: int) -> int:
    """Return the index just past the string opening at `start`."""
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == quote:
            return i + 1
        i += 1
    return len(text)


def _skip_line_comment(text: str, start: int) -> int:
    end = text.find("\n", start)
    return len(text) if end == -1 else end + 1


def _skip_block_comment(text: str, start: int) -> int:
    end = text.find("*/", start + 2)
    return len(text) if end == -1 else end + 2


def iter_literals(text: str) -> Iterator[tuple[str, int]]:
    """Yield (value, start) for every quoted literal, skipping comments.

    Nested template literals are not supported: the scanner closes a
    template at the first unescaped backtick and gives up at the first
    unterminated one.
    """
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in ("'", '"', "`"):
            end = _skip_string(text, i)
            if end >= len(text) and text[end - 1] != ch:
                return  # unterminated: parsing further would invent literals
            yield text[i + 1 : end - 1], i
            i = end
        elif text.startswith("//", i):
            i = _skip_line_comment(text, i)
        elif text.startswith("/*", i):
            i = _skip_block_comment(text, i)
        else:
            i += 1


def matching_paren(text: str, open_idx: int) -> int | None:
    """Index of the paren closing the one at `open_idx`, or None."""
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _skip_string(text, i)
            continue
        if text.startswith("//", i):
            i = _skip_line_comment(text, i)
            continue
        if text.startswith("/*", i):
            i = _skip_block_comment(text, i)
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def dashboard_references(text: str) -> dict[str, set[str | None]]:
    """Collect path -> {methods (None when not stated inline)} from App.jsx.

    Every slash-leading string literal counts as a reference, not only
    api()/fetch() call sites, so the /media/... video src is covered too.
    """
    references: dict[str, set[str | None]] = {}
    for value, start in iter_literals(text):
        if not value.startswith("/"):
            continue
        references.setdefault(shape_of(value), set()).add(None)
    for match in CALL_SITES.finditer(text):
        open_idx = match.end() - 1
        close_idx = matching_paren(text, open_idx)
        if close_idx is None:
            continue
        body = text[open_idx + 1 : close_idx]
        method_match = INLINE_METHOD.search(body)
        if method_match is None:
            continue
        first = body.lstrip()
        if not first or first[0] not in ("'", '"', "`"):
            continue  # a non-literal first argument (e.g. fetch(path)) is invisible
        value = next(iter_literals(first), ("", 0))[0]
        if not value.startswith("/"):
            continue
        references.setdefault(shape_of(value), set()).add(method_match.group(1).upper())
    return references


def proxy_prefixes(text: str) -> list[str]:
    return PROXY_KEY.findall(text)


def shape_of(path: str) -> str:
    """`/experiments/${x()}/revenue` -> `/experiments/{param}/revenue`."""
    normalized = INTERPOLATION.sub("{param}", path).split("?", 1)[0]
    if len(normalized) > 1:
        normalized = normalized.rstrip("/")
    return normalized


def backend_routes() -> list[tuple[str, set[str]]]:
    """Build the real app over a throwaway store and read its route table."""
    sys.path.insert(0, str(ROOT / "src"))
    from deadinternet.api.app import create_app
    from deadinternet.store import Store

    tmp = Path(tempfile.mkdtemp(prefix="api-contract-"))
    try:
        store = Store(str(tmp / "lab.sqlite"))
        app = create_app(store)
        routes = []
        for route in app.routes:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None)
            if path is None or methods is None or path in DOCS_ROUTES:
                continue
            routes.append((path, set(methods)))
        store.close()
        return routes
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def route_matches(route: str, reference: str) -> bool:
    """Does the backend serve the path the dashboard sends? A route param
    accepts anything in its place; a dashboard interpolation may only fill
    a route param, never a fixed segment."""
    route_segments = route.strip("/").split("/")
    reference_segments = reference.strip("/").split("/")
    if len(route_segments) != len(reference_segments):
        return False
    return all(
        actual == called or actual.startswith("{")
        for actual, called in zip(route_segments, reference_segments)
    )


def prefix_matches(route: str, prefix: str) -> bool:
    return route == prefix or route.startswith(prefix + "/")


def check(
    routes: list[tuple[str, set[str]]],
    dashboard: dict[str, set[str | None]],
    prefixes: list[str],
) -> tuple[list[str], list[str]]:
    """Apply the contract rules to already-collected inputs.

    Returns (ok lines, failures) in print order, so main() and the pytest
    suite (US-049) run the exact same rules: the suite feeds fixture
    dashboard/vite texts through here instead of re-implementing them.
    """
    failures: list[str] = []
    oks: list[str] = []
    for reference in sorted(dashboard):
        methods = dashboard[reference]
        matched = [(path, served) for path, served in routes if route_matches(path, reference)]
        if not matched:
            failures.append(f"dashboard calls {reference} but no backend route has that shape")
            continue
        declared = {method for method in methods if method is not None}
        served_everywhere = set().union(*(served for _path, served in matched))
        for method in sorted(declared):
            if method not in served_everywhere:
                failures.append(
                    f"dashboard sends {method} {reference} "
                    f"but the backend serves only {sorted(served_everywhere)}"
                )
        label = "/".join(sorted(declared)) if declared else "any method"
        detail = "; ".join(f"{path} serves {sorted(served)}" for path, served in sorted(matched))
        oks.append(f"  ok [{label}] {reference} -> {detail}")
    for prefix in sorted(prefixes):
        matched = [path for path, _served in routes if prefix_matches(path, prefix)]
        if not matched:
            failures.append(f"vite proxies {prefix} but no backend route starts with it")
            continue
        oks.append(f"  ok proxy {prefix} -> {matched[0]}{'...' if len(matched) > 1 else ''}")
    for reference in sorted(dashboard):
        covering = [
            prefix for prefix in prefixes
            if reference == prefix or reference.startswith(prefix + "/")
        ]
        if not covering:
            failures.append(
                f"dashboard calls {reference} but no vite proxy prefix covers it "
                f"(the dev server cannot forward it to the backend)"
            )
        else:
            oks.append(f"  ok covered {reference} via {covering[0]}")
    return oks, failures


def main() -> int:
    routes = backend_routes()
    dashboard = dashboard_references(DASHBOARD.read_text(encoding="utf-8"))
    prefixes = proxy_prefixes(VITE_CONFIG.read_text(encoding="utf-8"))

    print(f"dashboard references: {len(dashboard)} distinct paths in {DASHBOARD.name}")
    print(f"vite proxy prefixes:  {len(prefixes)} in {VITE_CONFIG.name}")
    print(f"backend routes:       {len(routes)} served by create_app (docs routes excluded)")

    oks, failures = check(routes, dashboard, prefixes)
    for line in oks:
        print(line)

    if failures:
        print("\nAPI contract broken:")
        for failure in failures:
            print(f"  FAIL {failure}")
        return 1
    print("\nAPI contract OK: every dashboard path and proxy prefix is served.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
