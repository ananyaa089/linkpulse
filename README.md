# LinkPulse

A URL shortener with an analytics API. Users sign up, create short links (generated base62 codes or custom aliases, optional expiry), and see how those links get used. Plain backend engineering: no ML, but real decisions about caching, async work, rate limiting and testing.

**Stack:** FastAPI · PostgreSQL (SQLAlchemy 2 + Alembic) · Redis · Docker Compose · pytest · GitHub Actions · Cloud Run

## Architecture

```mermaid
flowchart LR
    C[Client] -->|GET /code| API[FastAPI on Cloud Run]
    C -->|JWT: /links, /analytics| API

    API -->|1. token bucket Lua| R[(Redis)]
    API -->|2. cache lookup| R
    API -->|3. on miss| P[(PostgreSQL)]
    API -.->|4. after 302 is sent: background task| P

    subgraph Redis
      R
    end
```

**Redirect path (`GET /{code}`)**

1. Per-IP token bucket (own, higher limit than the API).
2. `GET link:{code}` in Redis. Hit returns the target with no database call.
3. On a miss, query Postgres, then populate Redis (TTL is capped at the link's expiry). Unknown codes are negatively cached for 60s.
4. Reply `302`. The click (time, referrer, user agent) is written **after** the response is sent, by a background task with its own DB session.

Everything else (`/auth`, `/links`, analytics) is authenticated with a JWT, rate limited per IP and per user, and scoped so a user can only touch their own links.

## Quickstart

```bash
docker compose up --build        # api on :8000, db, redis
open http://localhost:8000/docs  # OpenAPI docs

curl -s localhost:8000/auth/signup -H 'content-type: application/json' \
  -d '{"email":"me@example.com","password":"correct-horse-battery"}'
TOKEN=$(curl -s localhost:8000/auth/login -H 'content-type: application/json' \
  -d '{"email":"me@example.com","password":"correct-horse-battery"}' | jq -r .access_token)

curl -s localhost:8000/links -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"target_url":"https://example.com/a-very-long-url","custom_alias":"demo"}'
curl -i localhost:8000/demo
curl -s localhost:8000/links/1/analytics/clicks-per-day -H "authorization: Bearer $TOKEN"
```

## API

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/signup`, `/auth/login` | – | login returns a bearer token |
| POST | `/links` | JWT | optional `custom_alias`, `expires_at` |
| GET | `/links` | JWT | `limit` / `offset`, own links only |
| GET / PATCH / DELETE | `/links/{id}` | JWT | someone else's link is a 404 |
| GET | `/links/{id}/analytics/clicks-per-day` | JWT | `days` (1-365), SQL `GROUP BY` day |
| GET | `/links/{id}/analytics/top-referrers` | JWT | `limit`, missing referrer = `direct` |
| GET | `/{code}` | – | the redirect: 302, 404 unknown, 410 expired |
| GET | `/health` | – | checks Postgres and Redis |

All errors share one envelope: `{"error": {"code": "...", "message": "...", "details": ...}}`. Rate-limited responses are `429` with a `Retry-After` header.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
docker compose up -d test-db redis     # test DB on :5433, Redis on :6379

ruff check . && ruff format --check .
pytest                                 # real Postgres + real Redis, schema built by running the Alembic migrations
```

Tests use no mocks for the stores. The suite runs the actual migrations, then exercises auth, ownership isolation, cache hits (it deletes the row behind Redis's back to prove the second redirect came from cache), invalidation on update/delete, expiry, click logging, analytics SQL, token-bucket behaviour (burst, refill, per-user isolation, fail-open when Redis is down), and a forged `X-Forwarded-For` test.

CI (`.github/workflows/ci.yml`) runs lint, tests against Postgres and Redis service containers, and a Docker build on every push and PR. To block broken merges, enable branch protection on `main` and require the **CI / lint-and-test** check.

## Load test results

`loadtest/locustfile.py` hammers the redirect endpoint with skewed (Pareto) access, see [`loadtest/README.md`](loadtest/README.md) for exact commands. Fill in your own numbers here:

| Environment | Cache | Requests/s | Median | p95 | p99 |
|---|---|---|---|---|---|
| _local / Cloud Run + Neon + Upstash_ | on | | | | |
| _same_ | off | | | | |

Report the environment each number came from; the cache gap is much larger when Postgres is a network hop away (Neon) than on localhost.

## Design decisions

**Why Redis for redirects.** The redirect is the hot path and is almost entirely reads of a tiny, rarely-changing value. A cache hit costs one in-memory lookup instead of a Postgres round trip, which also keeps connection-pool pressure off the database. Writes (update/delete) explicitly invalidate the key, and TTLs are capped at the link's expiry so an expired link is never served. Redis is an optimisation, not a dependency: every cache call is wrapped so an outage falls through to Postgres, and `/health` stays `ok` as long as Postgres is up (there's a test that kills Redis mid-request).

**Why async click logging.** The user waiting on a redirect doesn't care whether the click row is written yet, so the write happens in a FastAPI background task after the `302` is sent, with its own short-lived session. The trade-off is durability: if the process dies between sending the redirect and running the task, that click is lost. Fine for analytics; not fine for billing.

**Why a token bucket, in a Lua script.** A token bucket allows short bursts while enforcing an average rate, which matches how real clients behave. Doing refill + take inside one Lua script makes it atomic, so many app instances sharing one Redis can't race each other. It fails open if Redis is unreachable. Redirects get their own much higher per-IP limit so a busy page embedding many links doesn't starve the API limit. Client IP behind a proxy is read from the *right* side of `X-Forwarded-For` (client-supplied entries sit on the left and can be forged); it is opt-in via `TRUST_PROXY_HEADERS` and `TRUSTED_PROXY_HOPS`.

**Short codes.** Generated codes are `base62(row_id + 10_000_000)`: unique by construction (no retry loop on collision), short, and URL-safe. Aliases live in the same unique column, so the code lookup is one indexed query. Reserved words can't be used as aliases. The catch: sequential ids make codes enumerable. If link privacy matters, switch to random codes or a keyed permutation of the id.

**Ownership returns 404, not 403.** Asking for someone else's link looks identical to asking for one that doesn't exist, so ids can't be probed.

**Analytics in SQL.** `GROUP BY date_trunc('day', ...)` over a composite index on `(link_id, clicked_at)`. Days are UTC. Days with no clicks are omitted (the client can zero-fill).

## What I'd change at 100x traffic

- **Click ingestion:** replace in-process background tasks with a durable queue/stream (Redis Streams or Pub/Sub) and a worker that batch-inserts. This removes lost clicks on crash and turns thousands of single-row inserts into a few bulk writes.
- **Clicks table:** partition by time (and eventually pre-aggregate into daily rollup tables), since raw-row `GROUP BY` stops scaling. Drop or archive old partitions.
- **Reads:** add read replicas for analytics; keep the redirect path off Postgres almost entirely with a larger Redis (or an in-process LRU in front of it) and `Cache-Control` on 301/302 where semantics allow.
- **Hot keys:** a single viral link hammers one Redis key; add a short-TTL in-process cache per instance.
- **Code generation:** move off the shared sequence (a write hotspot) to pre-allocated id ranges per instance or random codes with a collision check.
- **DB access:** the handlers use synchronous SQLAlchemy in FastAPI's threadpool, which is fine at this scale; at much higher concurrency move to async drivers and size pools against Postgres' connection limit (use PgBouncer).
- **Migrations:** the container runs `alembic upgrade head` on start. That's fine for one instance; with many, run it as a separate deploy step to avoid concurrent migrators.
- **Abuse:** URL safety scanning (blocklists), per-domain limits, and CAPTCHA on signup.

## Deploying to Cloud Run with Neon and Upstash

1. **Neon:** create a project, copy the connection string, and convert it to `postgresql+psycopg://USER:PASS@HOST/DB?sslmode=require`.
2. **Upstash:** create a Redis database and use its TLS URL (`rediss://default:PASSWORD@HOST:PORT`). The rate limiter uses a Lua `EVAL`; confirm it works on your Upstash plan with `redis-cli --tls ... EVAL "return 1" 0`.
3. **GCP:** create an Artifact Registry repo, store three Secret Manager secrets (`linkpulse-database-url`, `linkpulse-redis-url`, `linkpulse-jwt-secret`, the last at least 32 random bytes), and set up Workload Identity Federation for GitHub Actions.
4. **GitHub:** add repository variables `GCP_PROJECT_ID`, `GCP_ARTIFACT_REPO` and secrets `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT`.
5. Pushing to `main` runs CI; `deploy.yml` builds, pushes and deploys only if CI succeeded. Set `BASE_URL` to the service URL.

Cloud Run scales to zero, so the first request after idle pays a cold start; set `--min-instances 1` if that matters for the demo.

## Known limitations

- Click logging can lose events on a crash (see above).
- Sequential codes are guessable.
- No email verification, password reset, or token refresh.
- The Docker image and the Cloud Run deploy workflow haven't been run end to end yet. Build the image once locally and do a first deploy to fix any environment-specific details (region, secret names).
