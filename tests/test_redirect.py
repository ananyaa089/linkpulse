from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.db import engine
from app.models import Click
from app.redis_client import get_redis


def test_redirect_302_and_click_logged(client, db, make_link):
    link = make_link("https://example.com/landing")
    r = client.get(
        f"/{link['code']}",
        follow_redirects=False,
        headers={"Referer": "https://news.example/post", "User-Agent": "pytest-agent"},
    )
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/landing"

    # TestClient runs background tasks before returning, so the click is already written.
    clicks = db.query(Click).all()
    assert len(clicks) == 1
    assert clicks[0].link_id == link["id"]
    assert clicks[0].referrer == "https://news.example/post"
    assert clicks[0].user_agent == "pytest-agent"


def test_click_without_referrer_is_stored_as_null(client, db, make_link):
    link = make_link()
    client.get(f"/{link['code']}", follow_redirects=False)
    assert db.query(Click).one().referrer is None


def test_second_hit_is_served_from_redis(client, make_link):
    link = make_link("https://example.com/cached")
    code = link["code"]
    assert get_redis().get(f"link:{code}") is None

    assert client.get(f"/{code}", follow_redirects=False).status_code == 302
    assert get_redis().get(f"link:{code}") is not None  # populated on first (miss) request

    # Remove the row behind the cache's back. If the next redirect still works,
    # it can only have come from Redis, not Postgres.
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM clicks"))
        conn.execute(text("DELETE FROM links"))
    r = client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/cached"


def test_update_invalidates_cache(client, auth, make_link):
    link = make_link("https://example.com/old")
    client.get(f"/{link['code']}", follow_redirects=False)  # warm the cache
    client.patch(
        f"/links/{link['id']}", json={"target_url": "https://example.com/new"}, headers=auth
    )
    r = client.get(f"/{link['code']}", follow_redirects=False)
    assert r.headers["location"] == "https://example.com/new"


def test_delete_invalidates_cache(client, auth, make_link):
    link = make_link()
    client.get(f"/{link['code']}", follow_redirects=False)
    client.delete(f"/links/{link['id']}", headers=auth)
    assert client.get(f"/{link['code']}", follow_redirects=False).status_code == 404


def test_unknown_code_404_and_negative_cached(client):
    r = client.get("/doesnotexist", follow_redirects=False)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert get_redis().get("link:doesnotexist") == "__missing__"


def test_expired_link_is_410(client, db, make_link):
    link = make_link(expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    # Move the expiry into the past directly in the DB.
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE links SET expires_at = now() - interval '1 minute' WHERE id = :i"),
            {"i": link["id"]},
        )
    r = client.get(f"/{link['code']}", follow_redirects=False)
    assert r.status_code == 410
    assert r.json()["error"]["code"] == "gone"
    assert db.query(Click).count() == 0  # expired hits aren't counted as clicks


def test_cached_link_respects_expiry(client, make_link):
    link = make_link(expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    client.get(f"/{link['code']}", follow_redirects=False)  # cache it
    # Overwrite the cache entry with an expiry in the past.
    import json

    key = f"link:{link['code']}"
    entry = json.loads(get_redis().get(key))
    entry["exp"] = datetime.now(UTC).timestamp() - 5
    get_redis().set(key, json.dumps(entry))
    assert client.get(f"/{link['code']}", follow_redirects=False).status_code == 410


def test_redis_outage_falls_back_to_postgres(client, make_link, monkeypatch):
    link = make_link("https://example.com/still-works")

    def boom(*a, **k):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(get_redis(), "get", boom)
    monkeypatch.setattr(get_redis(), "set", boom)
    r = client.get(f"/{link['code']}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/still-works"
