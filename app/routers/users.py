"""/api/users routes: the signed-in user's account, and public profiles with posts."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core import rate_limit
from app.core.deps import CurrentUser, Session
from app.core.uploads import read_image_upload
from app.schemas.common import Id
from app.schemas.posts import ListPostsQuery
from app.schemas.users import UpdateMeBody, UpdateSettingsBody
from app.services import post_service, user_service
from app.utils.serializers import user_json

router = APIRouter()


async def _saved(session: Session, user) -> dict:
    """Flushes the user's changes and reloads server-set columns (updated_at) before serializing."""
    await session.flush()
    await session.refresh(user)
    return {"user": user_json(user)}


@router.patch("/me")
async def update_me(body: UpdateMeBody, user: CurrentUser, session: Session) -> dict:
    """Updates the signed-in user's own name and/or interests (nothing else can be changed here)."""
    user_service.update_profile(user, body.model_dump(exclude_unset=True))
    return await _saved(session, user)


@router.patch("/me/settings")
async def update_settings(body: UpdateSettingsBody, user: CurrentUser, session: Session) -> dict:
    """Updates any of the signed-in user's settings (notesPagination, notesPerPage)."""
    user_service.update_settings(user, body.model_dump(exclude_unset=True))
    return await _saved(session, user)


@router.post("/me/avatar", dependencies=[Depends(rate_limit.upload_limiter)])
async def upload_avatar(request: Request, user: CurrentUser, session: Session) -> dict:
    """Sets the profile photo (multipart field `image`), replacing and deleting the previous one."""
    await user_service.set_avatar(user, await read_image_upload(request))
    return await _saved(session, user)


@router.delete("/me/avatar")
async def delete_avatar(user: CurrentUser, session: Session) -> dict:
    """Removes the profile photo."""
    await user_service.remove_avatar(user)
    return await _saved(session, user)


@router.get("/{id}/posts")
async def list_user_posts(id: Id, query: Annotated[ListPostsQuery, Query()], session: Session) -> dict:
    """A user's public profile and posts (Scenario 2, one statement). 404 if the user does not exist."""
    return await post_service.list_user_posts(session, id, query.page, query.limit)
