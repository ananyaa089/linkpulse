from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ErrorResponse
from app.models import Click, User
from app.routers.links import get_owned_link
from app.schemas import ClicksPerDay, DayCount, ReferrerCount, TopReferrers
from app.security import rate_limited_user
from app.services.ratelimit import limit_ip

router = APIRouter(
    prefix="/links/{link_id}/analytics",
    tags=["analytics"],
    dependencies=[Depends(limit_ip)],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)


@router.get("/clicks-per-day", response_model=ClicksPerDay)
def clicks_per_day(
    link_id: int,
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    """Clicks grouped by UTC day over the last `days` days (days with no clicks are omitted)."""
    get_owned_link(db, link_id, user)
    since = datetime.now(UTC) - timedelta(days=days)
    day = func.date_trunc("day", func.timezone("UTC", Click.clicked_at)).label("day")
    rows = db.execute(
        select(day, func.count().label("clicks"))
        .where(Click.link_id == link_id, Click.clicked_at >= since)
        .group_by(day)
        .order_by(day)
    ).all()
    result = [DayCount(day=r.day.date(), clicks=r.clicks) for r in rows]
    return ClicksPerDay(link_id=link_id, total_clicks=sum(d.clicks for d in result), days=result)


@router.get("/top-referrers", response_model=TopReferrers)
def top_referrers(
    link_id: int,
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    """Most common referrers; clicks with no referrer are grouped as 'direct'."""
    get_owned_link(db, link_id, user)
    ref = func.coalesce(Click.referrer, "direct").label("referrer")
    count = func.count().label("clicks")
    rows = db.execute(
        select(ref, count)
        .where(Click.link_id == link_id)
        .group_by(ref)
        .order_by(count.desc(), ref)
        .limit(limit)
    ).all()
    return TopReferrers(
        link_id=link_id,
        referrers=[ReferrerCount(referrer=r.referrer, clicks=r.clicks) for r in rows],
    )
