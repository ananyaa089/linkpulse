"""Create one user and N links, and save their codes for locustfile.py."""

import json
import os
import uuid

import requests

HOST = os.environ.get("HOST", "http://localhost:8000").rstrip("/")
N = int(os.environ.get("N_LINKS", "500"))
creds = {"email": f"load-{uuid.uuid4().hex[:8]}@example.com", "password": "load-test-password"}

with requests.Session() as s:
    s.post(f"{HOST}/auth/signup", json=creds).raise_for_status()
    r = s.post(f"{HOST}/auth/login", json=creds)
    r.raise_for_status()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    codes = []
    for i in range(N):
        r = s.post(f"{HOST}/links", json={"target_url": f"https://example.com/page/{i}"})
        r.raise_for_status()
        codes.append(r.json()["code"])

with open("loadtest/codes.json", "w") as f:
    json.dump(codes, f)
print(f"saved {len(codes)} codes")
