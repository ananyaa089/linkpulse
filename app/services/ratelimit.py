"""Token bucket in Redis, implemented as one atomic Lua script.

State per key is a hash {tokens, ts}. On each call we refill based on elapsed time,
then try to take one token. Because the whole thing runs inside Redis in a single
script, concurrent requests across many app instances can't race each other.

Fails open: if Redis is down we allow the request rather than take the API down with it.
"""

import logging
import math

from fastapi import Request

from app.config import get_settings
from app.errors import RateLimited
from app.redis_client import get_redis

log = logging.getLogger("linkpulse.ratelimit")

TOKEN_BUCKET_LUA = """
local key      = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill   = tonumber(ARGV[2])
local cost     = tonumber(ARGV[3])

local t   = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

local data   = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts     = tonumber(data[2])
if tokens == nil then
  tokens = capacity
  ts = now
end

tokens = math.min(capacity, tokens + (now - ts) * refill)

local allowed = 0
local retry_after = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry_after = (cost - tokens) / refill
end

redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(capacity / refill) + 1)
return {allowed, tostring(retry_after)}
"""


def take(key: str, capacity: int, refill_per_sec: float, cost: int = 1) -> tuple[bool, float]:
    """Try to take `cost` tokens. Returns (allowed, retry_after_seconds)."""
    try:
        allowed, retry = get_redis().eval(TOKEN_BUCKET_LUA, 1, key, capacity, refill_per_sec, cost)
    except Exception:
        log.warning("rate limiter unavailable, failing open", exc_info=True)
        return True, 0.0
    return bool(allowed), float(retry)


def client_ip(request: Request) -> str:
    s = get_settings()
    if s.trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            # Proxies APPEND the address they saw to the right, while anything a client
            # sent itself stays on the left and can be forged. So we count from the
            # right by the number of trusted proxy hops (Cloud Run alone = 1), never
            # from the left.
            parts = [p.strip() for p in fwd.split(",") if p.strip()]
            if parts:
                return parts[max(0, len(parts) - s.trusted_proxy_hops)]
    return request.client.host if request.client else "unknown"


def _enforce(key: str, capacity: int, refill: float) -> None:
    allowed, retry = take(key, capacity, refill)
    if not allowed:
        raise RateLimited(
            "Too many requests",
            {"retry_after_seconds": max(1, math.ceil(retry))},
        )


def limit_ip(request: Request) -> None:
    """Per-IP limit for the general API."""
    s = get_settings()
    if not s.rate_limit_enabled:
        return
    _enforce(f"rl:ip:{client_ip(request)}", s.ip_bucket_capacity, s.ip_bucket_refill_per_sec)


def limit_redirect_ip(request: Request) -> None:
    """Separate, much higher per-IP limit for the hot redirect path."""
    s = get_settings()
    if not s.rate_limit_enabled:
        return
    _enforce(
        f"rl:redir:{client_ip(request)}",
        s.redirect_bucket_capacity,
        s.redirect_bucket_refill_per_sec,
    )


def limit_user(user_id: int) -> None:
    s = get_settings()
    if not s.rate_limit_enabled:
        return
    _enforce(f"rl:user:{user_id}", s.user_bucket_capacity, s.user_bucket_refill_per_sec)
