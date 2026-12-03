"""/api/auth routes: register, login, current user and password reset (rate-limited where abuse is possible)."""
import asyncio
import logging

from fastapi import APIRouter, Depends

from app.core.db import SessionFactory
from app.core.deps import CurrentUser, Session
from app.core import rate_limit
from app.schemas.auth import ForgotPasswordBody, LoginBody, RegisterBody, ResetPasswordBody
from app.services import user_service
from app.utils.serializers import user_json

router = APIRouter()
log = logging.getLogger("notes.auth")
_background: set[asyncio.Task] = set()


@router.post("/register", status_code=201, dependencies=[Depends(rate_limit.register_limiter)])
async def register(body: RegisterBody, session: Session) -> dict:
    """Creates an account and signs the user in. The role is never taken from the request: always `user`.

    409 (via the error handler) if the email is already registered.
    """
    user = await user_service.create_user(
        session, name=body.name, email=body.email, password=body.password, role="user", interests=body.interests
    )
    return user_service.auth_response(user)


@router.post("/login", dependencies=[Depends(rate_limit.login_limiter)])
async def login(body: LoginBody, session: Session) -> dict:
    """Exchanges email and password for an access token (401 INVALID_CREDENTIALS for any mismatch)."""
    return await user_service.login(session, body.email, body.password)


@router.get("/me")
async def me(user: CurrentUser) -> dict:
    """The authenticated user."""
    return {"user": user_json(user)}


async def _send_reset(email: str) -> None:
    """Runs in the background with its own session, so the response never depends on whether the account exists."""
    try:
        async with SessionFactory() as session:
            await user_service.request_password_reset(session, email)
    except Exception as err:
        log.error("Password reset email failed: %s", err)


@router.post("/forgot-password", dependencies=[Depends(rate_limit.forgot_password_limiter)])
async def forgot_password(body: ForgotPasswordBody) -> dict:
    """Emails a reset link if the account exists. The reply is always the same, so it never reveals accounts."""
    task = asyncio.create_task(_send_reset(body.email))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"message": user_service.RESET_REQUESTED_MESSAGE}


@router.post("/reset-password", dependencies=[Depends(rate_limit.reset_password_limiter)])
async def reset_password(body: ResetPasswordBody, session: Session) -> dict:
    """Sets a new password with the token from the emailed link (400 INVALID_RESET_TOKEN if wrong, used or expired)."""
    await user_service.reset_password(session, email=body.email, token=body.token, password=body.password)
    return {"message": "Your password has been changed. You can sign in now."}
