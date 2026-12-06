"""The API contract script's rules, exercised as fixtures (US-049).

scripts/check_api_contract.py stays the CI gate for the real tree; this
suite proves the RULES it applies: every drift mode is fed through the
script's own functions (check/dashboard_references/proxy_prefixes/
route_matches/prefix_matches) as fixture texts and must fail there, and
a clean fixture mirroring the real dashboard/vite pair must pass against
the route table the real create_app() serves. Nothing here asserts the
whole real tree — that stays the script's job in CI.
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import check_api_contract as contract  # noqa: E402


@pytest.fixture(scope="module")
def real_routes():
    """The route table the real create_app() serves, built once."""
    return contract.backend_routes()


def served_for(routes, reference):
    matched = [served for path, served in routes if contract.route_matches(path, reference)]
    return set().union(*matched)


# --- fixture texts ---------------------------------------------------------

CLEAN_VITE = """
export default defineConfig({
  server: { proxy: { "/experiments": { target: api } } },
});
"""

RESULTS_VITE = """
export default defineConfig({
  server: { proxy: { "/experiments": { target: api }, "/results": { target: api } } },
});
"""


def literal(text):
    """A dashboard source snippet that only mentions a path as a literal."""
    return f'const where = "{text}";'


def call(path, method=None):
    """A dashboard api() call, optionally with an inline method."""
    if method is None:
        return f'api("{path}");'
    return f'api("{path}", {{ method: "{method}" }});'


# --- rule 1: dashboard path with no backend route -------------------------


def test_dashboard_path_without_a_backend_route_fails(real_routes):
    broken = contract.dashboard_references(literal("/no-such-route-anywhere"))
    oks, failures = contract.check(real_routes, broken, contract.proxy_prefixes(CLEAN_VITE))
    assert failures == [
        "dashboard calls /no-such-route-anywhere but no backend route has that shape",
        "dashboard calls /no-such-route-anywhere but no vite proxy prefix covers it "
        "(the dev server cannot forward it to the backend)",
    ]
    # Only the proxy line said ok: the broken path produced no reference ok.
    assert oks == ["  ok proxy /experiments -> /experiments..."]


def test_dashboard_path_served_by_a_param_route_passes(real_routes):
    settings_vite = """
export default defineConfig({
  server: { proxy: { "/settings": { target: api } } },
});
"""
    clean = contract.dashboard_references(literal("/settings/render_cap"))
    _oks, failures = contract.check(real_routes, clean, contract.proxy_prefixes(settings_vite))
    assert failures == []


# --- rule 2: inline method the backend does not serve ----------------------


def test_inline_method_the_backend_does_not_serve_fails(real_routes):
    broken = contract.dashboard_references(call("/experiments", method="DELETE"))
    _oks, failures = contract.check(real_routes, broken, contract.proxy_prefixes(CLEAN_VITE))
    expected = (
        f"dashboard sends DELETE /experiments "
        f"but the backend serves only {sorted(served_for(real_routes, '/experiments'))}"
    )
    assert failures == [expected]


def test_inline_method_the_backend_serves_passes(real_routes):
    clean = contract.dashboard_references(call("/experiments", method="POST"))
    _oks, failures = contract.check(real_routes, clean, contract.proxy_prefixes(CLEAN_VITE))
    assert failures == []


# --- rule 3: proxy prefix pointing at nothing ------------------------------


def test_proxy_prefix_without_a_backend_route_fails(real_routes):
    ghost_vite = """
