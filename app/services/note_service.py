"""Notes business logic.

Access model: the owner can do everything; collaborators can read and edit a shared note but cannot
delete it or manage its collaborators. Every query that lists or finds notes uses two branches,
"owned" and "shared with me", each served by its own index (notes_owner_id_idx and
note_collaborators_user_id_idx) and merged in id order without an in-memory sort.
Functions take plain values and return plain data.
"""
import re
from collections.abc import Mapping

from sqlalchemy import and_, any_, delete, exists, func, insert, literal, or_, select, text, union_all, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import Note, NoteCollaborator, User
from app.models.base import MAX_COLLABORATORS, MAX_IMAGES_PER_NOTE
from app.services.people import attach_people
from app.utils.image_storage import UPLOADS_ROUTE, new_image_id  # noqa: F401
from app.utils.jsonutil import as_json
from app.utils.labels import MAX_USER_LABELS, normalize_labels, sort_labels
from app.utils.pagination import build_list_response

N = Note.__table__
C = NoteCollaborator.__table__
U = User.__table__

# Fields owners and collaborators may set. Owner, collaborators and images have their own endpoints.
EDITABLE_FIELDS = {"title", "content", "labels", "pinned", "color", "reminderAt"}
_COLUMN = {"reminderAt": "reminder_at"}
MAX_SUMMARY_LABELS = 100
MAX_SEARCH_WORDS = 8


def collab_ids(note_id_column):
    """Scalar subquery: the collaborator ids of a note, in the order they were added.

    It sits in the select list of a LIMITed query, so PostgreSQL runs it only for the rows of the page.
    """
    return (
        select(func.coalesce(func.array_agg(aggregate_order_by(C.c.user_id, C.c.created_at, C.c.user_id)), text("'{}'::bigint[]")))
        .where(C.c.note_id == note_id_column)
        .scalar_subquery()
        .label("collab_ids")
    )


def pick_editable(data: Mapping) -> dict:
    """Copies only whitelisted fields (as column names) from validated input, normalizing labels."""
    values = {_COLUMN.get(key, key): value for key, value in data.items() if key in EDITABLE_FIELDS}
    if "labels" in values:
        values["labels"] = normalize_labels(values["labels"])
    return values


def search_words(q: str) -> list[str]:
    """Splits a search into distinct words (case-insensitive), in order, at most MAX_SEARCH_WORDS."""
    seen: set[str] = set()
    words = []
    for word in re.split(r"\s+", q):
        if word and word.lower() not in seen:
            seen.add(word.lower())
            words.append(word)
    return words[:MAX_SEARCH_WORDS]


def filter_conditions(*, pinned=None, label=None, q=None, reminder=None) -> list:
    """Builds the optional list filters. They apply inside both access branches and never get an index.

    Every search word must appear in the title or the content, in any order (escaped, case-insensitive).
    """
    conditions = []
    if pinned is not None:
        conditions.append(N.c.pinned.is_(pinned))
    if label:
        conditions.append(literal(label) == any_(N.c.labels))
    if reminder:
        conditions.append(N.c.reminder_at.is_not(None))
    for word in search_words(q) if q else []:
        conditions.append(or_(N.c.title.icontains(word, autoescape=True), N.c.content.icontains(word, autoescape=True)))
    return conditions


def accessible_union(user_id: int, conditions: list, top: int | None = None):
    """Notes the user owns UNION ALL notes shared with them. Each branch starts from its own index.

    A note can never be both (the owner cannot be a collaborator), and the second branch says so,
    so the two branches never overlap. With `top`, each branch is cut to its first `top` rows in id
    order, which that branch's index delivers already sorted (no Sort node): PostgreSQL then merges
    the two ordered streams (Merge Append), the counterpart of MongoDB's SORT_MERGE.
    """
    owned = select(N).where(N.c.owner_id == user_id, *conditions)
    shared = (
        select(N)
        .select_from(C.join(N, N.c.id == C.c.note_id))
        .where(C.c.user_id == user_id, N.c.owner_id != user_id, *conditions)
    )
    if top is not None:
        owned = owned.order_by(N.c.id.desc()).limit(top)
        shared = shared.order_by(C.c.note_id.desc()).limit(top)
    return union_all(owned, shared)


def accessible_clause(user_id: int):
    """WHERE clause for single-note reads and writes: the user owns the note or it is shared with them."""
    return or_(N.c.owner_id == user_id, exists().where(and_(C.c.note_id == N.c.id, C.c.user_id == user_id)))


