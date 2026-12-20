import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator

ALIAS_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")

# Paths the app itself serves, so an alias can never shadow them.
RESERVED_CODES = {"auth", "links", "docs", "redoc", "openapi.json", "health", "static"}


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str


class LinkCreate(BaseModel):
    target_url: HttpUrl
    custom_alias: str | None = None
    expires_at: datetime | None = None

    @field_validator("custom_alias")
    @classmethod
    def valid_alias(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not ALIAS_RE.match(v):
            raise ValueError("alias must be 3-32 chars of letters, digits, '-' or '_'")
        if v.lower() in RESERVED_CODES:
            raise ValueError("alias is reserved")
        return v


class LinkUpdate(BaseModel):
    target_url: HttpUrl | None = None
    expires_at: datetime | None = None
    clear_expiry: bool = False


class LinkOut(BaseModel):
    id: int
    code: str
    short_url: str
    target_url: str
    expires_at: datetime | None
    created_at: datetime


class LinkList(BaseModel):
    items: list[LinkOut]
    total: int
    limit: int
    offset: int


class DayCount(BaseModel):
    day: date
    clicks: int


class ClicksPerDay(BaseModel):
    link_id: int
    total_clicks: int
    days: list[DayCount]


class ReferrerCount(BaseModel):
    referrer: str
    clicks: int


class TopReferrers(BaseModel):
    link_id: int
    referrers: list[ReferrerCount]
