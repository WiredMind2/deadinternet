import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from deadinternet.api import create_app
from deadinternet.domain.experiment import Affiliate
from deadinternet.public_app import _BUSY_TIMEOUT_MS, _FloodGuard, create_public_app
from tests.helpers import experiment, open_store


def _concrete(path: str) -> str:
    """A requestable stand-in for a templated admin path."""
    return re.sub(r"\{[^}]+\}", "stub", path)


def _offer_store(tmp_path):
    """One lab with a clickable code-a."""
    store = open_store(tmp_path)
    store.upsert_offer("acme", "Acme", "https://acme.test/deal", merchant="acme")
    store.insert_experiment(
        experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    )
    return store


def test_the_public_app_has_exactly_one_route(tmp_path):
    app = create_public_app(open_store(tmp_path))
    routes = [
        (route.path, sorted(route.methods - {"HEAD", "OPTIONS"}))
        for route in app.routes
    ]
    assert routes == [("/r/{code}", ["GET"])]


def test_every_admin_route_returns_404_on_the_public_app(tmp_path):
    """US-034: the public app serves clicks, not the lab's write surface.

    Driven off the admin app's own route table, so an admin route added
    later is automatically asserted to stay absent here.
    """
    store = open_store(tmp_path)
    admin = create_app(store)
    public = create_public_app(store)
    with TestClient(public) as client:
        for route in admin.routes:
            if route.path == "/r/{code}":
                # The one route both apps share by design.
                continue
            path = _concrete(route.path)
            methods = getattr(route, "methods", None) or {"GET"}
            for method in sorted(methods - {"HEAD", "OPTIONS"}):
                response = client.request(method, path)
                assert response.status_code == 404, f"{method} {path} is exposed"


def test_a_public_click_is_logged_exactly_like_an_admin_click(tmp_path):
    """Both apps funnel through hit(), so one shared counter and click log."""
    store = open_store(tmp_path)
    store.upsert_offer("acme", "Acme", "https://acme.test/deal", merchant="acme")
    store.insert_experiment(
        experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    )
    with TestClient(create_app(store)) as admin, TestClient(create_public_app(store)) as public:
        via_public = public.get("/r/code-a", follow_redirects=False)
        via_admin = admin.get("/r/code-a", follow_redirects=False)
    assert via_public.status_code == 302
    assert via_admin.status_code == 302
    assert via_public.headers["location"] == "https://acme.test/deal"
    assert via_admin.headers["location"] == "https://acme.test/deal"
    assert store.get_experiment("exp-a").clicks == 2
    assert len(store.list_click_times("exp-a")) == 2


def test_an_unknown_code_is_a_404_without_store_details(tmp_path):
    store = open_store(tmp_path)
    store.insert_experiment(experiment(id="exp-a"))
    with TestClient(create_public_app(store)) as client:
        response = client.get("/r/missing", follow_redirects=False)
    assert response.status_code == 404
    assert response.json()["detail"] == "unknown tracking code"
    assert store.get_experiment("exp-a").clicks == 0
    assert store.list_click_times("exp-a") == []


def test_an_unconfigured_merchant_is_a_404_without_naming_it(tmp_path):
    """The admin app names the merchant and its POST /offers fix in the
    detail; the public app mirrors the 404 and the no-click effect while
    deliberately saying nothing about the store."""
    store = open_store(tmp_path)
    store.insert_experiment(
        experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    )
    with TestClient(create_app(store)) as admin, TestClient(create_public_app(store)) as public:
        via_admin = admin.get("/r/code-a", follow_redirects=False)
        via_public = public.get("/r/code-a", follow_redirects=False)
    assert via_admin.status_code == 404
    assert "acme" in via_admin.json()["detail"]
    assert via_public.status_code == 404
    assert via_public.json()["detail"] == "unknown tracking code"
    assert store.get_experiment("exp-a").clicks == 0
    assert store.list_click_times("exp-a") == []