def page_query(user_id: int, conditions: list, skip: int, limit: int):
    """One page of the user's notes, newest first, with collaborator ids.

    Each branch reads at most `skip + limit` rows from its index, so the work is bounded by the page.
    """
    sub = accessible_union(user_id, conditions, top=skip + limit).subquery("a")
    return select(sub, collab_ids(sub.c.id)).order_by(sub.c.id.desc()).limit(limit).offset(skip)


def count_query(user_id: int, conditions: list):
    """Number of notes the user can see with these filters."""
    return select(func.count()).select_from(accessible_union(user_id, conditions).subquery("a"))


async def list_notes_for(session: AsyncSession, user_id: int, viewer_id: int, *, page: int, limit: int, **filters) -> dict:
    """A page of the notes `user_id` can see, as `viewer_id` sees it. Used by users and by admins."""
    conditions = filter_conditions(**filters)
    rows = (await session.execute(page_query(user_id, conditions, (page - 1) * limit, limit))).mappings().all()
    total = (await session.execute(count_query(user_id, conditions))).scalar_one()
    return build_list_response(await attach_people(session, rows, viewer_id), page=page, limit=limit, total=total)


async def list_notes(session: AsyncSession, user_id: int, query) -> dict:
    """A page of notes the user owns or collaborates on, newest first, optionally filtered."""
    return await list_notes_for(
        session, user_id, user_id,
        page=query.page, limit=query.limit,
        pinned=query.pinned, label=query.label, q=query.q, reminder=query.reminder,
    )


async def _one(session: AsyncSession, statement) -> Mapping | None:
    return (await session.execute(statement)).mappings().first()


async def _people_for(session: AsyncSession, row: Mapping, viewer_id: int) -> dict:
    return (await attach_people(session, [row], viewer_id))[0]


async def find_note(session: AsyncSession, note_id: int, user) -> dict | None:
    """One note the user can see (owner or collaborator; admins may read any note), or None."""
    where = N.c.id == note_id if user.role == "admin" else and_(N.c.id == note_id, accessible_clause(user.id))
    row = await _one(session, select(N, collab_ids(N.c.id)).where(where))
    return await _people_for(session, row, user.id) if row else None


async def create_note(session: AsyncSession, user_id: int, data: Mapping) -> dict:
    """Creates a note owned by the user."""
    values = pick_editable(data)
    row = (await session.execute(insert(N).values(**values, owner_id=user_id).returning(N))).mappings().one()
    return await _people_for(session, {**row, "collab_ids": []}, user_id)


async def update_note(session: AsyncSession, note_id: int, user_id: int, data: Mapping) -> dict | None:
    """Updates a note the user owns or collaborates on (access is part of the query), or None."""
    values = pick_editable(data)
    changed = update(N).where(N.c.id == note_id, accessible_clause(user_id)).values(**values).returning(N).cte("u")
    row = await _one(session, select(changed, collab_ids(changed.c.id)))
    return await _people_for(session, row, user_id) if row else None


async def delete_note(session: AsyncSession, note_id: int, owner_id: int) -> Mapping | None:
    """Deletes a note. Only the owner may; collaborators get None (not found). Returns the deleted row."""
    return await _one(session, delete(N).where(N.c.id == note_id, N.c.owner_id == owner_id).returning(N.c.images))


async def copy_note(session: AsyncSession, note_id: int, user_id: int) -> dict | None:
    """Copies a note the user can see. The copy is theirs, unpinned and not shared; images are not copied."""
    original = await _one(session, select(N).where(N.c.id == note_id, accessible_clause(user_id)))
    if not original:
        return None
    data = {k: original[c] for k, c in (("title", "title"), ("content", "content"), ("labels", "labels"), ("color", "color"), ("reminderAt", "reminder_at"))}
    return await create_note(session, user_id, data)


# --- sidebar summary -------------------------------------------------------------------------

_SUMMARY_SQL = text(
    """
    WITH a AS (
      SELECT labels, reminder_at FROM notes WHERE owner_id = :uid
      UNION ALL
      SELECT n.labels, n.reminder_at FROM note_collaborators c JOIN notes n ON n.id = c.note_id
       WHERE c.user_id = :uid AND n.owner_id <> :uid
    )
    SELECT (SELECT count(*) FROM a) AS total,
           (SELECT count(*) FROM a WHERE reminder_at IS NOT NULL) AS reminders,
           COALESCE((
             SELECT jsonb_agg(jsonb_build_object('name', name, 'count', cnt) ORDER BY name COLLATE "C")
               FROM (SELECT l AS name, count(*) AS cnt FROM a CROSS JOIN LATERAL unnest(labels) AS l
                      GROUP BY l ORDER BY l COLLATE "C" LIMIT :max_labels) x
           ), '[]'::jsonb) AS labels
    """
)


