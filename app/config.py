from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://linkpulse:linkpulse@localhost:5432/linkpulse"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    base_url: str = "http://localhost:8000"

    # Redirect cache
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600
    cache_negative_ttl_seconds: int = 60

    # Token bucket: capacity = burst size, refill = tokens per second
    rate_limit_enabled: bool = True
    user_bucket_capacity: int = 60
    user_bucket_refill_per_sec: float = 1.0
    ip_bucket_capacity: int = 120
    ip_bucket_refill_per_sec: float = 2.0
    # Redirects get their own, much higher per-IP limit
    redirect_bucket_capacity: int = 600
    redirect_bucket_refill_per_sec: float = 100.0

    # Set true only when running behind a trusted proxy (Cloud Run does)
    trust_proxy_headers: bool = False
    # How many trusted proxies sit in front of the app. Cloud Run directly = 1;
    # Cloud Run behind a Google external load balancer = 2.
    trusted_proxy_hops: int = 1


@lru_cache
def get_settings() -> Settings:
    return Settings()
