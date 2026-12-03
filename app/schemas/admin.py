"""Request schemas for /api/admin."""
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field

from app.schemas.common import BoolQuery, Email, Id, Interests, Name, NeedsOneField, Password, Strict
from app.utils.pagination import PaginationQuery

Role = Literal["user", "admin"]


def _strip(value):
    return value.strip() if isinstance(value, str) else value


def _strip_lower(value):
    return value.strip().lower() if isinstance(value, str) else value


class ListUsersQuery(PaginationQuery):
    """GET /api/admin/users: optional `q` (name or email contains) and `excludeSelf`."""

    q: Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=100)] = None
    excludeSelf: BoolQuery = None


class InterestGroupsQuery(PaginationQuery):
    """GET /api/admin/users/grouped-by-interest. The interest is trimmed and lowercased like stored ones."""

    interest: Annotated[str, BeforeValidator(_strip_lower), Field(min_length=1, max_length=50)] = None


class UserNotesQuery(PaginationQuery):
    """GET /api/admin/users/:id/notes: optionally pinned only / unpinned only."""

    pinned: BoolQuery = None


class CreateUserBody(Strict):
    """POST /api/admin/users: create an account with any role."""

    name: Name
    email: Email
    password: Password
    role: Role = "user"
    interests: Interests = None


class UpdateUserBody(NeedsOneField):
    """PATCH /api/admin/users/:id: any of name, email, role, interests, password."""

    name: Name = None
    email: Email = None
    role: Role = None
    interests: Interests = None
    password: Password = None


class ListAllNotesQuery(PaginationQuery):
    """GET /api/admin/notes: every note, optionally one owner's."""

    owner: Id = None
