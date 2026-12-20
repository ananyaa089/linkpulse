# Load test: redirect with and without the Redis cache

Run each configuration against the same machine, same data, same Locust settings,
and record the numbers in the main README's results table.

```bash
docker compose up -d db redis
pip install -r requirements-dev.txt
alembic upgrade head
mkdir -p loadtest/results

# Run A: cache ON
RATE_LIMIT_ENABLED=false CACHE_ENABLED=true \
  uvicorn app.main:app --workers 2 --port 8000 &
locust -f loadtest/locustfile.py --headless -u 100 -r 20 -t 60s \
  --host http://localhost:8000 --csv loadtest/results/cache_on
kill %1

# Run B: cache OFF (every redirect hits Postgres)
RATE_LIMIT_ENABLED=false CACHE_ENABLED=false \
  uvicorn app.main:app --workers 2 --port 8000 &
locust -f loadtest/locustfile.py --headless -u 100 -r 20 -t 60s \
  --host http://localhost:8000 --csv loadtest/results/cache_off
kill %1
```

From `loadtest/results/*_stats.csv`, copy the `GET /{code}` row: requests/s,
median, p95, p99, and failure count.

Notes for honest numbers:
- Rate limiting must be off, or you're measuring the limiter.
- Run the load generator on a different machine than the server if you can; otherwise
  they compete for CPU and both runs are pessimistic (but still comparable).
- Cache ON should also be run against a deployed instance (Cloud Run + Neon + Upstash),
  where the network round-trip to Postgres is much larger than on localhost. The gap
  is usually far bigger there than on your laptop, so report which environment each number is from.
