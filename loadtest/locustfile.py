"""Load test for the redirect endpoint.

The point is to compare redirect latency/throughput with the Redis cache ON vs OFF
(set CACHE_ENABLED=false on the server for the "off" run). See loadtest/README.md.

Setup (one user + N links) runs ONCE in a test_start hook, before any simulated user
starts, so the measured window contains only redirects.

Usage (server must have rate limiting disabled, otherwise you measure the limiter):
    RATE_LIMIT_ENABLED=false CACHE_ENABLED=true  uvicorn app.main:app --workers 2
    locust -f loadtest/locustfile.py --headless -u 100 -r 20 -t 60s \
        --host http://localhost:8000 --csv loadtest/results/cache_on
"""

import os
import random
import uuid

import requests
from locust import HttpUser, constant, events, task

N_LINKS = int(os.environ.get("N_LINKS", "500"))
REFERRERS = ["https://t.co", "https://news.ycombinator.com", ""]

CODES: list[str] = []


@events.test_start.add_listener
def create_links(environment, **_):
    CODES.clear()
    host = environment.host.rstrip("/")
    email = f"load-{uuid.uuid4().hex[:8]}@example.com"
    password = "load-test-password"
    with requests.Session() as s:
        creds = {"email": email, "password": password}
        s.post(f"{host}/auth/signup", json=creds).raise_for_status()
        r = s.post(f"{host}/auth/login", json=creds)
        r.raise_for_status()
        s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        for i in range(N_LINKS):
            r = s.post(f"{host}/links", json={"target_url": f"https://example.com/page/{i}"})
            r.raise_for_status()
            CODES.append(r.json()["code"])
    print(f"setup: created {len(CODES)} links")


class RedirectUser(HttpUser):
    wait_time = constant(0)

    @task
    def follow_link(self):
        # Skewed access: a few hot links get most of the traffic, like real short links.
        code = CODES[int(random.paretovariate(1.2)) % len(CODES)]
        with self.client.get(
            f"/{code}",
            allow_redirects=False,
            headers={"Referer": random.choice(REFERRERS)},
            name="GET /{code}",
            catch_response=True,
        ) as resp:
            if resp.status_code == 302:
                resp.success()
            else:
                resp.failure(f"unexpected status {resp.status_code}")
