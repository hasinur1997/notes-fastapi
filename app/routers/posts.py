"""/api/posts routes. Reading is public; writing requires authentication and only the author may change a post."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core import rate_limit
from app.core.deps import CurrentUser, Session
from app.core.uploads import read_image_upload
from app.schemas.common import Id, ImageId
from app.schemas.posts import CreatePostBody, ListPostsQuery, UpdatePostBody
from app.services import post_service
from app.utils.image_storage import delete_images, upload_image

router = APIRouter()


@router.get("")
async def list_posts(query: Annotated[ListPostsQuery, Query()], session: Session) -> dict:
    """The public feed, newest first."""
    return await post_service.list_posts(session, query.page, query.limit)


@router.post("", status_code=201)
async def create_post(body: CreatePostBody, user: CurrentUser, session: Session) -> dict:
    """Publishes a post by the signed-in user."""
    return {"post": await post_service.create_post(session, user, body.model_dump(exclude_unset=True))}


@router.get("/{id}")
async def get_post(id: Id, session: Session) -> dict:
    """One public post (404 if missing)."""
    return {"post": await post_service.get_post(session, id)}


@router.patch("/{id}")
async def update_post(id: Id, body: UpdatePostBody, user: CurrentUser, session: Session) -> dict:
    """Edits the signed-in user's own post (404 if missing or not theirs)."""
    return {"post": await post_service.update_post(session, id, user, body.model_dump(exclude_unset=True))}


@router.delete("/{id}", status_code=204)
async def delete_post(id: Id, user: CurrentUser, session: Session) -> Response:
    """Deletes the signed-in user's own post and its images."""
    deleted = await post_service.delete_post(session, id, user)
    await session.commit()
    await delete_images([image["publicId"] for image in deleted["images"] or []])
    return Response(status_code=204)


@router.post("/{id}/images", status_code=201, dependencies=[Depends(rate_limit.upload_limiter)])
async def add_image(id: Id, request: Request, user: CurrentUser, session: Session) -> dict:
    """Adds an image to the user's own post (multipart field `image`)."""
    data = await read_image_upload(request)
    return {"post": await post_service.add_image(session, id, user, lambda: upload_image(data, f"posts/{user.id}"))}


@router.put("/{id}/images/{imageId}", dependencies=[Depends(rate_limit.upload_limiter)])
async def replace_image(id: Id, imageId: ImageId, request: Request, user: CurrentUser, session: Session) -> dict:
    """Replaces an image in place (after cropping)."""
    data = await read_image_upload(request)
    result = await post_service.replace_image(session, id, user, imageId, lambda: upload_image(data, f"posts/{user.id}"))
    await session.commit()
    await delete_images([result["replaced"]["publicId"]])
    return {"post": result["post"]}


@router.delete("/{id}/images/{imageId}")
async def remove_image(id: Id, imageId: ImageId, user: CurrentUser, session: Session) -> dict:
    """Removes an image from the user's own post."""
    result = await post_service.remove_image(session, id, user, imageId)
    await session.commit()
    await delete_images([result["removed"]["publicId"]])
    return {"post": result["post"]}
