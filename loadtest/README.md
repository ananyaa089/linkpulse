# Load test: redirect with and without the Redis cache

This compares the redirect endpoint (`GET /{code}`) with the Redis cache **on** and **off**, using the same seeded links and the same Locust settings for both runs.

## Files

| File | Purpose |
|---|---|
| `seed.py` | Creates one user and N links (default 500) through the API and saves their codes to `codes.json`. |
| `locustfile.py` | Hits random seeded codes (a few "hot" links get most traffic, like real short links). Measures redirects only. |
| `../docker-compose.loadtest.yml` | Override that turns rate limiting off and lets you toggle the cache with `CACHE_ENABLED`. |
| `results/` | Locust CSV output (git-ignored). |

`docker-compose.loadtest.yml`:

```yaml
services:
  api:
    environment:
      RATE_LIMIT_ENABLED: "false"
      CACHE_ENABLED: ${CACHE_ENABLED:-true}
```

Rate limiting must be off, otherwise you are measuring the limiter, not the cache.

## Prerequisites

- Docker Desktop running, and the project in a plain folder (not OneDrive).
- The virtual environment from the main README activated, with `requirements-dev.txt` installed (it includes Locust).
- **Nothing else listening on port 8000.** On Windows, check with `netstat -ano | findstr :8000` (it should print nothing).

## Procedure

Run everything from the repository root. Commands are shown for PowerShell first, then bash.

### 1. Start the stack with the cache on

PowerShell:

```powershell
mkdir loadtest\results
$env:CACHE_ENABLED="true"
docker compose -f docker-compose.yml -f docker-compose.loadtest.yml up -d --build api
```

bash:

```bash
mkdir -p loadtest/results
CACHE_ENABLED=true docker compose -f docker-compose.yml -f docker-compose.loadtest.yml up -d --build api
```

### 2. Verify before measuring

```bash
curl -s localhost:8000/health        # PowerShell: Invoke-RestMethod http://localhost:8000/health
docker compose -f docker-compose.yml -f docker-compose.loadtest.yml exec api printenv CACHE_ENABLED RATE_LIMIT_ENABLED
```

Expect `"status":"ok"` with a `checks` object (postgres and redis both `ok`), then `true` and `false` (cache on, rate limit off). If the health response looks different, something else owns port 8000.

### 3. Seed the links (once)

```bash
python loadtest/seed.py
```

This writes `loadtest/codes.json`. Both runs reuse it. Seed again only if you reset the database (`docker compose down -v`).

### 4. Run A: cache on

```bash
locust -f loadtest/locustfile.py --headless -u 50 -r 50 -t 60s --host http://localhost:8000 --csv loadtest/results/cache_on
```

### 5. Run B: cache off

PowerShell:

```powershell
$env:CACHE_ENABLED="false"
docker compose -f docker-compose.yml -f docker-compose.loadtest.yml up -d api
```

bash:

```bash
CACHE_ENABLED=false docker compose -f docker-compose.yml -f docker-compose.loadtest.yml up -d api
```

Wait about 10 seconds, repeat the checks from step 2 (this time `CACHE_ENABLED` must print `false`), then:

```bash
locust -f loadtest/locustfile.py --headless -u 50 -r 50 -t 60s --host http://localhost:8000 --csv loadtest/results/cache_off
```

### 6. Read the results

The final table Locust prints is the summary. Look at the `GET /{code}` row: requests, failures, median, and requests/s. The CSV files hold the same data. PowerShell:

```powershell
foreach ($m in "cache_on","cache_off") { $m; Import-Csv "loadtest\results\${m}_stats.csv" | Where-Object Name -eq "GET /{code}" | Select-Object "Request Count","Failure Count","Median Response Time","95%","99%","Requests/s" }
```

### 7. Clean up

PowerShell: `Remove-Item Env:CACHE_ENABLED` (otherwise the leftover `false` leaks into your next `pytest` run and some cache tests will fail). Stop everything with `docker compose down`.

## What a good run looks like

- **0 failures**, and the request count climbs steadily for the whole run. A frozen counter followed by `500` errors and a maximum response time near 30 seconds means database connection-pool exhaustion (`QueuePool limit ... reached`). That is a real bug, not a measurement problem. Check `docker compose logs api --tail 80`.
- The cache-on run should be clearly faster than the cache-off run. How much faster depends on how expensive a Postgres lookup is on your setup.

## Reading the numbers honestly

- The test uses 50 users with no wait time, so it is a **saturation test**: throughput is roughly users divided by latency, and the latency includes queueing at a single worker. For single-request latency, measure an idle request (about 10 ms on the reference laptop):
  ```bash
  curl.exe -s -o NUL -w "%{time_total}s\n" http://localhost:8000/demo   # Windows
  curl -s -o /dev/null -w "%{time_total}s\n" http://localhost:8000/demo  # macOS/Linux
  ```
  Run it several times; the first request after a restart is slower.
- The load generator, Docker, Postgres and Redis share one machine here, so every number is pessimistic and noisy. Close other heavy programs and do not use the computer during a run. Run each configuration twice if you want a range.
- Report the environment next to the numbers. A Postgres on localhost makes the cache look less valuable than a Postgres across a network would.
- Click writes happen in both runs, so they are part of the baseline.

## Reference results

Laptop, Docker Desktop on Windows, one uvicorn worker, 50 users, 60 seconds, same 500 links for both runs:

| Cache | Requests | Failures | Requests/s | Median | p95 | p99 |
|---|---|---|---|---|---|---|
| on | 7,111 | 0 | 122.8 | 390 ms | 500 ms | 590 ms |
| off | 4,829 | 0 | 83.2 | 590 ms | 740 ms | 830 ms |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Health response shows fields other than `status` and `checks` | Another program is on port 8000. Find it with `netstat -ano \| findstr :8000`, stop it, restart the stack. |
| `invalid file request Dockerfile` during build | The project is inside a OneDrive-synced folder. Move it, for example to `C:\dev\linkpulse`. |
| `docker-credential-desktop` not found | Docker Desktop rewrote `~/.docker/config.json`. Replace its contents with `{"auths":{}}` (or add Docker's `resources\bin` folder to PATH). |
| `KeyError` or empty results from Locust, or `codes.json` not found | Run `python loadtest/seed.py` first. |
| Cache tests fail in `pytest` after a load test | `CACHE_ENABLED=false` is still set in your shell. Unset it (see step 7). |
| Seeding fails with `connection refused` | The API is not up yet. Wait for `/health` to answer, or check `docker compose logs api`. |