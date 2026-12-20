def test_signup_login_and_access(client):
    r = client.post("/auth/signup", json={"email": "A@Example.com", "password": "password123"})
    assert r.status_code == 201
    assert r.json()["email"] == "a@example.com"  # normalised
    assert "password" not in r.text

    r = client.post("/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert r.status_code == 200
    token = r.json()["access_token"]

    r = client.get("/links", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_duplicate_signup_conflicts(client):
    body = {"email": "a@example.com", "password": "password123"}
    assert client.post("/auth/signup", json=body).status_code == 201
    r = client.post("/auth/signup", json=body)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_wrong_password_is_401(client):
    client.post("/auth/signup", json={"email": "a@example.com", "password": "password123"})
    r = client.post("/auth/login", json={"email": "a@example.com", "password": "nope-nope-nope"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_unknown_user_is_same_401(client):
    r = client.post("/auth/login", json={"email": "ghost@example.com", "password": "password123"})
    assert r.status_code == 401
    assert r.json()["error"]["message"] == "Incorrect email or password"


def test_short_password_rejected(client):
    r = client.post("/auth/signup", json={"email": "a@example.com", "password": "short"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_links_require_token(client):
    r = client.get("/links")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_garbage_token_rejected(client):
    r = client.get("/links", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
