"""/api/admin routes. Every route requires a signed-in admin (role read from the database)."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.core.deps import AdminUser, Session, require_admin
from app.schemas.admin import (
    CreateUserBody, InterestGroupsQuery, ListAllNotesQuery, ListUsersQuery, UpdateUserBody, UserNotesQuery,
)
from app.schemas.common import Id
from app.services import admin_service
from app.services.interest_groups import get_interest_groups

router = APIRouter(dependencies=[Depends(require_admin)])


@router.get("/users")
async def list_users(query: Annotated[ListUsersQuery, Query()], admin: AdminUser, session: Session) -> dict:
    """A page of users, newest first; `q` searches name and email, `excludeSelf` leaves out the admin."""
    return await admin_service.list_users(session, query, admin.id)


@router.post("/users", status_code=201)
async def create_user(body: CreateUserBody, session: Session) -> dict:
    """Creates an account with any role (409 on a duplicate email)."""
    return {"user": await admin_service.create_user(session, body.model_dump(exclude_unset=True))}


# Registered before /users/{id} so "grouped-by-interest" is not read as an id.
@router.get("/users/grouped-by-interest")
async def list_interest_groups(query: Annotated[InterestGroupsQuery, Query()], session: Session) -> dict:
    """Scenario 1: users grouped by interest, paginated, in one statement."""
    return await get_interest_groups(session, page=query.page, limit=query.limit, interest=query.interest)


@router.get("/users/{id}")
async def get_user(id: Id, session: Session) -> dict:
    """One user (404 if missing)."""
    return {"user": await admin_service.get_user(session, id)}


@router.patch("/users/{id}")
async def update_user(id: Id, body: UpdateUserBody, admin: AdminUser, session: Session) -> dict:
    """Changes name, email, role, interests or password (403 SELF_ROLE_CHANGE for the admin's own role)."""
    return {"user": await admin_service.update_user(session, admin, id, body.model_dump(exclude_unset=True))}


@router.delete("/users/{id}", status_code=204)
async def delete_user(id: Id, admin: AdminUser, session: Session) -> Response:
    """Deletes a user with their notes, posts and files (403 SELF_DELETE for the admin's own account)."""
    await admin_service.delete_user(session, admin, id)
    return Response(status_code=204)


@router.get("/users/{id}/notes")
async def list_user_notes(id: Id, query: Annotated[UserNotesQuery, Query()], admin: AdminUser, session: Session) -> dict:
    """That user's notes as they see them, read-only (404 if the user does not exist)."""
    return await admin_service.list_user_notes(session, admin.id, id, query)


@router.get("/notes")
async def list_all_notes(query: Annotated[ListAllNotesQuery, Query()], admin: AdminUser, session: Session) -> dict:
    """Every note newest first, read-only, optionally one owner's."""
    return await admin_service.list_all_notes(session, admin.id, query)
