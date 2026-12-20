import time
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.db import SessionLocal
from app.errors import ErrorResponse, Gone, NotFound
from app.models import Link
from app.services import cache
from app.services.clicklog import record_click
from app.services.ratelimit import limit_redirect_ip

router = APIRouter(tags=["redirect"], dependencies=[Depends(limit_redirect_ip)])


@router.get(
    "/{code}",
    status_code=302,
    response_class=RedirectResponse,
    responses={404: {"model": ErrorResponse}, 410: {"model": ErrorResponse}},
)
def follow(code: str, request: Request, background: BackgroundTasks):
    """Redirect to the target URL. Redis first, Postgres on a miss.

    The click is logged in a background task, after the response is sent.
    """
    cached = cache.get(code)
    if cached == cache.NOT_FOUND:
        raise NotFound("Short link not found")

    if cached is not None:
        link_id, url, exp = cached["id"], cached["url"], cached["exp"]
        if exp is not None and exp <= time.time():
            raise Gone("This link has expired")
    else:
        # Short-lived session: the connection returns to the pool right here, before the
        # response and its background click-logging task run. Holding it longer lets
        # in-flight requests starve the click writes of connections and stall the server.
        with SessionLocal() as db:
            link = db.scalar(select(Link).where(Link.code == code))
        if link is None:
            cache.put_missing(code)
            raise NotFound("Short link not found")
        exp = link.expires_at.timestamp() if link.expires_at else None
        if exp is not None and link.expires_at <= datetime.now(UTC):
            raise Gone("This link has expired")
        link_id, url = link.id, link.target_url
        cache.put(code, link_id, url, exp)

    background.add_task(
        record_click,
        link_id,
        request.headers.get("referer"),
        request.headers.get("user-agent"),
    )
    return RedirectResponse(url, status_code=302)
