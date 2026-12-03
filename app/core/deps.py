"""FastAPI dependencies: database session, authentication and role checks."""
from typing import Annotated

import jwt
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import ApiError
from app.models import User
from app.utils.security import verify_token

Session = Annotated[AsyncSession, Depends(get_session)]


def get_bearer_token(header: str | None) -> str | None:
    """Extracts the token from an `Authorization: Bearer <jwt>` header, or None."""
    parts = (header or "").split(" ")
    return parts[1] if len(parts) >= 2 and parts[0] == "Bearer" and parts[1] else None


async def current_user(request: Request, session: Session) -> User:
    """Requires a valid access token and returns the current user.

    The user is loaded from the database on every request (by primary key), so deleted users
    and role changes take effect immediately: the role in the token is never trusted.

    Raises:
        ApiError: 401 NO_TOKEN, TOKEN_EXPIRED, INVALID_TOKEN, USER_NOT_FOUND or TOKEN_REVOKED.
    """
    token = get_bearer_token(request.headers.get("authorization"))
    if not token:
        raise ApiError.unauthorized("Authentication required", "NO_TOKEN")
    try:
        payload = verify_token(token)
    except jwt.ExpiredSignatureError:
        raise ApiError.unauthorized("Session expired, please sign in again", "TOKEN_EXPIRED") from None
    except jwt.InvalidTokenError:
        raise ApiError.unauthorized("Invalid token", "INVALID_TOKEN") from None

    sub = payload.get("sub")
    if not (isinstance(sub, str) and sub.isdigit() and 0 < int(sub) <= 2**63 - 1):
        raise ApiError.unauthorized("Invalid token", "INVALID_TOKEN")

    user = (await session.execute(select(User).where(User.id == int(sub)))).scalar_one_or_none()
    if user is None:
        raise ApiError.unauthorized("User no longer exists", "USER_NOT_FOUND")
    # A password change increments token_version, signing out every session that started before it.
    if (payload.get("tv") or 0) != (user.token_version or 0):
        raise ApiError.unauthorized("Your password was changed. Please sign in again.", "TOKEN_REVOKED")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def require_admin(user: CurrentUser) -> User:
    """Requires the signed-in user to be an admin (role read from the database).

    Raises:
        ApiError: 403 FORBIDDEN for other roles.
    """
    if user.role != "admin":
        raise ApiError.forbidden("You do not have permission to do this", "FORBIDDEN")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
