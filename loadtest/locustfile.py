"""Load test for the redirect endpoint.

Run `python loadtest/seed.py` once first; it creates the links and saves their codes.
Then the measured window below contains only redirects.
See loadtest/README.md for the full procedure.
"""

import json
import random
from pathlib import Path

from locust import HttpUser, constant, task

CODES = json.loads((Path(__file__).parent / "codes.json").read_text())
REFERRERS = ["https://t.co", "https://news.ycombinator.com", ""]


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