def test_main_public_serves_the_click_app_on_its_own_port(monkeypatch, tmp_path):
    seen = {}

    def fake_create_public_app(store):
        seen["store"] = store
        return "public-app"

    def fake_run(app, host, port):
        seen["app"] = app
        seen["host"] = host
        seen["port"] = port

    monkeypatch.setattr("deadinternet.__main__.create_public_app", fake_create_public_app)
    monkeypatch.setattr("deadinternet.__main__.uvicorn.run", fake_run)
    monkeypatch.setattr("deadinternet.__main__.Store", lambda path: path)
    monkeypatch.delenv("DEADINTERNET_PUBLIC_PORT", raising=False)
    monkeypatch.delenv("DEADINTERNET_PUBLIC_HOST", raising=False)
    monkeypatch.chdir(tmp_path)

    from deadinternet.__main__ import main_public

    main_public()
    assert seen["app"] == "public-app"
    assert seen["host"] == "127.0.0.1"
    assert seen["port"] == 8001
    repo_db = Path(__file__).resolve().parents[1] / "data" / "deadinternet.sqlite"
    assert seen["store"] == str(repo_db)


def test_the_public_port_comes_from_the_argument_then_the_env(monkeypatch, tmp_path):
    seen = {}

    def fake_run(app, host, port):
        seen["port"] = port

    monkeypatch.setattr("deadinternet.__main__.create_public_app", lambda store: "app")
    monkeypatch.setattr("deadinternet.__main__.uvicorn.run", fake_run)
    monkeypatch.setattr("deadinternet.__main__.Store", lambda path: path)
    monkeypatch.delenv("DEADINTERNET_PUBLIC_PORT", raising=False)
    monkeypatch.chdir(tmp_path)

    from deadinternet.__main__ import main_public

    main_public(port=9001)
    assert seen["port"] == 9001
    monkeypatch.setenv("DEADINTERNET_PUBLIC_PORT", "9002")
    main_public()
    assert seen["port"] == 9002
    # An explicit port beats the environment.
    main_public(port=9003)
    assert seen["port"] == 9003


def test_dispatch_serves_the_admin_by_default_and_the_click_app_on_public(monkeypatch):
    calls = []
    monkeypatch.setattr("deadinternet.__main__.main", lambda: calls.append(("admin", None)))
    monkeypatch.setattr(
        "deadinternet.__main__.main_public",
        lambda port=None: calls.append(("public", port)),
    )

    from deadinternet.__main__ import _dispatch

    _dispatch([])
    assert calls == [("admin", None)]
    _dispatch(["--public"])
    assert calls[-1] == ("public", None)
    _dispatch(["--public", "9101"])
    assert calls[-1] == ("public", 9101)


