"""JWT issuing/verification and FastAPI access-control dependencies."""
import time
from dataclasses import dataclass

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import settings

ISSUER = "budget-copilot"
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    role: str
    token: str  # raw JWT, forwarded when one service calls another on the user's behalf


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def create_token(user_id: int, email: str, role: str, ttl_seconds: int | None = None) -> str:
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "iss": ISSUER,
        "iat": now,
        "exp": now + (ttl_seconds or settings.jwt_ttl_seconds()),
    }
    return jwt.encode(payload, settings.jwt_secret(), algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret(), algorithms=["HS256"], issuer=ISSUER)


def user_id_from_header(authorization: str | None) -> int | None:
    """Best-effort user id for usage stats; never raises."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        return int(decode_token(authorization[7:])["sub"])
    except Exception:
        return None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


# async (though they never await) so FastAPI runs them on the event loop instead of hopping
# to a worker thread on every request; they're pure CPU work, so there's nothing to block on.
async def require_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if creds is None:
        raise _unauthorized("Missing bearer token")
    try:
        claims = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise _unauthorized("Invalid or expired token")
    return CurrentUser(int(claims["sub"]), claims["email"], claims["role"], creds.credentials)


async def require_admin(user: CurrentUser = Depends(require_user)) -> CurrentUser:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return user
