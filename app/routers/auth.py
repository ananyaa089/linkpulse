from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import Conflict, ErrorResponse, Unauthorized
from app.models import User
from app.schemas import LoginIn, SignupIn, TokenOut, UserOut
from app.security import create_access_token, hash_password, verify_password
from app.services.ratelimit import limit_ip

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    dependencies=[Depends(limit_ip)],
    responses={429: {"model": ErrorResponse}},
)


@router.post(
    "/signup",
    response_model=UserOut,
    status_code=201,
    responses={409: {"model": ErrorResponse}},
)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("Email already registered")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # lost a race with a concurrent signup
        db.rollback()
        raise Conflict("Email already registered") from None
    return user


@router.post("/login", response_model=TokenOut, responses={401: {"model": ErrorResponse}})
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise Unauthorized("Incorrect email or password")
    return TokenOut(access_token=create_access_token(user.id))
