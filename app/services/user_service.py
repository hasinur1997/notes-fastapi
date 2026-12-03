"""Accounts: registration, login, profile, settings, avatar and password reset."""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urljoin

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import ApiError
from app.models import User
from app.utils.image_storage import delete_images, upload_image
from app.utils.labels import normalize_interests
from app.utils.mailer import escape_html, send_mail
from app.utils.security import DUMMY_HASH, hash_password, sign_token, verify_password
from app.utils.serializers import user_json

log = logging.getLogger("notes.users")

RESET_TOKEN_TTL = timedelta(minutes=30)
RESET_TOKEN_BYTES = 32
RESET_REQUESTED_MESSAGE = "If an account exists for that email, we've sent a link to reset the password."


async def create_user(
    session: AsyncSession, *, name: str, email: str, password: str, role: str = "user", interests: list[str] | None = None
) -> User:
    """Creates an account. The password is hashed with bcrypt; a duplicate email becomes 409 in the error handler."""
    user = User(
        name=name, email=email, password=await hash_password(password), role=role,
        interests=normalize_interests(interests),
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


def auth_response(user: User) -> dict:
    """`{ token, user }` for register and login."""
    return {"token": sign_token(user.id, user.role, user.token_version), "user": user_json(user)}


async def login(session: AsyncSession, email: str, password: str) -> dict:
    """Exchanges email and password for an access token.

    Unknown email and wrong password return the same 401 so accounts cannot be enumerated.

    Raises:
        ApiError: 401 INVALID_CREDENTIALS.
    """
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    valid = await verify_password(password, user.password if user else DUMMY_HASH)
    if not user or not valid:
        raise ApiError.unauthorized("Invalid email or password", "INVALID_CREDENTIALS")
    return auth_response(user)


def update_profile(user: User, data: dict) -> None:
    """Applies the profile fields a user may change themselves (name, interests); the caller commits."""
    if "name" in data:
        user.name = data["name"]
    if "interests" in data:
        user.interests = normalize_interests(data["interests"])


def update_settings(user: User, data: dict) -> None:
    """Applies the settings a user may change; the caller commits."""
    if "notesPagination" in data:
        user.notes_pagination = data["notesPagination"]
    if "notesPerPage" in data:
        user.notes_per_page = data["notesPerPage"]


async def set_avatar(user: User, data: bytes) -> None:
    """Sets the profile photo, replacing and deleting the previous one."""
    previous = (user.avatar or {}).get("publicId")
    image = await upload_image(data, f"avatars/{user.id}")
    user.avatar = {k: image[k] for k in ("url", "publicId", "width", "height")}
    if previous:
        await delete_images([previous])


async def remove_avatar(user: User) -> None:
    """Removes the profile photo (initials are shown instead)."""
    previous = (user.avatar or {}).get("publicId")
    user.avatar = None
    if previous:
        await delete_images([previous])


# --- password reset --------------------------------------------------------------------------
# The emailed token is 32 random bytes; only its SHA-256 hash is stored, so a database leak cannot be
# used to reset passwords. It expires after 30 minutes and works once. Requesting a reset never
# reveals whether an account exists. A successful reset increments token_version, which invalidates
# every token issued earlier, and sends a "password changed" notice.

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_link(email: str, token: str) -> str:
    """Builds the reset link for the web app."""
    return urljoin(str(settings.APP_URL), "/reset-password") + "?" + urlencode({"email": email, "token": token})


async def request_password_reset(session: AsyncSession, email: str) -> bool:
    """Creates a reset token for the account (if it exists) and emails the link.

    Callers must respond the same way whether or not an account exists. Returns True if an email was sent.
    """
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user:
        return False
    token = secrets.token_hex(RESET_TOKEN_BYTES)
    user.reset_password_token_hash = _hash_token(token)
    user.reset_password_expires_at = datetime.now(timezone.utc) + RESET_TOKEN_TTL
    await session.commit()

    link = reset_link(user.email, token)
    name = escape_html(user.name)
    await send_mail(
        to=user.email,
        subject="Reset your Notes password",
        text=(
            f"Hi {user.name},\n\nWe received a request to reset your Notes password.\n"
            f"Open this link within 30 minutes to choose a new one:\n\n{link}\n\n"
            "If you didn't ask for this, you can ignore this email. Your password won't change."
        ),
        html_body=(
            f"<p>Hi {name},</p><p>We received a request to reset your Notes password.</p>"
            f'<p><a href="{escape_html(link)}" style="display:inline-block;padding:10px 18px;background:#f2a93b;'
            'color:#2b211a;border-radius:10px;text-decoration:none;font-weight:bold">Choose a new password</a></p>'
            "<p>This link works once and expires in 30 minutes.</p>"
            "<p>If you didn't ask for this, you can ignore this email. Your password won't change.</p>"
        ),
    )
    return True


async def reset_password(session: AsyncSession, *, email: str, token: str, password: str) -> None:
    """Sets a new password using a valid, unexpired reset token, then clears the token.

    Raises:
        ApiError: 400 INVALID_RESET_TOKEN if the link is wrong, used or expired.
    """
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    stored = user.reset_password_token_hash if user else None
    valid = bool(
        stored
        and user.reset_password_expires_at
        and user.reset_password_expires_at > datetime.now(timezone.utc)
        and hmac.compare_digest(_hash_token(token), stored)
    )
    if not valid:
        raise ApiError.bad_request(
            "This reset link is invalid or has expired. Please request a new one.", "INVALID_RESET_TOKEN"
        )
    user.password = await hash_password(password)
    user.reset_password_token_hash = None
    user.reset_password_expires_at = None
    # Revokes every access token issued before this reset.
    user.token_version = (user.token_version or 0) + 1
    await session.commit()

    try:
        await send_mail(
            to=user.email,
            subject="Your Notes password was changed",
            text=(
                f"Hi {user.name},\n\nYour Notes password was just changed and you were signed out on other devices.\n"
                "If this wasn't you, reset your password again right away."
            ),
            html_body=(
                f"<p>Hi {escape_html(user.name)},</p><p>Your Notes password was just changed and you were signed out "
                "on other devices.</p><p>If this wasn't you, reset your password again right away.</p>"
            ),
        )
    except Exception as err:  # the notice is best effort; the password is already changed
        log.error("Could not send password-changed email: %s", err)
