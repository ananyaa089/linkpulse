import pytest

from app.config import get_settings
from app.services.ratelimit import take
from tests.conftest import signup_and_login


@pytest.fixture
def limits_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "rate_limit_enabled", True)
    # Refill is tiny so tests are deterministic: effectively a hard cap of `capacity`.
    monkeypatch.setattr(s, "ip_bucket_capacity", 1000)
    monkeypatch.setattr(s, "ip_bucket_refill_per_sec", 0.001)
    monkeypatch.setattr(s, "user_bucket_capacity", 1000)
    monkeypatch.setattr(s, "user_bucket_refill_per_sec", 0.001)
    return s


def test_bucket_allows_burst_then_blocks():
    results = [take("rl:test:a", capacity=3, refill_per_sec=0.001)[0] for _ in range(5)]
    assert results == [True, True, True, False, False]


def test_blocked_call_reports_retry_after():
    for _ in range(2):
        take("rl:test:b", capacity=2, refill_per_sec=0.5)
    allowed, retry = take("rl:test:b", capacity=2, refill_per_sec=0.5)
    assert not allowed
    assert 0 < retry <= 2.0  # one token at 0.5/s = 2s


def test_bucket_refills_over_time():
    import time

    for _ in range(2):
        take("rl:test:c", capacity=2, refill_per_sec=20)
    assert take("rl:test:c", capacity=2, refill_per_sec=20)[0] is False
    time.sleep(0.2)  # 20/s * 0.2s = 4 tokens, capped at capacity
    assert take("rl:test:c", capacity=2, refill_per_sec=20)[0] is True


def test_buckets_are_independent():
    take("rl:test:d1", capacity=1, refill_per_sec=0.001)
    assert take("rl:test:d1", capacity=1, refill_per_sec=0.001)[0] is False
    assert take("rl:test:d2", capacity=1, refill_per_sec=0.001)[0] is True


def test_per_ip_limit_returns_429_with_retry_after(client, limits_on, monkeypatch):
    monkeypatch.setattr(limits_on, "ip_bucket_capacity", 3)
    body = {"email": "x@example.com", "password": "wrong-password"}
    statuses = [client.post("/auth/login", json=body).status_code for _ in range(5)]
    assert statuses[:3] == [401, 401, 401]
    assert statuses[3:] == [429, 429]

    r = client.post("/auth/login", json=body)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) >= 1


def test_per_user_limit_is_isolated_between_users(client, limits_on, monkeypatch):
    alice = signup_and_login(client, "alice@example.com")
    bob = signup_and_login(client, "bob@example.com")
    monkeypatch.setattr(limits_on, "user_bucket_capacity", 2)

    assert client.get("/links", headers=alice).status_code == 200
    assert client.get("/links", headers=alice).status_code == 200
    assert client.get("/links", headers=alice).status_code == 429
    # Bob has his own bucket
    assert client.get("/links", headers=bob).status_code == 200


def test_redirects_have_their_own_ip_limit(client, limits_on, make_link, monkeypatch):
    link = make_link()
    monkeypatch.setattr(limits_on, "redirect_bucket_capacity", 2)
    monkeypatch.setattr(limits_on, "redirect_bucket_refill_per_sec", 0.001)
    codes = [client.get(f"/{link['code']}", follow_redirects=False).status_code for _ in range(4)]
    assert codes == [302, 302, 429, 429]


def test_limiter_fails_open_when_redis_is_down(client, limits_on, monkeypatch):
    from app.redis_client import get_redis

    def boom(*a, **k):
        raise ConnectionError("down")

    monkeypatch.setattr(get_redis(), "eval", boom)
    r = client.post("/auth/login", json={"email": "x@example.com", "password": "password123"})
    assert r.status_code == 401  # reached the handler, not blocked


def test_forged_x_forwarded_for_cannot_dodge_ip_limit(client, limits_on, monkeypatch):
    """A client that invents left-hand X-Forwarded-For entries must still share one bucket."""
    monkeypatch.setattr(limits_on, "trust_proxy_headers", True)
    monkeypatch.setattr(limits_on, "trusted_proxy_hops", 1)
    monkeypatch.setattr(limits_on, "ip_bucket_capacity", 2)
    body = {"email": "x@example.com", "password": "wrong-password"}
    statuses = []
    for i in range(4):
        # The proxy appends the real client address (203.0.113.7) on the right.
        xff = f"10.0.0.{i}, 203.0.113.7"
        statuses.append(
            client.post("/auth/login", json=body, headers={"X-Forwarded-For": xff}).status_code
        )
    assert statuses == [401, 401, 429, 429]
