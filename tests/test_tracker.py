import pytest

from deadinternet.domain.experiment import Affiliate, OwnOffer
from deadinternet.track.redirect import UnconfiguredDestination, hash_ip, hit, is_preview_bot
from tests.helpers import experiment, open_store


def test_click_increments_only_that_experiment(tmp_path):
    store = open_store(tmp_path)
    store.upsert_offer("acme", "Acme", "https://acme.test/deal", merchant="acme")
    store.upsert_offer("other", "Other", "https://other.test/deal", merchant="other")
    first = experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    second = experiment(id="exp-b", money=Affiliate(tracking_code="code-b", merchant="other"))
    store.insert_experiment(first)
    store.insert_experiment(second)

    count, url = hit(store, "code-a")
    assert count == 1
    assert url == "https://acme.test/deal"
    assert store.get_experiment("exp-a").clicks == 1
    assert store.get_experiment("exp-b").clicks == 0

    count, url = hit(store, "code-a")
    assert count == 2
    assert url == "https://acme.test/deal"
    assert store.get_experiment("exp-a").clicks == 2
    assert store.get_experiment("exp-b").clicks == 0

    count, url = hit(store, "code-b")
    assert count == 1
    assert url == "https://other.test/deal"
    assert store.get_experiment("exp-a").clicks == 2
    assert store.get_experiment("exp-b").clicks == 1


def test_affiliate_click_without_a_saved_offer_url_does_not_click(tmp_path):
    store = open_store(tmp_path)
    store.insert_experiment(
        experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    )
    with pytest.raises(UnconfiguredDestination):
        hit(store, "code-a")
    assert store.get_experiment("exp-a").clicks == 0


def test_own_offer_click_uses_the_offer_url(tmp_path):
    store = open_store(tmp_path)
    store.insert_experiment(
        experiment(
            id="exp-own",
            money=OwnOffer(tracking_code="own-1", offer_url="https://shop.test/deal"),
        )
    )
    count, url = hit(store, "own-1")
    assert count == 1
    assert url == "https://shop.test/deal"
    assert store.get_experiment("exp-own").clicks == 1


def test_unknown_code_does_not_click(tmp_path):
    store = open_store(tmp_path)
    store.insert_experiment(experiment(id="exp-a"))
    with pytest.raises(KeyError):
        hit(store, "missing")
    assert store.get_experiment("exp-a").clicks == 0


def test_hit_records_the_visitor_hash_and_agent_when_given(tmp_path):
    """US-042: the public path passes the salted ip hash and user agent
    through hit(); the plain admin path logs neither, and every plain hit
    counts."""
    store = open_store(tmp_path)
    store.upsert_offer("acme", "Acme", "https://acme.test/deal", merchant="acme")
    store.insert_experiment(
        experiment(id="exp-a", money=Affiliate(tracking_code="code-a", merchant="acme"))
    )
    count, url = hit(store, "code-a", ip_hash="abc123", user_agent="Mozilla/5.0")
    assert (count, url) == (1, "https://acme.test/deal")
    rows = store._conn.execute(
        "SELECT ip_hash, user_agent, counted FROM clicks ORDER BY id"
    ).fetchall()
    assert [tuple(row) for row in rows] == [("abc123", "Mozilla/5.0", 1)]

    count, url = hit(store, "code-a")
    assert count == 2
    rows = store._conn.execute(
        "SELECT ip_hash, user_agent, counted FROM clicks ORDER BY id"
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("abc123", "Mozilla/5.0", 1),
        (None, None, 1),
    ]


def test_preview_bot_detection_is_a_case_insensitive_substring():
    """US-042: the named link-preview fetchers are caught whatever their
    casing or version suffix; a browser agent is not."""
    assert is_preview_bot("Mozilla/5.0 (compatible; SLACKBOT-LINKEXPANDING 1.1)")
    assert is_preview_bot("facebookexternalhit/1.1")
    assert is_preview_bot("Twitterbot/2.0")
    assert is_preview_bot("TelegramBot (like TwitterBot)")
    assert is_preview_bot("WhatsApp/2.25.1 A")
    assert is_preview_bot("Discordbot/1.0")
    assert is_preview_bot("LinkedInBot/1.0")
    assert is_preview_bot("Googlebot")
    assert not is_preview_bot("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120.0")
    assert not is_preview_bot("")
    assert not is_preview_bot(None)


def test_hash_ip_is_salted_and_stable():
    """US-042: the same salt+address always hashes the same, different
    salts or addresses never collide — and the raw address is nowhere in
    the digest."""
    first = hash_ip("salt-a", "10.0.0.1")
    assert first == hash_ip("salt-a", "10.0.0.1")
    assert first != hash_ip("salt-b", "10.0.0.1")
    assert first != hash_ip("salt-a", "10.0.0.2")
    assert len(first) == 64
