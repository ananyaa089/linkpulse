from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import Conflict, ErrorResponse, NotFound
from app.models import Link, User
from app.schemas import LinkCreate, LinkList, LinkOut, LinkUpdate
from app.security import rate_limited_user
from app.services import base62, cache
from app.services.ratelimit import limit_ip

router = APIRouter(
    prefix="/links",
    tags=["links"],
    dependencies=[Depends(limit_ip)],
    responses={401: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)


def to_out(link: Link) -> LinkOut:
    return LinkOut(
        id=link.id,
        code=link.code,
        short_url=f"{get_settings().base_url.rstrip('/')}/{link.code}",
        target_url=link.target_url,
        expires_at=link.expires_at,
        created_at=link.created_at,
    )


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def get_owned_link(db: Session, link_id: int, user: User) -> Link:
    """Fetch a link only if it belongs to `user`. Someone else's link looks like a 404,
    so ids can't be probed to discover what exists."""
    link = db.scalar(select(Link).where(Link.id == link_id, Link.owner_id == user.id))
    if link is None:
        raise NotFound("Link not found")
    return link


@router.post(
    "",
    response_model=LinkOut,
    status_code=201,
    responses={409: {"model": ErrorResponse}},
)
def create_link(
    body: LinkCreate,
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    expires_at = _aware(body.expires_at)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise Conflict("expires_at must be in the future")

    if body.custom_alias:
        link = Link(
            code=body.custom_alias,
            target_url=str(body.target_url),
            owner_id=user.id,
            expires_at=expires_at,
        )
        db.add(link)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise Conflict("Alias already in use") from None
        return to_out(link)

    # Generated code: insert first to get the autoincrement id, then base62-encode it.
    # Offsetting keeps early codes from being one character long and trivially guessable.
    link = Link(
        code=f"tmp-{datetime.now(UTC).timestamp()}-{user.id}",
        target_url=str(body.target_url),
        owner_id=user.id,
        expires_at=expires_at,
    )
    db.add(link)
    db.flush()
    code = base62.encode(link.id + 10_000_000)
    # An alias like this one could already own the encoded value; skip forward if so.
    while db.scalar(select(Link.id).where(Link.code == code)):
        code = base62.encode(base62.decode(code) + 1)
    link.code = code
    db.commit()
    return to_out(link)


@router.get("", response_model=LinkList)
def list_links(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    total = db.scalar(select(func.count()).select_from(Link).where(Link.owner_id == user.id))
    rows = db.scalars(
        select(Link)
        .where(Link.owner_id == user.id)
        .order_by(Link.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return LinkList(items=[to_out(r) for r in rows], total=total or 0, limit=limit, offset=offset)


@router.get("/{link_id}", response_model=LinkOut, responses={404: {"model": ErrorResponse}})
def get_link(
    link_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    return to_out(get_owned_link(db, link_id, user))


@router.patch("/{link_id}", response_model=LinkOut, responses={404: {"model": ErrorResponse}})
def update_link(
    link_id: int,
    body: LinkUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    link = get_owned_link(db, link_id, user)
    if body.target_url is not None:
        link.target_url = str(body.target_url)
    if body.clear_expiry:
        link.expires_at = None
    elif body.expires_at is not None:
        new_exp = _aware(body.expires_at)
        if new_exp <= datetime.now(UTC):
            raise Conflict("expires_at must be in the future")
        link.expires_at = new_exp
    db.commit()
    cache.invalidate(link.code)  # the redirect cache must not serve the old target
    return to_out(link)


@router.delete("/{link_id}", status_code=204, responses={404: {"model": ErrorResponse}})
def delete_link(
    link_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(rate_limited_user),
):
    link = get_owned_link(db, link_id, user)
    code = link.code
    db.delete(link)
    db.commit()
    cache.invalidate(code)
    return Response(status_code=204)