export default defineConfig({
  server: { proxy: { "/ghost-prefix": { target: api } } },
});
"""
    oks, failures = contract.check(real_routes, {}, contract.proxy_prefixes(ghost_vite))
    assert failures == ["vite proxies /ghost-prefix but no backend route starts with it"]
    assert oks == []


def test_proxy_prefix_pointing_at_a_route_passes(real_routes):
    _oks, failures = contract.check(real_routes, {}, contract.proxy_prefixes(CLEAN_VITE))
    assert failures == []


# --- rule 4: dashboard path needs proxy coverage ---------------------------


def test_dashboard_path_without_proxy_coverage_fails(real_routes):
    dashboard = contract.dashboard_references(literal("/results"))
    oks, failures = contract.check(real_routes, dashboard, contract.proxy_prefixes(CLEAN_VITE))
    assert failures == [
        "dashboard calls /results but no vite proxy prefix covers it "
        "(the dev server cannot forward it to the backend)"
    ]
    # The shape rule still said ok: this is exactly the gap that let a dead
    # /settings call pass the earlier rules.
    assert "  ok [any method] /results -> /results serves ['GET']" in oks


def test_every_dashboard_path_covered_by_a_prefix_passes(real_routes):
    dashboard = contract.dashboard_references(literal("/results") + "\n" + literal("/experiments"))
    _oks, failures = contract.check(real_routes, dashboard, contract.proxy_prefixes(RESULTS_VITE))
    assert failures == []


# --- the pieces underneath the rules ---------------------------------------


def test_route_matches_shapes():
    matches = contract.route_matches
    assert matches("/experiments", "/experiments")
    assert matches("/experiments/{experiment_id}/approve", "/experiments/abc/approve")
    assert matches("/r/{code}", "/r/{param}")  # an interpolation may fill a param
    assert not matches("/experiments/{experiment_id}", "/experiments")
    assert not matches("/settings/{key}", "/settings/a/b")
    assert not matches("/catalog", "/catalog/{param}")  # interpolation never fills a literal
    assert not matches("/catalog", "/catalogs")


def test_prefix_matches_paths():
    matches = contract.prefix_matches
    assert matches("/experiments", "/experiments")
    assert matches("/experiments/{id}/approve", "/experiments")
    assert not matches("/experimentsx", "/experiments")
    assert not matches("/r/{code}", "/media")


def test_shape_of_normalizes_interpolations_and_queries():
    shape = contract.shape_of
    assert shape("/experiments/${id()}/revenue") == "/experiments/{param}/revenue"
    assert shape("/settings/render_cap?x=1") == "/settings/render_cap"
    assert shape("/media/${id}/") == "/media/{param}"
    assert shape("/") == "/"


def test_dashboard_references_collects_literals_and_inline_methods():
    text = "\n".join(
        [
            'const where = "/experiments";',
            'api("/experiments", { method: "POST" });',
            "`/media/${id}`",  # template literal counts as a reference too
            'fetch(path, { method: "POST" });',  # non-literal first arg is invisible
        ]
    )
    references = contract.dashboard_references(text)
    assert references == {"/experiments": {None, "POST"}, "/media/{param}": {None}}


def test_dashboard_references_skips_comments():
    text = "\n".join(
        [
            '// "/ghost-in-a-comment"',
            '/* "/ghost-in-a-block" */',
            'const where = "/results";',
        ]
    )
    references = contract.dashboard_references(text)
    assert references == {"/results": {None}}


# --- the CLI surface maps failures to the exit code ------------------------


def _write_fixtures(tmp_path, dashboard, vite):
    (tmp_path / "App.jsx").write_text(dashboard, encoding="utf-8")
    (tmp_path / "vite.config.js").write_text(vite, encoding="utf-8")
    return tmp_path / "App.jsx", tmp_path / "vite.config.js"


def test_main_exits_zero_on_a_clean_pair(monkeypatch, tmp_path, capsys, real_routes):
    dashboard_path, vite_path = _write_fixtures(
        tmp_path, literal("/experiments"), CLEAN_VITE
    )
    monkeypatch.setattr(contract, "DASHBOARD", dashboard_path)
    monkeypatch.setattr(contract, "VITE_CONFIG", vite_path)
    monkeypatch.setattr(contract, "backend_routes", lambda: real_routes)

    assert contract.main() == 0
    out = capsys.readouterr().out
    assert "API contract OK" in out
    assert "ok covered /experiments via /experiments" in out


def test_main_exits_one_and_prints_the_failure(monkeypatch, tmp_path, capsys, real_routes):
    dashboard_path, vite_path = _write_fixtures(
        tmp_path, literal("/no-such-route-anywhere"), CLEAN_VITE
    )
    monkeypatch.setattr(contract, "DASHBOARD", dashboard_path)
    monkeypatch.setattr(contract, "VITE_CONFIG", vite_path)
    monkeypatch.setattr(contract, "backend_routes", lambda: real_routes)

    assert contract.main() == 1
    out = capsys.readouterr().out
    assert "API contract broken:" in out
    assert "FAIL dashboard calls /no-such-route-anywhere" in out


def test_the_real_route_table_serves_the_fixture_paths(real_routes):
    """The fixtures above lean on /experiments and /results existing; if the
    backend drops them the fixtures went stale and must be re-derived."""
    assert served_for(real_routes, "/experiments") >= {"GET", "POST"}
    assert served_for(real_routes, "/results") >= {"GET"}
