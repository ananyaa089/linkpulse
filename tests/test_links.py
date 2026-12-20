from datetime import UTC, datetime, timedelta


def test_create_link_generates_base62_code(make_link):
    link = make_link("https://example.com/a")
    assert link["code"].isalnum()
    assert link["short_url"] == f"http://testserver/{link['code']}"
    assert link["target_url"] == "https://example.com/a"


def test_generated_codes_are_distinct(make_link):
    codes = {make_link(f"https://example.com/{i}")["code"] for i in range(10)}
    assert len(codes) == 10


def test_custom_alias(make_link):
    link = make_link(custom_alias="my-link_1")
    assert link["code"] == "my-link_1"


def test_duplicate_alias_conflicts(client, auth, other_auth, make_link):
    make_link(custom_alias="taken")
    r = client.post(
        "/links",
        json={"target_url": "https://example.com", "custom_alias": "taken"},
        headers=other_auth,
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_invalid_and_reserved_aliases(client, auth):
    for alias in ["ab", "has space", "bad/slash", "docs", "AUTH"]:
        r = client.post(
            "/links",
            json={"target_url": "https://example.com", "custom_alias": alias},
            headers=auth,
        )
        assert r.status_code == 422, alias


def test_invalid_url_rejected(client, auth):
    r = client.post("/links", json={"target_url": "not a url"}, headers=auth)
    assert r.status_code == 422


def test_expiry_must_be_future(client, auth):
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    r = client.post(
        "/links", json={"target_url": "https://example.com", "expires_at": past}, headers=auth
    )
    assert r.status_code == 409


def test_users_only_see_their_own_links(client, auth, other_auth, make_link):
    mine = make_link()
    assert client.get(f"/links/{mine['id']}", headers=auth).status_code == 200

    # Another user gets 404 (not 403), so ids can't be probed.
    assert client.get(f"/links/{mine['id']}", headers=other_auth).status_code == 404
    assert (
        client.patch(
            f"/links/{mine['id']}", json={"target_url": "https://evil.example"}, headers=other_auth
        ).status_code
        == 404
    )
    assert client.delete(f"/links/{mine['id']}", headers=other_auth).status_code == 404

    assert client.get("/links", headers=other_auth).json()["total"] == 0
    assert client.get("/links", headers=auth).json()["total"] == 1


def test_list_pagination(client, auth, make_link):
    for i in range(5):
        make_link(f"https://example.com/{i}")
    page = client.get("/links?limit=2&offset=0", headers=auth).json()
    assert page["total"] == 5
    assert len(page["items"]) == 2
    page2 = client.get("/links?limit=2&offset=4", headers=auth).json()
    assert len(page2["items"]) == 1
    assert client.get("/links?limit=0", headers=auth).status_code == 422


def test_update_target(client, auth, make_link):
    link = make_link("https://example.com/old")
    r = client.patch(
        f"/links/{link['id']}", json={"target_url": "https://example.com/new"}, headers=auth
    )
    assert r.status_code == 200
    assert r.json()["target_url"] == "https://example.com/new"


def test_delete_link(client, auth, make_link):
    link = make_link()
    assert client.delete(f"/links/{link['id']}", headers=auth).status_code == 204
    assert client.get(f"/links/{link['id']}", headers=auth).status_code == 404
