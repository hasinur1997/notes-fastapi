"""Turns database rows into the JSON shapes notes-web expects (`_id`, camelCase, ISO timestamps)."""
from collections.abc import Mapping
from typing import Any

from app.utils.time import iso


def public_avatar(avatar: Mapping | None) -> dict | None:
    """The public part of a profile photo: never its storage id."""
    if not avatar:
        return None
    return {"url": avatar.get("url"), "width": avatar.get("width"), "height": avatar.get("height")}


def user_json(user: Any) -> dict:
    """Full user as returned to the account owner or an admin (never the password or reset secrets)."""
    return {
        "_id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "interests": list(user.interests or []),
        "labels": list(user.labels or []),
        "avatar": public_avatar(user.avatar),
        "settings": {"notesPagination": user.notes_pagination, "notesPerPage": user.notes_per_page},
        "createdAt": iso(user.created_at),
        "updatedAt": iso(user.updated_at),
    }


def admin_user_json(row: Mapping) -> dict:
    """A user row as the admin list sees it."""
    return {
        "_id": str(row["id"]),
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "interests": list(row["interests"] or []),
        "avatar": public_avatar(row["avatar"]),
        "createdAt": iso(row["created_at"]),
        "updatedAt": iso(row["updated_at"]),
    }


def person_json(row: Mapping | None, fallback_id: int | None = None) -> dict:
    """The public face of a person on a note: name, email and photo. Deleted accounts show as unknown."""
    if row is None:
        return {"_id": str(fallback_id), "name": "Unknown user", "email": "", "avatar": None}
    return {"_id": str(row["id"]), "name": row["name"], "email": row["email"], "avatar": public_avatar(row["avatar"])}


def author_json(row: Mapping | None) -> dict:
    """The public face of a post author: name and photo only (no email)."""
    if row is None:
        return {"_id": None, "name": "Unknown user", "avatar": None}
    return {"_id": str(row["id"]), "name": row["name"], "avatar": public_avatar(row["avatar"])}


def note_json(row: Mapping, owner: dict, collaborators: list[dict], is_owner: bool) -> dict:
    """A note with its people attached."""
    return {
        "_id": str(row["id"]),
        "owner": owner,
        "title": row["title"],
        "content": row["content"] or "",
        "labels": list(row["labels"] or []),
        "pinned": bool(row["pinned"]),
        "color": row["color"] or "default",
        "reminderAt": iso(row["reminder_at"]),
        "collaborators": collaborators,
        "images": list(row["images"] or []),
        "createdAt": iso(row["created_at"]),
        "updatedAt": iso(row["updated_at"]),
        "isOwner": is_owner,
    }


def public_images(images: list | None) -> list[dict]:
    """Removes the storage id from each image (only the URL and size are public)."""
    return [{"_id": i["_id"], "url": i["url"], "width": i["width"], "height": i["height"]} for i in images or []]


def post_json(row: Mapping, author: dict) -> dict:
    """A public post with its author attached."""
    return {
        "_id": str(row["id"]),
        "title": row["title"],
        "content": row["content"] or "",
        "color": row["color"] or "default",
        "images": public_images(row["images"]),
        "author": author,
        "createdAt": iso(row["created_at"]),
        "updatedAt": iso(row["updated_at"]),
    }
