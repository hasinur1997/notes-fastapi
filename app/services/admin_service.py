"""Administration: managing accounts and reading every note.

Callers must already be checked as admins (the /api/admin router requires the admin role).
"""
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import Note, Post, User
from app.services import note_service
from app.services.people import attach_people
from app.services.user_service import create_user as create_account
from app.utils.image_storage import delete_images
from app.utils.labels import normalize_interests
from app.utils.pagination import build_list_response
from app.utils.security import hash_password
from app.utils.serializers import admin_user_json, user_json

U = User.__table__
N = Note.__table__
P = Post.__table__

_ADMIN_COLUMNS = (U.c.id, U.c.name, U.c.email, U.c.role, U.c.interests, U.c.avatar, U.c.created_at, U.c.updated_at)
EDITABLE_FIELDS = ("name", "email", "role", "interests")


async def list_users(session: AsyncSession, query, admin_id: int) -> dict:
    """A page of users, newest first, in the order of the primary key index.

    `q` keeps users whose name or email contains it (escaped, case-insensitive): an approved exception
    to the index rule, because substring search cannot use an index and reads every user.
    `excludeSelf` leaves the signed-in admin out.
    """
    conditions = []
    if query.q:
        conditions.append(or_(U.c.name.icontains(query.q, autoescape=True), U.c.email.icontains(query.q, autoescape=True)))
    if query.excludeSelf:
        conditions.append(U.c.id != admin_id)
    rows = (
        await session.execute(select(*_ADMIN_COLUMNS).where(*conditions).order_by(U.c.id.desc()).limit(query.limit).offset(query.skip))
    ).mappings().all()
    total = (await session.execute(select(func.count()).select_from(U).where(*conditions))).scalar_one()
    return build_list_response([admin_user_json(r) for r in rows], page=query.page, limit=query.limit, total=total)


async def list_user_notes(session: AsyncSession, admin_id: int, user_id: int, query) -> dict:
    """One user's notes exactly as that user sees them (owned + shared), newest first, read-only.

    Raises:
        ApiError: 404 if there is no such user.
    """
    found = (await session.execute(select(U.c.id).where(U.c.id == user_id))).first()
    if not found:
        raise ApiError.not_found("User not found")
    return await note_service.list_notes_for(
        session, user_id, admin_id, page=query.page, limit=query.limit, pinned=query.pinned
    )


async def get_user(session: AsyncSession, user_id: int) -> dict:
    """One user by id.

    Raises:
        ApiError: 404 if there is no such user.
    """
    row = (await session.execute(select(*_ADMIN_COLUMNS).where(U.c.id == user_id))).mappings().first()
    if not row:
        raise ApiError.not_found("User not found")
    return admin_user_json(row)


async def create_user(session: AsyncSession, data: dict) -> dict:
    """Creates an account with the given role (a duplicate email becomes 409 in the error handler)."""
    user = await create_account(
        session, name=data["name"], email=data["email"], password=data["password"],
        role=data.get("role", "user"), interests=data.get("interests"),
    )
    return user_json(user)


async def update_user(session: AsyncSession, actor: User, user_id: int, data: dict) -> dict:
    """Updates another account (or the admin's own, except its role).

    Setting a password signs the user out everywhere (token_version is bumped).

    Raises:
        ApiError: 403 SELF_ROLE_CHANGE when an admin changes their own role; 404 if the user does not exist.
    """
    user = (await session.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if not user:
        raise ApiError.not_found("User not found")
    if user.id == actor.id and "role" in data and data["role"] != user.role:
        raise ApiError.forbidden("You can't change your own role", "SELF_ROLE_CHANGE")
    for field in EDITABLE_FIELDS:
        if field in data:
            setattr(user, field, normalize_interests(data[field]) if field == "interests" else data[field])
    if "password" in data:
        user.password = await hash_password(data["password"])
        user.token_version = (user.token_version or 0) + 1
    await session.flush()
    await session.refresh(user)
    return user_json(user)


async def delete_user(session: AsyncSession, actor: User, user_id: int) -> None:
    """Deletes an account and everything that belongs to it.

    Notes, posts and shared-note entries go with it through ON DELETE CASCADE in one transaction;
    stored files are removed afterwards, so a failed request never leaves a note pointing at a deleted file.

    Raises:
        ApiError: 403 SELF_DELETE when an admin deletes their own account; 404 if the user does not exist.
    """
    if actor.id == user_id:
        raise ApiError.forbidden("You can't delete your own account", "SELF_DELETE")
    user = (await session.execute(select(U.c.id, U.c.avatar).where(U.c.id == user_id))).mappings().first()
    if not user:
        raise ApiError.not_found("User not found")
    owned = (await session.execute(select(N.c.images).where(N.c.owner_id == user_id))).scalars().all()
    posts = (await session.execute(select(P.c.images).where(P.c.author_id == user_id))).scalars().all()
    await session.execute(delete(U).where(U.c.id == user_id))
    await session.commit()

    files = [image["publicId"] for images in (*owned, *posts) for image in images or []]
    if user["avatar"] and user["avatar"].get("publicId"):
        files.append(user["avatar"]["publicId"])
    await delete_images(files)


async def list_all_notes(session: AsyncSession, admin_id: int, query) -> dict:
    """Every note (read-only for admins), newest first, optionally one owner's."""
    conditions = [N.c.owner_id == query.owner] if query.owner else []
    rows = (
        await session.execute(
            select(N, note_service.collab_ids(N.c.id)).where(*conditions).order_by(N.c.id.desc()).limit(query.limit).offset(query.skip)
        )
    ).mappings().all()
    total = (await session.execute(select(func.count()).select_from(N).where(*conditions))).scalar_one()
    return build_list_response(await attach_people(session, rows, admin_id), page=query.page, limit=query.limit, total=total)
