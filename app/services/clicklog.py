"""Asynchronous click logging.

The redirect handler must never wait on a database write. We hand the click to
FastAPI's BackgroundTasks, which runs *after* the 302 has been sent, using its own
short-lived DB session (the request session is already closed by then).

Trade-off (documented in the README): if the process dies between sending the
redirect and running the task, that click is lost. For analytics that is acceptable;
at much higher scale you would push to a queue/stream (Redis Streams, Pub/Sub) and
batch-insert from a worker.
"""

import logging
from datetime import UTC, datetime

from app.db import SessionLocal
from app.models import Click

log = logging.getLogger("linkpulse.clicks")


def record_click(link_id: int, referrer: str | None, user_agent: str | None) -> None:
    try:
        with SessionLocal() as db:
            db.add(
                Click(
                    link_id=link_id,
                    clicked_at=datetime.now(UTC),
                    referrer=(referrer or None) and referrer[:2048],
                    user_agent=(user_agent or None) and user_agent[:512],
                )
            )
            db.commit()
    except Exception:
        # Logging must never take down or slow the redirect path.
        log.exception("failed to record click for link %s", link_id)