def merge_labels(note_labels: list[dict], user_labels: list[str]) -> list[dict]:
    """Merges labels used on notes (with counts) and labels the user created (count 0 until used).

    A created label is skipped if a note label already has the same name ignoring case.
    """
    known = {label["name"].lower() for label in note_labels}
    created = [{"name": name, "count": 0} for name in user_labels if name.lower() not in known]
    return sort_labels([*note_labels, *created])


async def get_notes_summary(session: AsyncSession, user) -> dict:
    """The sidebar summary: one aggregate on notes, merged with the user's created labels."""
    row = (await session.execute(_SUMMARY_SQL, {"uid": user.id, "max_labels": MAX_SUMMARY_LABELS})).mappings().one()
    return {
        "totalNotes": row["total"],
        "reminders": row["reminders"],
        "labels": merge_labels(as_json(row["labels"]), list(user.labels or [])),
    }


# --- labels ----------------------------------------------------------------------------------

async def create_label(session: AsyncSession, user, name: str) -> dict:
    """Creates a label no note uses yet.

    Raises:
        ApiError: 409 LABEL_EXISTS if it exists (ignoring case); 400 LIMIT_REACHED at 100 labels.
    """
    summary = await get_notes_summary(session, user)
    if any(label["name"].lower() == name.lower() for label in summary["labels"]):
        raise ApiError.conflict("A label with this name already exists", "LABEL_EXISTS")
    if len(user.labels or []) >= MAX_USER_LABELS:
        raise ApiError.bad_request(f"You can create at most {MAX_USER_LABELS} labels", "LIMIT_REACHED")
    user.labels = [*(user.labels or []), name]
    return {"name": name, "count": 0}


def _set_user_labels(user, change) -> None:
    current = list(user.labels or [])
    updated = normalize_labels(change(current))
    if updated != current:
        user.labels = updated


# array_replace keeps the label's position; the inner GROUP BY drops a duplicate when a note already
# had the new name (the two labels merge). One statement per access branch, so each uses its own index.
_RENAME_LABEL_SQL = """
    UPDATE notes SET updated_at = now(), labels = (
      SELECT COALESCE(array_agg(l ORDER BY o), '{{}}')
        FROM (SELECT l, min(o) AS o FROM unnest(array_replace(notes.labels, :src, :dst)) WITH ORDINALITY AS t(l, o)
               GROUP BY l) d
    )
    WHERE {branch} AND :src = ANY(labels)
"""
_OWNED = "owner_id = :uid"
_SHARED = "id IN (SELECT note_id FROM note_collaborators WHERE user_id = :uid)"


async def _count_labelled(session: AsyncSession, user_id: int, label: str) -> int:
    """Notes the user can see that carry the label (one query per access branch)."""
    total = 0
    for branch in (N.c.owner_id == user_id, N.c.id.in_(select(C.c.note_id).where(C.c.user_id == user_id))):
        total += (await session.execute(select(func.count()).select_from(N).where(branch, literal(label) == any_(N.c.labels)))).scalar_one()
    return total


async def rename_label(session: AsyncSession, user, source: str, target: str) -> dict:
    """Renames a label on every note the user can see, and in their created labels.

    If a note already has the new name they merge. Returns `{ found, notesUpdated }`.
    """
    in_user_labels = source in (user.labels or [])
    if in_user_labels:
        _set_user_labels(user, lambda labels: [target if label == source else label for label in labels])
    if source == target:
        return {"found": in_user_labels or await _count_labelled(session, user.id, source) > 0, "notesUpdated": 0}
    updated = 0
    for branch in (_OWNED, _SHARED):
        statement = text(_RENAME_LABEL_SQL.format(branch=branch))
        updated += (await session.execute(statement, {"uid": user.id, "src": source, "dst": target})).rowcount
    return {"found": in_user_labels or updated > 0, "notesUpdated": updated}


async def delete_label(session: AsyncSession, user, name: str) -> dict:
    """Removes a label from every note the user can see and from their created labels (notes are kept)."""
    in_user_labels = name in (user.labels or [])
    if in_user_labels:
        _set_user_labels(user, lambda labels: [label for label in labels if label != name])
    updated = 0
    for branch in (N.c.owner_id == user.id, N.c.id.in_(select(C.c.note_id).where(C.c.user_id == user.id))):
        result = await session.execute(
            update(N).where(branch, literal(name) == any_(N.c.labels)).values(labels=func.array_remove(N.c.labels, name))
        )
        updated += result.rowcount
    return {"found": in_user_labels or updated > 0, "notesUpdated": updated}


# --- collaborators ---------------------------------------------------------------------------

