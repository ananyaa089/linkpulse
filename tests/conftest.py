"""Integration-test fixtures: a REAL Postgres and a REAL Redis, no mocks.

Locally: `docker compose up -d test-db redis` (test-db is on port 5433).
In CI: GitHub Actions service containers provide both.

The env vars must be set before `app` is imported, because the SQLAlchemy engine is
created at import time.
"""

import os

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://linkpulse:linkpulse@localhost:5433/linkpulse_test",
)
TEST_REDIS = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")

os.environ["DATABASE_URL"] = TEST_DB
os.environ["REDIS_URL"] = TEST_REDIS
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["BASE_URL"] = "http://testserver"
os.environ["CACHE_ENABLED"] = "true"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.redis_client import get_redis  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Build the schema by running the real Alembic migrations (tests them too)."""
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(Config("alembic.ini"), "head")
    yield


@pytest.fixture(autouse=True)
def clean_state():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE clicks, links, users RESTART IDENTITY CASCADE"))
    get_redis().flushdb()
    yield


@pytest.fixture(autouse=True)
def rate_limiting_off_by_default(monkeypatch):
    """Most tests aren't about rate limits; the dedicated tests turn it back on."""
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


def signup_and_login(client: TestClient, email: str, password: str = "password123") -> dict:
    r = client.post("/auth/signup", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client):
    return signup_and_login(client, "alice@example.com")


@pytest.fixture
def other_auth(client):
    return signup_and_login(client, "bob@example.com")


@pytest.fixture
def make_link(client, auth):
    def _make(url="https://example.com/page", headers=None, **extra):
        r = client.post(
            "/links",
            json={"target_url": url, **extra},
            headers=headers or auth,
        )
        assert r.status_code == 201, r.text
        return r.json()

    return _make
