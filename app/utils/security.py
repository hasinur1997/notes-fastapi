"""Password hashing and JWT signing. The JWT algorithm is pinned to HS256."""
import asyncio
import time
from typing import Any

import bcrypt
import jwt

from app.config import settings

BCRYPT_COST = 12
ALGORITHM = "HS256"
# bcrypt only uses the first 72 bytes; newer libraries raise instead of truncating, so cut here.
_BCRYPT_MAX_BYTES = 72


def _prepare(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password_sync(password: str) -> str:
    """Hashes a password with bcrypt (cost 12). CPU-heavy: call `hash_password` from async code."""
    return bcrypt.hashpw(_prepare(password), bcrypt.gensalt(BCRYPT_COST)).decode()


async def hash_password(password: str) -> str:
    """Hashes a password with bcrypt in a worker thread so the event loop stays free."""
    return await asyncio.to_thread(hash_password_sync, password)


async def verify_password(password: str, hashed: str) -> bool:
    """Checks a plain-text password against a bcrypt hash in a worker thread."""
    return await asyncio.to_thread(bcrypt.checkpw, _prepare(password), hashed.encode())


# Compared against when the email is unknown, so login takes the same time either way and
# response timing does not reveal which emails have accounts.
DUMMY_HASH = hash_password_sync("timing-safe-placeholder")


def sign_token(user_id: int, role: str, token_version: int = 0) -> str:
    """Signs an access token with payload `{ sub, role, tv, iat, exp }`."""
    now = int(time.time())
    payload = {"sub": str(user_id), "role": role, "tv": token_version, "iat": now, "exp": now + settings.jwt_ttl_seconds}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def verify_token(token: str) -> dict[str, Any]:
    """Verifies signature, algorithm and expiry.

    Raises:
        jwt.ExpiredSignatureError: If the token has expired.
        jwt.InvalidTokenError: If it is malformed or the signature is invalid.
    """
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]})
