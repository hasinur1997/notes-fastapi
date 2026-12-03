"""/api/notes routes. Every route requires authentication.

Static paths (/summary, /labels/:name) are registered before /{id} so they are not read as ids.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core import rate_limit
from app.core.deps import CurrentUser, Session, current_user
from app.core.errors import ApiError
from app.core.uploads import read_image_upload
from app.schemas.common import Id, ImageId
from app.schemas.notes import AddCollaboratorBody, CreateNoteBody, LabelName, ListNotesQuery, NameBody, UpdateNoteBody
from app.services import note_service
from app.utils.image_storage import delete_images, upload_image

router = APIRouter(dependencies=[Depends(current_user)])
NOT_FOUND = "Note not found"


@router.get("")
async def list_notes(query: Annotated[ListNotesQuery, Query()], user: CurrentUser, session: Session) -> dict:
    """A page of notes the user owns or collaborates on, newest first, optionally filtered."""
    return await note_service.list_notes(session, user.id, query)


@router.post("", status_code=201)
async def create_note(body: CreateNoteBody, user: CurrentUser, session: Session) -> dict:
    """Creates a note owned by the user."""
    return {"note": await note_service.create_note(session, user.id, body.model_dump(exclude_unset=True))}


@router.get("/summary")
async def get_summary(user: CurrentUser, session: Session) -> dict:
    """Totals and label counts for the sidebar."""
    return await note_service.get_notes_summary(session, user)


@router.post("/labels", status_code=201)
async def create_label(body: NameBody, user: CurrentUser, session: Session) -> dict:
    """Creates a label that no note uses yet (409 if it exists ignoring case, 400 at the limit)."""
    return {"label": await note_service.create_label(session, user, body.name)}


# `:path` because the web app percent-encodes label names and the server decodes "%2F" before routing.
@router.patch("/labels/{name:path}")
async def rename_label(name: LabelName, body: NameBody, user: CurrentUser, session: Session) -> dict:
    """Renames a label on every note the user can see (404 if nothing has the label)."""
    result = await note_service.rename_label(session, user, name, body.name)
    if not result["found"]:
        raise ApiError.not_found("Label not found")
    return {"label": body.name, "notesUpdated": result["notesUpdated"]}


@router.delete("/labels/{name:path}", status_code=204)
async def delete_label(name: LabelName, user: CurrentUser, session: Session) -> Response:
    """Removes a label from every note the user can see (404 if nothing has the label)."""
    if not (await note_service.delete_label(session, user, name))["found"]:
        raise ApiError.not_found("Label not found")
    return Response(status_code=204)


@router.get("/{id}")
async def get_note(id: Id, user: CurrentUser, session: Session) -> dict:
    """One note (owner or collaborator; any note for admins). 404 if missing or not visible."""
    note = await note_service.find_note(session, id, user)
    if not note:
        raise ApiError.not_found(NOT_FOUND)
    return {"note": note}


@router.patch("/{id}")
async def update_note(id: Id, body: UpdateNoteBody, user: CurrentUser, session: Session) -> dict:
    """Updates a note the user owns or collaborates on (404 if missing or not accessible)."""
    note = await note_service.update_note(session, id, user.id, body.model_dump(exclude_unset=True))
    if not note:
        raise ApiError.not_found(NOT_FOUND)
    return {"note": note}


@router.delete("/{id}", status_code=204)
async def delete_note(id: Id, user: CurrentUser, session: Session) -> Response:
    """Deletes the user's own note and its stored images (404 if missing or not owned)."""
    deleted = await note_service.delete_note(session, id, user.id)
    if not deleted:
        raise ApiError.not_found(NOT_FOUND)
    await session.commit()
    await delete_images([image["publicId"] for image in deleted["images"] or []])
    return Response(status_code=204)


@router.post("/{id}/copy", status_code=201)
async def copy_note(id: Id, user: CurrentUser, session: Session) -> dict:
    """Copies a visible note into a new note owned by the user."""
    note = await note_service.copy_note(session, id, user.id)
    if not note:
        raise ApiError.not_found(NOT_FOUND)
    return {"note": note}


@router.post("/{id}/collaborators")
async def add_collaborator(id: Id, body: AddCollaboratorBody, user: CurrentUser, session: Session) -> dict:
    """Shares the user's own note with another account by email."""
    return {"note": await note_service.add_collaborator(session, id, user.id, body.email)}


@router.delete("/{id}/collaborators/{userId}", status_code=204)
async def remove_collaborator(id: Id, userId: Id, user: CurrentUser, session: Session) -> Response:
    """The owner removes someone, or a collaborator leaves (404 if the note is not found or not allowed)."""
    if not await note_service.remove_collaborator(session, id, user.id, userId):
        raise ApiError.not_found(NOT_FOUND)
    return Response(status_code=204)


@router.post("/{id}/images", status_code=201, dependencies=[Depends(rate_limit.upload_limiter)])
async def add_image(id: Id, request: Request, user: CurrentUser, session: Session) -> dict:
    """Attaches one uploaded image (multipart field `image`)."""
    data = await read_image_upload(request)
    note = await note_service.add_image(session, id, user.id, lambda: upload_image(data, f"notes/{user.id}"))
    return {"note": note}


@router.put("/{id}/images/{imageId}", dependencies=[Depends(rate_limit.upload_limiter)])
async def replace_image(id: Id, imageId: ImageId, request: Request, user: CurrentUser, session: Session) -> dict:
    """Replaces an image with a new upload, keeping its position, and deletes the old file (after cropping)."""
    data = await read_image_upload(request)
    result = await note_service.replace_image(session, id, user.id, imageId, lambda: upload_image(data, f"notes/{user.id}"))
    await session.commit()
    await delete_images([result["replaced"]["publicId"]])
    return {"note": result["note"]}


@router.delete("/{id}/images/{imageId}")
async def remove_image(id: Id, imageId: ImageId, user: CurrentUser, session: Session) -> dict:
    """Removes an image from the note and from storage."""
    result = await note_service.remove_image(session, id, user.id, imageId)
    if not result:
        raise ApiError.not_found("Image not found")
    await session.commit()
    await delete_images([result["removed"]["publicId"]])
    return {"note": result["note"]}
