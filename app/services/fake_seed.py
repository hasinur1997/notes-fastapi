"""Writes and removes fake test data. Every row it creates carries the `fake_seed` marker."""
import secrets

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import Note, NoteCollaborator, User
from app.services.fake_data import build_fake_notes
from app.utils.labels import normalize_labels
from app.utils.security import hash_password

N = Note.__table__
U = User.__table__
C = NoteCollaborator.__table__

# A second account that owns notes shared with the target user.
FAKE_COLLABORATOR = {"name": "Sample Collaborator", "email": "sample.collaborator@example.com"}


async def _insert_notes(session: AsyncSession, owner_id: int, notes: list[dict], collaborator_id: int) -> int:
    """Inserts fake notes with their chosen timestamps, oldest id first, and shares the flagged ones."""
    if not notes:
        return 0
    rows = [
        {**{k: v for k, v in note.items() if k != "share"}, "labels": normalize_labels(note["labels"]),
         "owner_id": owner_id, "fake_seed": True}
        for note in notes
    ]
    ids = (await session.execute(insert(N).returning(N.c.id), rows)).scalars().all()
    shared = [{"note_id": nid, "user_id": collaborator_id} for nid, note in zip(ids, notes) if note["share"]]
    if shared:
        await session.execute(insert(C), shared)
    return len(ids)


async def _ensure_collaborator(session: AsyncSession) -> int:
    """Finds or creates the fake collaborator account (marked, with an unusable random password)."""
    existing = (await session.execute(select(U.c.id).where(U.c.email == FAKE_COLLABORATOR["email"]))).scalar_one_or_none()
    if existing:
        return existing
    return (
        await session.execute(
            insert(U).returning(U.c.id).values(
                **FAKE_COLLABORATOR, password=await hash_password(secrets.token_hex(24)), fake_seed=True
            )
        )
    ).scalar_one()


async def seed_fake_data(session: AsyncSession, *, email: str, count: int, seed: int = 42) -> dict:
    """Adds `count` fake notes for an existing user (some shared with a sample collaborator), plus a few
    notes the sample collaborator shares with them.

    Raises:
        ApiError: 404 if no account uses the email.
    """
    user_id = (await session.execute(select(U.c.id).where(U.c.email == email))).scalar_one_or_none()
    if not user_id:
        raise ApiError.not_found(f"No account uses {email}")
    collaborator_id = await _ensure_collaborator(session)
    own = await _insert_notes(session, user_id, build_fake_notes(count=count, seed=seed, share_every=15), collaborator_id)
    others = build_fake_notes(count=max(3, round(count / 10)), seed=seed + 1, shared=True)
    shared_with_user = await _insert_notes(session, collaborator_id, others, user_id)
    return {"own": own, "sharedWithUser": shared_with_user}


async def clear_fake_data(session: AsyncSession, *, email: str) -> dict:
    """Removes all fake data: marked notes of the user and of the sample collaborator, and the collaborator.

    Real notes are never matched (they have no marker).
    """
    user_id = (await session.execute(select(U.c.id).where(U.c.email == email))).scalar_one_or_none()
    collaborator_id = (
        await session.execute(select(U.c.id).where(U.c.email == FAKE_COLLABORATOR["email"], U.c.fake_seed.is_(True)))
    ).scalar_one_or_none()
    notes = 0
    # One owner at a time, so each delete uses notes_owner_id_idx.
    for owner in (user_id, collaborator_id):
        if owner:
            notes += (await session.execute(delete(N).where(N.c.owner_id == owner, N.c.fake_seed.is_(True)))).rowcount
    users = 0
    if collaborator_id:
        # Collaborator rows on real notes go with the account (ON DELETE CASCADE).
        users = (await session.execute(delete(U).where(U.c.id == collaborator_id))).rowcount
    return {"notes": notes, "users": users}
