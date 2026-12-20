# LinkPulse

![CI](https://github.com/ananyaa089/linkpulse/actions/workflows/ci.yml/badge.svg)

A URL shortener with an analytics API. Users sign up, create short links (generated base62 codes or custom aliases, optional expiry), and see how those links get used. It is a plain backend system with no ML, built to show real engineering decisions: a cache in front of the hot path, asynchronous work that never blocks a redirect, a Redis-backed rate limiter, integration tests against real databases, CI that gates merges, and load-test numbers.

**Stack:** FastAPI, PostgreSQL (SQLAlchemy 2 + Alembic), Redis, Docker Compose, pytest, GitHub Actions, Google Cloud Run.

## Features

- Create and manage short links: generated base62 codes, custom aliases, optional expiry dates.
- A fast redirect endpoint: checks Redis first, falls back to Postgres, and keeps working if Redis is down.
- JWT authentication; every user sees only their own links.
- Click tracking (time, referrer, user agent), written **after** the redirect is sent so redirects never wait on logging.
- Analytics endpoints computed with SQL aggregates: clicks per day and top referrers.
- Rate limiting: per-user and per-IP token buckets in Redis, with a separate, higher limit for redirects.
- OpenAPI docs at `/docs` and one consistent error format across the whole API.

## Architecture

```mermaid
flowchart LR
    Client -->|"GET /{code}"| API[FastAPI app]
    Client -->|"JWT: /auth, /links, analytics"| API
    API -->|"1. rate limit (Lua token bucket)<br/>2. cache lookup"| Redis[(Redis)]
    API -->|"3. on cache miss"| PG[(PostgreSQL)]
    API -.->|"4. click write, after the 302 is sent"| PG
```

**The redirect path (`GET /{code}`)**

1. Per-IP token bucket (its own, higher limit than the rest of the API).
2. Look up `link:{code}` in Redis. A hit returns the target with no database query.
3. On a miss, query Postgres using a short-lived session, then populate Redis (the TTL is capped at the link's expiry). Unknown codes are cached negatively for 60 seconds so a flood of bad codes cannot hammer the database.
4. Reply `302`. The click is written by a background task **after** the response is sent, using its own database session.

Everything else (`/auth`, `/links`, analytics) is rate limited per IP and, once authenticated, per user. Links are always looked up by owner, so a user can never read or change another user's data.

## API

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/signup` | none | email + password (min 8 chars) |
| POST | `/auth/login` | none | returns a bearer token (valid 60 minutes by default) |
| POST | `/links` | JWT | `target_url`, optional `custom_alias`, optional `expires_at` |
| GET | `/links` | JWT | `limit` / `offset` pagination, your links only |
| GET / PATCH / DELETE | `/links/{id}` | JWT | someone else's link is a `404`, not a `403` |
| GET | `/links/{id}/analytics/clicks-per-day` | JWT | `days` (1-365), grouped by UTC day |
| GET | `/links/{id}/analytics/top-referrers` | JWT | `limit`; clicks with no referrer are reported as `direct` |
| GET | `/{code}` | none | `302` redirect; `404` unknown; `410` expired |
| GET | `/health` | none | checks Postgres (required) and Redis (optional) |

Every error uses the same envelope, including validation errors, `401`, `404`, `409` and `429`:

```json
{"error": {"code": "not_found", "message": "Short link not found", "details": null}}
```

Rate-limited responses are `429` with a `Retry-After` header. Interactive docs: `http://localhost:8000/docs`.

## Quickstart

Requires Docker Desktop (or Docker Engine with Compose).

```bash
git clone https://github.com/ananyaa089/linkpulse.git
cd linkpulse
docker compose up --build        # API on :8000, plus Postgres and Redis
```

Open http://localhost:8000/docs and try: sign up, log in, click **Authorize** and paste the token, create a link, then open the short URL in a browser.

Or from a shell (needs `jq`; on Windows PowerShell use the `/docs` page or `curl.exe` instead):

```bash
curl -s localhost:8000/auth/signup -H 'content-type: application/json' \
  -d '{"email":"me@example.com","password":"correct-horse-battery"}'
TOKEN=$(curl -s localhost:8000/auth/login -H 'content-type: application/json' \
  -d '{"email":"me@example.com","password":"correct-horse-battery"}' | jq -r .access_token)

curl -s localhost:8000/links -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"target_url":"https://example.com/a-very-long-url","custom_alias":"demo"}'
curl -i localhost:8000/demo
curl -s localhost:8000/links/1/analytics/clicks-per-day -H "authorization: Bearer $TOKEN"
```

## Configuration

All settings are environment variables (a `.env` file also works; see `.env.example`).

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | local Postgres | SQLAlchemy URL, e.g. `postgresql+psycopg://user:pass@host/db` |
| `REDIS_URL` | `redis://localhost:6379/0` | use `rediss://` for TLS providers |
| `JWT_SECRET` | `change-me-in-production` | **set a random value of at least 32 bytes in production** |
| `JWT_EXPIRE_MINUTES` | `60` | token lifetime |
| `BASE_URL` | `http://localhost:8000` | used to build `short_url` |
| `CACHE_ENABLED` | `true` | turn the redirect cache off (used by the load test) |
| `CACHE_TTL_SECONDS` | `3600` | cache lifetime (capped at the link's expiry) |
| `CACHE_NEGATIVE_TTL_SECONDS` | `60` | how long unknown codes are remembered |
| `RATE_LIMIT_ENABLED` | `true` | turn rate limiting off (used by the load test) |
| `USER_BUCKET_CAPACITY` / `USER_BUCKET_REFILL_PER_SEC` | `60` / `1.0` | per-user bucket |
| `IP_BUCKET_CAPACITY` / `IP_BUCKET_REFILL_PER_SEC` | `120` / `2.0` | per-IP bucket for the API |
| `REDIRECT_BUCKET_CAPACITY` / `REDIRECT_BUCKET_REFILL_PER_SEC` | `600` / `100.0` | per-IP bucket for redirects |
| `TRUST_PROXY_HEADERS` | `false` | read the client IP from `X-Forwarded-For` (enable behind a trusted proxy) |
| `TRUSTED_PROXY_HOPS` | `1` | number of trusted proxies in front of the app |

## Development

Requires Python 3.12+ and Docker.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

docker compose up -d test-db redis # test database on :5433, Redis on :6379
ruff check . && ruff format --check .
pytest
```

Keep the project in a plain folder (for example `C:\dev\linkpulse` on Windows). Folders synced by OneDrive can make Docker builds fail with "invalid file request".

### Tests

There are 57 tests, and they use **real Postgres and real Redis, with no mocks for the stores**. The schema is built by running the actual Alembic migrations, so the migrations are tested too. Coverage includes:

- signup, login, token handling and validation errors;
- link creation, aliases, expiry and pagination;
- **ownership isolation**: one user cannot read, change, delete or see analytics for another user's link;
- the redirect cache: a second request is served from Redis (the test deletes the database row behind Redis's back to prove it), updates and deletes invalidate the cache, negative caching, and expiry is honored even for cached entries;
- redirect behavior when Redis is down (it falls back to Postgres);
- click logging and the analytics SQL;
- the token bucket: burst, refill, per-user isolation, `Retry-After`, failing open when Redis is unavailable, and a forged `X-Forwarded-For` header not bypassing the per-IP limit.

Set `TEST_DATABASE_URL` and `TEST_REDIS_URL` to point the tests at other servers.

### Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request: lint (`ruff check` and `ruff format --check`), the full test suite against Postgres and Redis service containers, and a Docker image build. To block broken merges, enable branch protection on `main` and require the **lint-and-test** check.

## Load test

`loadtest/` contains a Locust test for the redirect endpoint and the exact procedure to reproduce it (see [`loadtest/README.md`](loadtest/README.md)). Results, with the cache on and off, using the same links and settings:

| Environment | Cache | Requests/s | Median | p95 | p99 | Failures |
|---|---|---|---|---|---|---|
| Laptop, Docker Desktop on Windows, 1 uvicorn worker, local Postgres and Redis, 50 users, 60 s | on | 123 | 390 ms | 500 ms | 590 ms | 0 of 7,111 |
| same | off | 83 | 590 ms | 740 ms | 830 ms | 0 of 4,829 |

With the cache, throughput was about 48% higher and median latency about 34% lower. Read these as indicative, not as benchmarks: one run each, and the load generator, Docker, Postgres and Redis all share one machine. The test is a saturation test (50 users with no think time), so the latencies include queueing; an unloaded cached redirect takes about 10 ms (measured with curl). The gap should be larger when Postgres is across a network, as with a hosted database, but that has not been measured here.

### What the load test found

The first cache-off run stalled: the request counter froze, 26 of 161 requests failed with `500` or timeouts, and the slowest took over 31 seconds. The server log showed `QueuePool limit of size 10 overflow 20 reached, connection timed out`. The most likely cause is that the redirect handler's database session stayed checked out while the background click write needed a second connection, so in-flight requests starved each other of connections. This path is also hit in production whenever the cache is cold or Redis is down. The fix was to look the link up in a short-lived session, so the connection returns to the pool before the response and its background task run. After the fix, the same test completed with zero failures.

## Design decisions

**Why Redis for redirects.** The redirect is the hot path and is almost entirely reads of a tiny, rarely changing value. A cache hit costs one in-memory lookup instead of a Postgres round trip, and it keeps connection-pool pressure off the database. Updates and deletes invalidate the key, and TTLs are capped at the link's expiry so an expired link is never served. Redis is an optimization, not a hard dependency: every cache call is wrapped so an outage falls through to Postgres, and `/health` stays `ok` while Postgres is up (there is a test that makes Redis fail mid-request).

**Why asynchronous click logging.** The visitor waiting on a redirect does not care whether the click row is written yet, so the write happens in a background task after the `302` is sent, with its own short-lived session. Two trade-offs. First, durability: if the process dies between sending the redirect and running the task, that click is lost. That is acceptable for analytics and not acceptable for billing. Second, as the load test showed, background work still consumes database connections, so the pool has to be treated as a shared resource and no request may hold a connection while waiting for another.

**Why a token bucket in a Lua script.** A token bucket allows short bursts while enforcing an average rate, which matches how real clients behave. Doing the refill and the take inside one Lua script makes it atomic, so many app instances sharing one Redis cannot race each other. It fails open if Redis is unreachable, because rate limiting should not take the API down. Redirects get their own much higher per-IP limit so a popular page embedding many links does not starve the API limit. Behind a proxy, the client IP is read from the right side of `X-Forwarded-For` (client-supplied entries sit on the left and can be forged), counted by the number of trusted proxy hops; this is opt-in through `TRUST_PROXY_HEADERS` and `TRUSTED_PROXY_HOPS`.

**Short codes.** Generated codes are `base62(row_id + 10_000_000)`: unique by construction (no collision-retry loop), short (four characters to start), and URL-safe. Custom aliases live in the same unique column, so a redirect is one indexed lookup. Reserved words (`auth`, `links`, `docs`, `health`, and so on) cannot be used as aliases. The catch: sequential ids make codes enumerable, so if link privacy matters, switch to random codes or a keyed permutation of the id.

**Ownership returns 404, not 403.** Asking for someone else's link looks identical to asking for one that does not exist, so ids cannot be probed.

**Analytics in SQL.** `GROUP BY date_trunc('day', ...)` over a composite index on `(link_id, clicked_at)`. Days are UTC, and days with no clicks are omitted (the client can zero-fill).

**One error format.** Domain errors, validation errors, framework errors and rate limits all return the same `{"error": {code, message, details}}` envelope, and the OpenAPI schema documents it, so clients need only one error parser.

## What I would change at 100x traffic

- **Click ingestion:** replace in-process background tasks with a durable queue or stream (Redis Streams or Pub/Sub) and a worker that batch-inserts. That removes click loss on a crash, takes the writes off the web tier's connection pool, and turns thousands of single-row inserts into a few bulk writes.
- **Clicks table:** partition by time and eventually pre-aggregate into daily rollup tables, since a raw-row `GROUP BY` stops scaling. Drop or archive old partitions.
- **Reads:** add read replicas for analytics. Keep the redirect path off Postgres almost entirely with a larger Redis and a small in-process LRU in front of it.
- **Hot keys:** one viral link hammers a single Redis key; a short-TTL per-instance cache absorbs that.
- **Connections:** run multiple workers and size each pool against Postgres's connection limit, with PgBouncer in front. The pool stall found by the load test is exactly what gets worse at scale.
- **Code generation:** move off the single shared sequence (a write hotspot) to pre-allocated id ranges per instance, or random codes with a collision check.
- **Async I/O:** the handlers use synchronous SQLAlchemy in FastAPI's thread pool, which is fine at this scale. At much higher concurrency, move to async drivers.
- **Migrations:** the container runs `alembic upgrade head` on start, which is fine for one instance. With many, run it as a separate deploy step to avoid concurrent migrators.
- **Abuse:** URL safety scanning (blocklists), per-domain limits, and CAPTCHA or email verification on signup.

## Deploying to Cloud Run (Neon + Upstash)

1. **Neon (Postgres):** create a project, copy the connection string, and convert it to `postgresql+psycopg://USER:PASS@HOST/DB?sslmode=require`.
2. **Upstash (Redis):** create a database and use its TLS URL (`rediss://default:PASSWORD@HOST:PORT`). The rate limiter uses a Lua `EVAL`, so confirm that works on your plan before relying on it.
3. **Google Cloud:** create an Artifact Registry repository and three Secret Manager secrets (`linkpulse-database-url`, `linkpulse-redis-url`, `linkpulse-jwt-secret`, the last at least 32 random bytes). Set up Workload Identity Federation for GitHub Actions so no long-lived keys are needed.
4. **GitHub:** add repository variables `GCP_PROJECT_ID` and `GCP_ARTIFACT_REPO`, and secrets `GCP_WORKLOAD_IDENTITY_PROVIDER` and `GCP_SERVICE_ACCOUNT`. Re-enable the **Deploy to Cloud Run** workflow if you disabled it.
5. Push to `main`. CI runs first, and `deploy.yml` builds, pushes and deploys only if CI succeeded. Set `BASE_URL` to the service URL.

Cloud Run scales to zero, so the first request after a quiet period pays a cold start. Set `--min-instances 1` if that matters for a demo.

## Project layout

```
app/
  main.py            app setup, /health, router wiring
  config.py          settings (environment variables)
  db.py, models.py   SQLAlchemy engine/session and tables
  schemas.py         request/response models and validation
  security.py        password hashing, JWT, auth dependencies
  errors.py          the single error envelope and handlers
  routers/           auth, links, analytics, redirect
  services/          base62, redirect cache, rate limiter, click logging
alembic/             migrations
tests/               integration tests (real Postgres + Redis)
loadtest/            Locust test, seeding script, procedure
.github/workflows/   ci.yml, deploy.yml
```

## Known limitations

- Click logging can lose events if the process crashes at the wrong moment.
- Sequential codes are guessable.
- No email verification, password reset, token refresh, or token revocation.
- The container runs one uvicorn worker.
- Clicks are not deduplicated or bot-filtered.
- The Cloud Run deploy workflow has not been run end to end yet.
- Load-test numbers come from a single laptop and are indicative only.