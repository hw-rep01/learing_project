"""FastAPI dependencies: current-user resolution, role guards and rate limiting."""
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import UserRole
from app.core.database import get_db
from app.core.security import decode_token
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

# --------------------------------------------------------------------------- #
# Simple in-memory sliding-window rate limiter (per client IP).
# For multi-instance deployments swap this for a Redis-backed implementation.
# --------------------------------------------------------------------------- #
_REQUEST_LOG: Dict[str, Deque[float]] = defaultdict(deque)


def _check_rate_limit(key: str, limit: int) -> None:
    """Raise 429 when `key` exceeded `limit` requests in the last 60 seconds."""
    now = time.monotonic()
    window = _REQUEST_LOG[key]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please slow down.",
            headers={"Retry-After": "60"},
        )
    window.append(now)


def rate_limit(request: Request) -> None:
    """Dependency enforcing the global API rate limit."""
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"api:{client_ip}", settings.RATE_LIMIT_PER_MINUTE)


def auth_rate_limit(request: Request) -> None:
    """Stricter dependency for authentication endpoints (brute-force guard)."""
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"auth:{client_ip}", settings.AUTH_RATE_LIMIT_PER_MINUTE)


def reset_rate_limits() -> None:
    """Clear stored counters – used by tests."""
    _REQUEST_LOG.clear()


# --------------------------------------------------------------------------- #
# Authentication / authorization
# --------------------------------------------------------------------------- #
def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the authenticated user from a Bearer JWT."""
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(token, expected_type="access")
    if payload is None or "sub" not in payload:
        raise credentials_error
    user = db.get(User, int(payload["sub"]))
    if user is None:
        raise credentials_error
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account disabled")
    return user


def require_roles(*roles: UserRole):
    """Return a dependency that permits only the given roles (admin always allowed)."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role == UserRole.ADMIN or user.role in roles:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions for this action",
        )

    return checker


require_student = require_roles(UserRole.STUDENT)
require_section_rep = require_roles(UserRole.SECTION_REP, UserRole.PROFESSOR)
require_professor = require_roles(UserRole.PROFESSOR)
require_admin = require_roles(UserRole.ADMIN)
