from fastapi import FastAPI
from sqlalchemy import text

from app.db import engine
from app.errors import ErrorResponse, install_error_handlers
from app.redis_client import get_redis
from app.routers import analytics, auth, links, redirect

DESCRIPTION = """
LinkPulse is a URL shortener with an analytics API.

* Sign up, log in, and use the returned bearer token on `/links` endpoints.
* `GET /{code}` is the public redirect endpoint (no auth).
* Every error uses the same envelope: `{"error": {"code", "message", "details"}}`.
"""

app = FastAPI(
    title="LinkPulse",
    version="1.0.0",
    description=DESCRIPTION,
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)
install_error_handlers(app)


@app.get("/health", tags=["meta"])
def health():
    """Liveness plus dependency check (used by Cloud Run and docker compose)."""
    checks = {}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "down"
    try:
        get_redis().ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "down"
    ok = checks["postgres"] == "ok"  # redis is an optimisation, not a hard dependency
    return {"status": "ok" if ok else "degraded", "checks": checks}


app.include_router(auth.router)
app.include_router(links.router)
app.include_router(analytics.router)
# The redirect catch-all must be registered last so it never shadows real routes.
app.include_router(redirect.router)
