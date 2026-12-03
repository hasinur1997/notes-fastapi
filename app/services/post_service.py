"""Posts business logic. Posts are public: anyone can read them, only the author can change them.

Author-only actions put `id` and `author_id` in the query, so a post that is missing and one that
belongs to someone else look the same (404).
"""
from collections.abc import Mapping

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.models import Post, User
from app.models.base import MAX_IMAGES_PER_NOTE
from app.utils.jsonutil import as_json
from app.utils.pagination import build_list_response
from app.utils.serializers import author_json, post_json
from app.utils.time import iso

P = Post.__table__
U = User.__table__
EDITABLE_FIELDS = ("title", "content", "color")
MAX_IMAGES_PER_POST = MAX_IMAGES_PER_NOTE
POST_NOT_FOUND = "Post not found"


def pick_editable(data: Mapping) -> dict:
    """Copies only whitelisted fields that are present in `data`."""
    return {key: data[key] for key in EDITABLE_FIELDS if key in data}


def feed_query(skip: int, limit: int):
    """The public feed: newest first by id (primary key index, no sort), one page, authors joined."""
    return (
        select(P, U.c.id.label("author_user_id"), U.c.name.label("author_name"), U.c.avatar.label("author_avatar"))
        .select_from(P.outerjoin(U, U.c.id == P.c.author_id))
        .order_by(P.c.id.desc())
        .limit(limit)
        .offset(skip)
    )


def _author_from_joined(row: Mapping) -> dict:
    if row["author_user_id"] is None:
        return author_json(None)
    return author_json({"id": row["author_user_id"], "name": row["author_name"], "avatar": row["author_avatar"]})


async def list_posts(session: AsyncSession, page: int, limit: int) -> dict:
    """The public feed: every post, newest first, with its author."""
    rows = (await session.execute(feed_query((page - 1) * limit, limit))).mappings().all()
    total = (await session.execute(select(func.count()).select_from(P))).scalar_one()
    return build_list_response([post_json(r, _author_from_joined(r)) for r in rows], page=page, limit=limit, total=total)


async def get_post(session: AsyncSession, post_id: int) -> dict:
    """One post with its author, in one query.

    Raises:
        ApiError: 404 if there is no such post.
    """
    query = (
        select(P, U.c.id.label("author_user_id"), U.c.name.label("author_name"), U.c.avatar.label("author_avatar"))
        .select_from(P.outerjoin(U, U.c.id == P.c.author_id))
        .where(P.c.id == post_id)
    )
    row = (await session.execute(query)).mappings().first()
    if not row:
        raise ApiError.not_found(POST_NOT_FOUND)
    return post_json(row, _author_from_joined(row))


# Scenario 2: ONE statement on users. Two LATERAL joins into posts play the part of the two $lookup
# stages: one page of posts (newest first) and their count. Both use posts_author_id_idx, which also
# gives the order (no in-memory sort). Only public user fields are selected; email is private.
USER_POSTS_SQL = text(
    """
    SELECT u.id, u.name, u.interests, u.avatar, u.created_at, pc.total, COALESCE(p.posts, '[]'::jsonb) AS posts
      FROM users u
      LEFT JOIN LATERAL (
        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id DESC) AS posts
          FROM (SELECT id, title, content, color, images, created_at, updated_at
                  FROM posts WHERE author_id = u.id ORDER BY id DESC OFFSET :skip LIMIT :limit) x
      ) p ON true
      LEFT JOIN LATERAL (SELECT count(*) AS total FROM posts WHERE author_id = u.id) pc ON true
     WHERE u.id = :user_id
    """
)


def _post_from_json(item: dict) -> dict:
    """Shapes a post produced by `to_jsonb` (snake_case, ISO timestamps) into the API shape."""
    return {
        "_id": str(item["id"]),
        "title": item["title"],
        "content": item["content"] or "",
        "color": item["color"] or "default",
        "images": [{"_id": i["_id"], "url": i["url"], "width": i["width"], "height": i["height"]} for i in item["images"] or []],
        "createdAt": _json_ts(item["created_at"]),
        "updatedAt": _json_ts(item["updated_at"]),
    }


def _json_ts(value: str) -> str:
    from datetime import datetime

    return iso(datetime.fromisoformat(value))


