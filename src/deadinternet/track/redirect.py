"""Resolve a tracking code to a destination and record one click."""

import hashlib

from deadinternet.domain.experiment import Affiliate, OwnOffer


class UnconfiguredDestination(KeyError):
    """The code is known, but its merchant has no saved offer URL."""


# US-042: known link-preview fetchers. A hit from one of these still gets
# its redirect — the preview must show the target — but never a counted
# click. Substring match on the lowercased User-Agent header.
PREVIEW_BOTS = (
    "slackbot",
    "facebookexternalhit",
    "twitterbot",
    "telegrambot",
    "whatsapp",
    "discordbot",
    "linkedinbot",
    "googlebot",
)


def is_preview_bot(user_agent: str | None) -> bool:
    """True when the user agent names a link-preview fetcher (US-042)."""
    agent = (user_agent or "").lower()
    return any(marker in agent for marker in PREVIEW_BOTS)


def hash_ip(salt: str, ip: str) -> str:
    """Salted SHA-256 of the visitor address (US-042): the click log keeps
    a stable dedupe key without ever storing the raw IP."""
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()


def destination_for(store, code: str) -> str:
    """Operator-configured offer URL for this code. The code resolves
    through the store's tracking_codes index (US-042) instead of scanning
    every stored experiment."""
    experiment_id = store.experiment_id_for_code(code)
    if experiment_id is None:
        raise KeyError(code)
    money = store.get_experiment(experiment_id).money
    if isinstance(money, OwnOffer) and money.tracking_code == code:
        return money.offer_url
    if isinstance(money, Affiliate) and money.tracking_code == code:
        offer = store.get_offer(money.merchant)
        url = (offer or {}).get("url") or ""
        if not url:
            raise UnconfiguredDestination(
                f"merchant {money.merchant} has no offer url; save one with POST /offers"
            )
        return url
    raise KeyError(code)


def hit(
    store,
    code: str,
    ip_hash: str | None = None,
    user_agent: str | None = None,
) -> tuple[int, str]:
    """Return the click count and the destination URL for `code`.

    Without ip_hash (the admin app's local-dev path) every hit counts.
    With ip_hash (the public app) the store decides: the first hit from a
    visitor on a code within the dedupe window counts, and later ones
    redirect on the same destination but log uncounted.
    """
    destination = destination_for(store, code)
    count = int(store.add_click(code, ip_hash=ip_hash, user_agent=user_agent))
    return count, destination
