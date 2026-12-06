"""The internet-facing click app: GET /r/{code} and nothing else (US-034).

The admin API (api/app.py) keeps its own /r/{code} route for local dev
convenience and the vite dev proxy; THIS app is the one an operator
exposes to the open internet, because it mounts no write surface at all.
"""

import threading
import time
from collections import deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from deadinternet.api.app import _SAFE_CODE_RE, _ThreadSafeStore
from deadinternet.track.redirect import destination_for, hash_ip, hit, is_preview_bot

# US-042: how many non-bot hits one address may send within the window
# before the app stops counting it. Counting stops; serving never does.
# The guard is per process (in memory): a restart resets it.
_RATE_LIMIT_HITS = 30
_RATE_WINDOW_SECONDS = 60.0
# Upper bound on addresses tracked at once: past it, the guard forgets
# quiet addresses first and otherwise drops the least-recently-active, so
# address rotation cannot grow memory without end.
_MAX_TRACKED_ADDRESSES = 10_000
# US-042: the public connection waits out admin-app write contention
# instead of failing at SQLite's 5s default.
_BUSY_TIMEOUT_MS = 30000


class _FloodGuard:
    """Sliding-window per-address hit rate (US-042).

    An address sending more than _RATE_LIMIT_HITS non-bot requests within
    _RATE_WINDOW_SECONDS is flooding: the app keeps redirecting it but
    writes nothing for it — no counter move, no log row — so a burst
    cannot queue writes behind the admin app's own transactions. Hits that
    merely repeat (already deduped) still count toward the flood, so a
    replay hammer sheds its writes too.

    Memory is bounded two ways (review fix): an address's window keeps at
    most _RATE_LIMIT_HITS + 1 stamps — once it is over the limit every new
    hit evicts the oldest stamp instead of growing the deque — and at most
    _MAX_TRACKED_ADDRESSES are tracked at once. When a new address arrives
    past the cap, quiet addresses are forgotten first and otherwise the
    least-recently-active one is dropped, so IPv6 rotation cannot grow the
    table without end.
    """

    def __init__(
        self,
        max_hits: int = _RATE_LIMIT_HITS,
        max_addresses: int = _MAX_TRACKED_ADDRESSES,
    ) -> None:
        self._max_hits = max_hits
        self._max_addresses = max_addresses
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def allows(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            self._calls += 1
            if self._calls % 1024 == 0:
                self._forget_stale(now)
            if ip not in self._hits and len(self._hits) >= self._max_addresses:
                self._evict_one(now)
            hits = self._hits.setdefault(ip, deque())
            while hits and now - hits[0] > _RATE_WINDOW_SECONDS:
                hits.popleft()
            hits.append(now)
            if len(hits) > self._max_hits + 1:
                hits.popleft()
            return len(hits) <= self._max_hits

    def _forget_stale(self, now: float) -> None:
        """Periodically forget addresses that have gone quiet, so the table
        does not grow with every scanner on the net."""
        for address in list(self._hits):
            stamps = self._hits[address]
            if not stamps or now - stamps[-1] > _RATE_WINDOW_SECONDS:
                del self._hits[address]

    def _evict_one(self, now: float) -> None:
        """Make room for a new address at the cap: a quiet address goes
        first, otherwise the least-recently-active one."""
        victim = None
        victim_latest = None
        for address, stamps in list(self._hits.items()):
            latest = stamps[-1] if stamps else 0.0
            if now - latest > _RATE_WINDOW_SECONDS:
                del self._hits[address]
                return
            if victim is None or latest < victim_latest:
                victim, victim_latest = address, latest
        if victim is not None:
            del self._hits[victim]


def create_public_app(store) -> FastAPI:
    """Serve the tracking redirect on the lab's store, with no admin route.

    The store gets the same treatment the admin app applies:
    _ThreadSafeStore reopens the file connection for FastAPI's worker
    threads and serializes every call, so concurrent clicks cannot
    interleave transactions on one connection. The helper is imported
    from api.app (which this story does not modify) so the two apps
    share the connection identically instead of drifting copies.
    """
    store = _ThreadSafeStore(store)
    _raise_busy_timeout(store)
    flood = _FloodGuard()
    # No docs or schema routes: the public surface advertises nothing
    # beyond the redirect itself.
    app = FastAPI(title="Dead Internet clicks", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/r/{code}")
    def redirect_click(code: str, request: Request):
        # A code the store could never have minted (US-024 already refuses
        # such codes on every creation path) is a 404 at the door, before
        # any store call: junk requests must not buy a lookup under the
        # global lock.
        if not _SAFE_CODE_RE.fullmatch(code) or not code.strip("."):
            raise HTTPException(status_code=404, detail="unknown tracking code")
        agent = request.headers.get("user-agent") or ""
        ip = _client_ip(request, store)
        try:
            if is_preview_bot(agent) or not flood.allows(ip):
                # Preview bots and floods still get their destination — the
                # preview or follower lands on the offer — but the store is
                # only read here, never written.
                destination = destination_for(store, code)
            else:
                # hit() owns the counter+log transaction on the same store
                # the admin app uses. It raises KeyError for an unknown
                # code, and UnconfiguredDestination (a KeyError subclass)
                # when the code's merchant has no saved offer url. Both
                # answer one generic 404, so the open internet learns
                # nothing about the store.
                _count, destination = hit(
                    store,
                    code,
                    ip_hash=hash_ip(store.click_salt, ip),
                    user_agent=agent,
                )
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown tracking code") from None
        response = RedirectResponse(url=destination, status_code=302)
        # Preview fetchers and browsers must not replay a redirect from
        # cache or hand the target a referrer (US-042).
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return app


def _raise_busy_timeout(store) -> None:
    """Raise the busy timeout on the reopened file connection (US-042).

    WAL itself is already a property of the file (store/db.py sets it at
    boot), but the busy timeout is per connection, and _ThreadSafeStore
    has just replaced the connection — so this runs after the wrap. The
    admin app's connection is untouched.
    """
    conn = getattr(getattr(store, "_store", None), "_conn", None)
    if conn is not None:
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")


def _client_ip(request: Request, store) -> str:
    """The address the dedupe and flood guard key on.

    X-Forwarded-For is believed only when the operator opted in (the
    `public_trust_proxy` settings key): behind a proxy the socket address
    is the proxy itself, but an untrusted caller can write any XFF it
    likes, so the default stays the socket address. With trust on, the
    RIGHTMOST entry is taken — it is the one the proxy appended for the
    connecting client, while the leftmost entries travel through the
    client's hands and would let one visitor mint a fresh identity per
    request (defeating both the dedupe and the flood guard).
    """
    if store.get_setting("public_trust_proxy", False):
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    client = request.client
    return client.host if client is not None else ""