def test_an_unsafe_or_dot_only_code_is_404_before_any_store_call(tmp_path):
    """US-042: a code the store could never have minted (US-024 refuses
    such codes on every creation path) is refused at the door — no
    experiment lookup under the global lock, no counter move, no log row.
    (%2e%2e is how a dot-only code reaches the handler: httpx normalises
    a literal /r/.. away before it is ever routed.)"""
    store = _offer_store(tmp_path)
    with TestClient(create_public_app(store)) as client:
        for path in ("/r/%2e%2e", "/r/bad%20code", "/r/a$b"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 404, path
            assert response.json()["detail"] == "unknown tracking code"
    assert store.get_experiment("exp-a").clicks == 0
    rows = store._conn.execute("SELECT COUNT(*) AS n FROM clicks").fetchone()["n"]
    assert rows == 0


@pytest.mark.parametrize(
    "agent",
    [
        "Slackbot-LinkExpanding 1.1 (+https://api.slack.com/robots)",
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Twitterbot/2.0 (+https://developer.twitter.com/en/docs/twitter-for-websites/cards)",
        "TelegramBot (like TwitterBot)",
        "WhatsApp/2.25.1 A",
        "Mozilla/5.0 (compatible; Discordbot/1.0; +https://discordapp.com)",
        "LinkedInBot/1.0 (compatible; Mozilla/5.0; Jakarta Commons-HttpClient/3.1)",
        "Googlebot/2.1 (+http://www.google.com/bot.html)",
    ],
)
def test_a_preview_bot_redirects_without_counting(tmp_path, agent):
    """US-042: a link-preview fetcher gets the same 302 a follower would
    (the preview must show the target) but no counter move and no log
    row."""
    store = _offer_store(tmp_path)
    with TestClient(create_public_app(store)) as client:
        response = client.get("/r/code-a", follow_redirects=False, headers={"User-Agent": agent})
    assert response.status_code == 302
    assert response.headers["location"] == "https://acme.test/deal"
    assert store.get_experiment("exp-a").clicks == 0
    rows = store._conn.execute("SELECT COUNT(*) AS n FROM clicks").fetchone()["n"]
    assert rows == 0


def test_a_second_click_from_the_same_ip_within_30_minutes_redirects_but_does_not_count(
    tmp_path,
):
    """US-042: first hit per code+visitor counts; the repeat still
    redirects but logs uncounted — salted ip hash and user agent kept, so
    the dedupe is auditable — and stays out of the window math."""
    store = _offer_store(tmp_path)
    with TestClient(create_public_app(store)) as client:
        first = client.get("/r/code-a", follow_redirects=False)
        second = client.get("/r/code-a", follow_redirects=False)
    assert first.status_code == second.status_code == 302
    assert second.headers["location"] == "https://acme.test/deal"
    assert store.get_experiment("exp-a").clicks == 1
    rows = store._conn.execute(
        "SELECT ip_hash, user_agent, counted FROM clicks ORDER BY id"
    ).fetchall()
    assert [row["counted"] for row in rows] == [1, 0]
    assert rows[0]["ip_hash"] == rows[1]["ip_hash"]
    assert len(rows[0]["ip_hash"]) == 64
    assert rows[0]["user_agent"] == "testclient"
    assert len(store.list_click_times("exp-a")) == 1


def test_x_forwarded_for_is_ignored_until_the_operator_opts_in(tmp_path):
    """US-042: the default is the socket address — an untrusted caller can
    write any X-Forwarded-For it likes, so different claimed addresses do
    not open a fresh dedupe window."""
    store = _offer_store(tmp_path)
    with TestClient(create_public_app(store)) as client:
        one = client.get(
            "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": "9.9.9.9"}
        )
        two = client.get(
            "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": "8.8.8.8"}
        )
    assert one.status_code == two.status_code == 302
    assert store.get_experiment("exp-a").clicks == 1
    hashes = [
        row["ip_hash"]
        for row in store._conn.execute("SELECT ip_hash FROM clicks ORDER BY id").fetchall()
    ]
    assert hashes[0] == hashes[1]


def test_trusting_the_proxy_dedupes_on_the_forwarded_address(tmp_path):
    """US-042: with public_trust_proxy set, the dedupe keys on the real
    client address the proxy forwarded, so two different visitors both
    count."""
    store = _offer_store(tmp_path)
    store.set_setting("public_trust_proxy", True)
    with TestClient(create_public_app(store)) as client:
        for ip in ("9.9.9.9", "8.8.8.8"):
            response = client.get(
                "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": ip}
            )
            assert response.status_code == 302
    assert store.get_experiment("exp-a").clicks == 2
    hashes = [
        row["ip_hash"]
        for row in store._conn.execute("SELECT ip_hash FROM clicks ORDER BY id").fetchall()
    ]
    assert hashes[0] != hashes[1]