async def add_collaborator(session: AsyncSession, note_id: int, owner_id: int, email: str) -> dict:
    """Shares a note with another registered user, found by email. Owner only.

    Raises:
        ApiError: 404 if the note is not owned or no account uses the email; 400 for self or the limit.
    """
    # FOR UPDATE serializes concurrent shares of one note so the 10-person limit holds.
    note = await _one(session, select(N.c.id, collab_ids(N.c.id)).where(N.c.id == note_id, N.c.owner_id == owner_id).with_for_update())
    if not note:
        raise ApiError.not_found("Note not found")
    person = await _one(session, select(U.c.id).where(U.c.email == email))
    if not person:
        raise ApiError.not_found("No account uses that email", "USER_NOT_FOUND")
    if person["id"] == owner_id:
        raise ApiError.bad_request("You already own this note", "IS_OWNER")
    current = list(note["collab_ids"] or [])
    if len(current) >= MAX_COLLABORATORS and person["id"] not in current:
        raise ApiError.bad_request(f"A note can be shared with at most {MAX_COLLABORATORS} people", "LIMIT_REACHED")
    await session.execute(
        pg_insert(C).values(note_id=note_id, user_id=person["id"]).on_conflict_do_nothing(index_elements=["note_id", "user_id"])
    )
    row = await _one(session, select(N, collab_ids(N.c.id)).where(N.c.id == note_id))
    return await _people_for(session, row, owner_id)


_REMOVE_COLLABORATOR_SQL = text(
    """
    WITH o AS (SELECT id FROM notes WHERE id = :note_id AND owner_id = :actor),
         d AS (DELETE FROM note_collaborators WHERE note_id IN (SELECT id FROM o) AND user_id = :target)
    SELECT count(*) FROM o
    """
)


async def remove_collaborator(session: AsyncSession, note_id: int, actor_id: int, collaborator_id: int) -> bool:
    """Removes a collaborator. The owner may remove anyone; a collaborator may only remove themselves.

    Returns True if the note was found and the actor was allowed.
    """
    if actor_id == collaborator_id:
        result = await session.execute(delete(C).where(C.c.note_id == note_id, C.c.user_id == actor_id))
        return result.rowcount == 1
    params = {"note_id": note_id, "actor": actor_id, "target": collaborator_id}
    return (await session.execute(_REMOVE_COLLABORATOR_SQL, params)).scalar_one() == 1


# --- images ----------------------------------------------------------------------------------

async def _locked_images(session: AsyncSession, note_id: int, user_id: int) -> list | None:
    """The images of a note the user can see, with the row locked for the read-modify-write that follows."""
    row = await _one(session, select(N.c.images).where(N.c.id == note_id, accessible_clause(user_id)).with_for_update(of=N))
    return None if row is None else list(row["images"] or [])


async def _save_images(session: AsyncSession, note_id: int, user_id: int, images: list) -> dict:
    changed = update(N).where(N.c.id == note_id).values(images=images).returning(N).cte("u")
    row = await _one(session, select(changed, collab_ids(changed.c.id)))
    return await _people_for(session, row, user_id)


async def add_image(session: AsyncSession, note_id: int, user_id: int, upload) -> dict:
    """Adds an uploaded image to a note the user can see. `upload` runs only after access and limit checks pass.

    Raises:
        ApiError: 404 if not accessible; 400 LIMIT_REACHED at 5 images.
    """
    images = await _locked_images(session, note_id, user_id)
    if images is None:
        raise ApiError.not_found("Note not found")
    if len(images) >= MAX_IMAGES_PER_NOTE:
        raise ApiError.bad_request(f"A note can have at most {MAX_IMAGES_PER_NOTE} images", "LIMIT_REACHED")
    return await _save_images(session, note_id, user_id, [*images, await upload()])


async def remove_image(session: AsyncSession, note_id: int, user_id: int, image_id: str) -> dict | None:
    """Removes one image. Returns `{ note, removed }`, or None if the note or image is not accessible."""
    images = await _locked_images(session, note_id, user_id)
    removed = next((i for i in images or [] if i["_id"] == image_id), None)
    if removed is None:
        return None
    note = await _save_images(session, note_id, user_id, [i for i in images if i["_id"] != image_id])
    return {"note": note, "removed": removed}


async def replace_image(session: AsyncSession, note_id: int, user_id: int, image_id: str, upload) -> dict:
    """Replaces one image with a new upload, keeping its position (after cropping).

    Raises:
        ApiError: 404 if the note or image is not found or not accessible.
    """
    images = await _locked_images(session, note_id, user_id)
    replaced = next((i for i in images or [] if i["_id"] == image_id), None)
    if replaced is None:
        raise ApiError.not_found("Image not found")
    new = await upload()
    note = await _save_images(session, note_id, user_id, [new if i["_id"] == image_id else i for i in images])
    return {"note": note, "replaced": replaced}
