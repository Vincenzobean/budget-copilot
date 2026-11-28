from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from budgetcommon import settings
from budgetcommon.db import get_session
from budgetcommon.security import (
    CurrentUser,
    create_token,
    hash_password,
    require_admin,
    require_user,
    verify_password,
)

from .models import User
from .schemas import LoginRequest, Profile, RegisterRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# Compared against when the email doesn't exist, so login takes the same time either way
# and response timing doesn't reveal which emails are registered.
_DUMMY_HASH = hash_password("not-a-real-password")


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_token(user.id, user.email, user.role),
        expires_in=settings.jwt_ttl_seconds(),
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED,
             summary="Create an account and return a JWT")
def register(body: RegisterRequest, db: Session = Depends(get_session)) -> TokenResponse:
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        **body.model_dump(exclude={"email", "password"}),
    )
    db.add(user)
    db.commit()
    return _token_response(user)


@router.post("/login", response_model=TokenResponse, summary="Exchange email/password for a JWT")
def login(body: LoginRequest, db: Session = Depends(get_session)) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not verify_password(body.password, user.password_hash if user else _DUMMY_HASH) or not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    return _token_response(user)


@router.get("/me", response_model=UserOut, summary="Current user's profile")
def me(current: CurrentUser = Depends(require_user), db: Session = Depends(get_session)) -> User:
    user = db.get(User, current.id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User no longer exists")
    return user


@router.patch("/me", response_model=UserOut, summary="Update profile (used for peer benchmarking)")
def update_me(body: Profile, current: CurrentUser = Depends(require_user),
              db: Session = Depends(get_session)) -> User:
    user = db.get(User, current.id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User no longer exists")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.commit()
    return user


@router.get("/users/count", summary="Number of registered users (admin only)")
def user_count(_: CurrentUser = Depends(require_admin), db: Session = Depends(get_session)) -> dict:
    return {"users": db.scalar(select(func.count(User.id)))}
