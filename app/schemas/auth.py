"""Request schemas for /api/auth."""
from typing import Annotated

from pydantic import Field, StringConstraints

from app.schemas.common import Email, Interests, Name, Password, Strict


class RegisterBody(Strict):
    """POST /api/auth/register. `role` is deliberately not accepted."""

    name: Name
    email: Email
    password: Password
    interests: Interests = None


class LoginBody(Strict):
    """POST /api/auth/login. Password strength is not checked here, only presence."""

    email: Email
    password: Annotated[str, Field(min_length=1, max_length=72)]


class ForgotPasswordBody(Strict):
    """POST /api/auth/forgot-password."""

    email: Email


class ResetPasswordBody(Strict):
    """POST /api/auth/reset-password. The token is the 64-character hex value from the emailed link."""

    email: Email
    token: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    password: Password
