"""Creates the first admin account. Used by `python -m scripts.seed`."""
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.schemas.common import Email, Name, Password, Strict
from app.services.user_service import create_user


class AdminInput(Strict):
    """Same rules as registration, so the admin can sign in through the normal login form."""

    name: Name
    email: Email
    password: Password


def validate_admin(name: str | None, email: str | None, password: str | None) -> AdminInput:
    """Validates ADMIN_* values.

    Raises:
        pydantic.ValidationError: If a value is missing or invalid (e.g. a password under 8 characters).
    """
    return AdminInput.model_validate({"name": name, "email": email, "password": password})


async def ensure_admin(session: AsyncSession, name: str | None, email: str | None, password: str | None) -> dict:
    """Ensures an admin account exists for the email. Safe to run repeatedly.

    An existing admin is left untouched (its password is never overwritten). An existing non-admin account
    is NOT promoted, so a seed run can never silently grant admin rights to someone else's account.

    Returns:
        `{ status: "created" | "exists", email }`.

    Raises:
        ValidationError: If the values are missing or invalid.
        RuntimeError: If a non-admin account already uses the email.
    """
    admin = validate_admin(name, email, password)
    existing = (await session.execute(select(User.role).where(User.email == admin.email))).scalar_one_or_none()
    if existing == "admin":
        return {"status": "exists", "email": admin.email}
    if existing:
        raise RuntimeError(
            f"A non-admin account already uses {admin.email}. Choose another ADMIN_EMAIL; "
            "existing accounts are never promoted automatically."
        )
    await create_user(session, name=admin.name, email=admin.email, password=admin.password, role="admin")
    return {"status": "created", "email": admin.email}