async def list_user_posts(session: AsyncSession, user_id: int, page: int, limit: int) -> dict:
    """Scenario 2: one user's public profile and a page of their posts, in ONE statement.

    Raises:
        ApiError: 404 if there is no such user.
    """
    params = {"user_id": user_id, "skip": (page - 1) * limit, "limit": limit}
    row = (await session.execute(USER_POSTS_SQL, params)).mappings().first()
    if not row:
        raise ApiError.not_found("User not found")
    author = author_json(row)
    posts = [{**_post_from_json(p), "author": author} for p in as_json(row["posts"])]
    return {
        "user": {**author, "interests": list(row["interests"] or []), "createdAt": iso(row["created_at"])},
        **build_list_response(posts, page=page, limit=limit, total=row["total"]),
    }


async def create_post(session: AsyncSession, user, data: Mapping) -> dict:
    """Creates a post by the user."""
    row = (await session.execute(insert(P).values(**pick_editable(data), author_id=user.id).returning(P))).mappings().one()
    return post_json(row, author_json({"id": user.id, "name": user.name, "avatar": user.avatar}))


def _author(user) -> dict:
    return author_json({"id": user.id, "name": user.name, "avatar": user.avatar})


async def update_post(session: AsyncSession, post_id: int, user, data: Mapping) -> dict:
    """Updates the user's own post.

    Raises:
        ApiError: 404 if missing or not the user's.
    """
    result = await session.execute(
        update(P).where(P.c.id == post_id, P.c.author_id == user.id).values(**pick_editable(data)).returning(P)
    )
    row = result.mappings().first()
    if not row:
        raise ApiError.not_found(POST_NOT_FOUND)
    return post_json(row, _author(user))


async def delete_post(session: AsyncSession, post_id: int, user) -> Mapping:
    """Deletes the user's own post and returns it (so its images can be removed).

    Raises:
        ApiError: 404 if missing or not the user's.
    """
    row = (await session.execute(delete(P).where(P.c.id == post_id, P.c.author_id == user.id).returning(P.c.images))).mappings().first()
    if not row:
        raise ApiError.not_found(POST_NOT_FOUND)
    return row


async def _locked_images(session: AsyncSession, post_id: int, user_id: int) -> list | None:
    row = (
        await session.execute(select(P.c.images).where(P.c.id == post_id, P.c.author_id == user_id).with_for_update())
    ).mappings().first()
    return None if row is None else list(row["images"] or [])


async def _save_images(session: AsyncSession, post_id: int, user, images: list) -> dict:
    row = (await session.execute(update(P).where(P.c.id == post_id).values(images=images).returning(P))).mappings().one()
    return post_json(row, _author(user))


async def add_image(session: AsyncSession, post_id: int, user, upload) -> dict:
    """Adds an uploaded image to the user's own post. `upload` runs only after access and limit checks pass.

    Raises:
        ApiError: 404 if missing or not the user's; 400 LIMIT_REACHED at 5 images.
    """
    images = await _locked_images(session, post_id, user.id)
    if images is None:
        raise ApiError.not_found(POST_NOT_FOUND)
    if len(images) >= MAX_IMAGES_PER_POST:
        raise ApiError.bad_request(f"A post can have at most {MAX_IMAGES_PER_POST} images", "LIMIT_REACHED")
    return await _save_images(session, post_id, user, [*images, await upload()])


async def remove_image(session: AsyncSession, post_id: int, user, image_id: str) -> dict:
    """Removes one image from the user's own post. Returns `{ post, removed }`.

    Raises:
        ApiError: 404 if the post or image is missing or not the user's.
    """
    images = await _locked_images(session, post_id, user.id)
    removed = next((i for i in images or [] if i["_id"] == image_id), None)
    if removed is None:
        raise ApiError.not_found("Image not found")
    return {"post": await _save_images(session, post_id, user, [i for i in images if i["_id"] != image_id]), "removed": removed}


async def replace_image(session: AsyncSession, post_id: int, user, image_id: str, upload) -> dict:
    """Replaces one image of the user's own post, keeping its position (after cropping).

    Raises:
        ApiError: 404 if the post or image is missing or not the user's.
    """
    images = await _locked_images(session, post_id, user.id)
    replaced = next((i for i in images or [] if i["_id"] == image_id), None)
    if replaced is None:
        raise ApiError.not_found("Image not found")
    new = await upload()
    post = await _save_images(session, post_id, user, [new if i["_id"] == image_id else i for i in images])
    return {"post": post, "replaced": replaced}
