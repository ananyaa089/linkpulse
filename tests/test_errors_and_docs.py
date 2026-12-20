def test_openapi_docs_are_served(client):
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "LinkPulse"
    assert "/links" in spec["paths"]
    assert "/{code}" in spec["paths"]


def test_validation_error_shape(client):
    r = client.post("/auth/signup", json={"email": "nope", "password": "x"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert {d["field"] for d in err["details"]} >= {"body.email", "body.password"}


def test_unknown_route_uses_error_envelope(client):
    r = client.delete("/nope/nope/nope")
    assert r.status_code in (404, 405)
    assert set(r.json()) == {"error"}
    assert {"code", "message"} <= set(r.json()["error"])


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["checks"] == {"postgres": "ok", "redis": "ok"}
