from datetime import UTC, datetime, timedelta

from app.models import Click


def add_click(db, link_id, when, referrer=None):
    db.add(Click(link_id=link_id, clicked_at=when, referrer=referrer, user_agent="t"))


def test_clicks_per_day(client, auth, db, make_link):
    link = make_link()
    today = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    for _ in range(3):
        add_click(db, link["id"], today)
    for _ in range(2):
        add_click(db, link["id"], today - timedelta(days=2))
    add_click(db, link["id"], today - timedelta(days=60))  # outside the 30-day window
    db.commit()

    r = client.get(f"/links/{link['id']}/analytics/clicks-per-day", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["total_clicks"] == 5
    assert [d["clicks"] for d in body["days"]] == [2, 3]  # ascending by day
    assert body["days"][-1]["day"] == today.date().isoformat()

    wide = client.get(f"/links/{link['id']}/analytics/clicks-per-day?days=90", headers=auth).json()
    assert wide["total_clicks"] == 6


def test_top_referrers(client, auth, db, make_link):
    link = make_link()
    now = datetime.now(UTC)
    for _ in range(3):
        add_click(db, link["id"], now, "https://a.example")
    for _ in range(2):
        add_click(db, link["id"], now, "https://b.example")
    add_click(db, link["id"], now, None)
    db.commit()

    body = client.get(f"/links/{link['id']}/analytics/top-referrers", headers=auth).json()
    assert body["referrers"] == [
        {"referrer": "https://a.example", "clicks": 3},
        {"referrer": "https://b.example", "clicks": 2},
        {"referrer": "direct", "clicks": 1},
    ]

    limited = client.get(
        f"/links/{link['id']}/analytics/top-referrers?limit=1", headers=auth
    ).json()
    assert len(limited["referrers"]) == 1


def test_analytics_end_to_end_through_redirect(client, auth, make_link):
    link = make_link()
    for _ in range(4):
        client.get(
            f"/{link['code']}", follow_redirects=False, headers={"Referer": "https://x.example"}
        )
    body = client.get(f"/links/{link['id']}/analytics/clicks-per-day", headers=auth).json()
    assert body["total_clicks"] == 4
    refs = client.get(f"/links/{link['id']}/analytics/top-referrers", headers=auth).json()
    assert refs["referrers"][0] == {"referrer": "https://x.example", "clicks": 4}


def test_cannot_read_someone_elses_analytics(client, other_auth, make_link):
    link = make_link()
    for path in ("clicks-per-day", "top-referrers"):
        r = client.get(f"/links/{link['id']}/analytics/{path}", headers=other_auth)
        assert r.status_code == 404


def test_analytics_requires_auth(client, make_link):
    link = make_link()
    r = client.get(f"/links/{link['id']}/analytics/clicks-per-day")
    assert r.status_code == 401