def test_a_flood_from_one_ip_is_redirected_but_stops_counting(tmp_path):
    """US-042: after 30 hits in a minute from one address, counting stops
    and serving never does — every request still gets its 302, nothing
    500s, and the flood writes nothing at all (no counter, no log row)."""
    store = _offer_store(tmp_path)
    for n in range(40):
        store.insert_experiment(
            experiment(id=f"exp-{n}", money=Affiliate(tracking_code=f"code-{n}", merchant="acme"))
        )
    with TestClient(create_public_app(store)) as client:
        statuses = [
            client.get(f"/r/code-{n}", follow_redirects=False).status_code for n in range(40)
        ]
    assert statuses == [302] * 40
    counted = store._conn.execute("SELECT COUNT(*) AS n FROM clicks WHERE counted = 1").fetchone()["n"]
    total = store._conn.execute("SELECT COUNT(*) AS n FROM clicks").fetchone()["n"]
    assert counted == 30
    assert total == 30


def test_every_redirect_carries_no_store_and_no_referrer(tmp_path):
    """US-042: a redirect — counted or not — must not be replayed from a
    preview fetcher's cache or hand the target a referrer."""
    store = _offer_store(tmp_path)
    with TestClient(create_public_app(store)) as client:
        for headers in ({}, {"User-Agent": "Slackbot"}):
            response = client.get("/r/code-a", follow_redirects=False, headers=headers)
            assert response.status_code == 302
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["referrer-policy"] == "no-referrer"


def test_the_public_app_raises_the_busy_timeout_on_its_connection(tmp_path):
    """US-042: the connection _ThreadSafeStore reopened gets a busy timeout
    that survives admin-app contention; WAL itself is already on the file
    (store/db.py sets it at boot)."""
    store = open_store(tmp_path)
    create_public_app(store)
    assert store._conn.execute("PRAGMA busy_timeout").fetchone()[0] == _BUSY_TIMEOUT_MS
    assert store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_the_shared_admin_connection_keeps_the_raised_busy_timeout(tmp_path):
    """US-042 review: _share_sqlite reopens the admin app's connection and
    must keep the raised busy timeout there too — the admin side waits out
    public-app contention instead of quietly falling back to SQLite's 5s
    default."""
    store = open_store(tmp_path)
    create_app(store)
    assert store._conn.execute("PRAGMA busy_timeout").fetchone()[0] == _BUSY_TIMEOUT_MS


def test_a_spoofed_leftmost_forwarded_entry_does_not_mint_a_new_identity(tmp_path):
    """US-042 review: with trust on, the RIGHTMOST X-Forwarded-For entry is
    the proxy's view of the connecting client; the leftmost travels in the
    client's hands, so a spoofed leftmost must not open a fresh dedupe
    window (or flood bucket) for the same visitor."""
    store = _offer_store(tmp_path)
    store.set_setting("public_trust_proxy", True)
    with TestClient(create_public_app(store)) as client:
        first = client.get(
            "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"}
        )
        spoofed = client.get(
            "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": "9.9.9.9, 5.6.7.8"}
        )
        other = client.get(
            "/r/code-a", follow_redirects=False, headers={"X-Forwarded-For": "1.2.3.4, 7.7.7.7"}
        )
    assert first.status_code == spoofed.status_code == other.status_code == 302
    # The spoofed repeat did not count; the genuinely different visitor did.
    assert store.get_experiment("exp-a").clicks == 2
    rows = store._conn.execute(
        "SELECT ip_hash, counted FROM clicks ORDER BY id"
    ).fetchall()
    assert [row["counted"] for row in rows] == [1, 0, 1]
    assert rows[0]["ip_hash"] == rows[1]["ip_hash"]
    assert rows[2]["ip_hash"] != rows[0]["ip_hash"]


def test_the_flood_guard_keeps_memory_bounded_under_address_rotation():
    """US-042 review: an address over the limit stops growing its window
    (new hits evict the oldest stamp), and tracked addresses are capped —
    quiet ones go first, otherwise the least-recently-active — so IPv6
    rotation cannot grow the table without end."""
    guard = _FloodGuard(max_hits=5, max_addresses=50)
    for n in range(500):
        ip = f"10.{n // 256}.{n % 256}.1"
        for _ in range(10):  # well past max_hits: the window must stop growing
            guard.allows(ip)
    assert len(guard._hits) <= 50
    assert all(len(stamps) <= 6 for stamps in guard._hits.values())
