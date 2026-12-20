"""Redirect cache: Redis first, Postgres on a miss.

Cached value is a small JSON blob: {"id": link_id, "url": target, "exp": unix_ts|null}.
Unknown codes are negatively cached briefly so a flood of bad codes can't hammer Postgres.
Cache failures never break a redirect: we log and fall through to the database.
"""

import json
import logging
import time

from app.config import get_settings
from app.redis_client import get_redis

log = logging.getLogger("linkpulse.cache")

NOT_FOUND = "__missing__"


def _key(code: str) -> str:
    return f"link:{code}"


def get(code: str) -> dict | str | None:
    """Return the cached dict, NOT_FOUND for a negative entry, or None on a miss."""
    s = get_settings()
    if not s.cache_enabled:
        return None
    try:
        raw = get_redis().get(_key(code))
    except Exception:
        log.warning("redis get failed", exc_info=True)
        return None
    if raw is None:
        return None
    if raw == NOT_FOUND:
        return NOT_FOUND
    return json.loads(raw)


def put(code: str, link_id: int, url: str, expires_at_ts: float | None) -> None:
    s = get_settings()
    if not s.cache_enabled:
        return
    ttl = s.cache_ttl_seconds
    if expires_at_ts is not None:
        # never cache past the link's expiry
        ttl = min(ttl, max(1, int(expires_at_ts - time.time())))
    try:
        get_redis().set(
            _key(code),
            json.dumps({"id": link_id, "url": url, "exp": expires_at_ts}),
            ex=ttl,
        )
    except Exception:
        log.warning("redis set failed", exc_info=True)


def put_missing(code: str) -> None:
    s = get_settings()
    if not s.cache_enabled:
        return
    try:
        get_redis().set(_key(code), NOT_FOUND, ex=s.cache_negative_ttl_seconds)
    except Exception:
        log.warning("redis set failed", exc_info=True)


def invalidate(code: str) -> None:
    try:
        get_redis().delete(_key(code))
    except Exception:
        log.warning("redis delete failed", exc_info=True)
