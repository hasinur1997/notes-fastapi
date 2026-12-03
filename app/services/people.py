"""Attaching people (owner, collaborators) to notes with ONE extra query per page."""
from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.utils.serializers import note_json, person_json

_U = User.__table__


async def attach_people(session: AsyncSession, rows: list[Mapping], viewer_id: int) -> list[dict]:
    """Replaces owner and collaborator ids with `{ _id, name, email, avatar }` for a whole page.

    Each row needs `collab_ids` (the collaborator ids in the order they were added). Uses one query
    on users by primary key. Adds `isOwner` for the viewer. A deleted account shows as "Unknown user".
    """
    ids = {row["owner_id"] for row in rows}
    for row in rows:
        ids.update(row["collab_ids"] or [])
    people: dict[int, Mapping] = {}
    if ids:
        result = await session.execute(select(_U.c.id, _U.c.name, _U.c.email, _U.c.avatar).where(_U.c.id.in_(ids)))
        people = {person["id"]: person for person in result.mappings()}
    return [
        note_json(
            row,
            owner=person_json(people.get(row["owner_id"]), row["owner_id"]),
            collaborators=[person_json(people.get(cid), cid) for cid in row["collab_ids"] or []],
            is_owner=row["owner_id"] == viewer_id,
        )
        for row in rows
    ]
