"""Request schemas for /api/users."""
from typing import ClassVar, Literal

from pydantic import StrictInt, field_validator
from pydantic_core import PydanticCustomError

from app.models.base import NOTES_PER_PAGE
from app.schemas.common import Interests, Name, NeedsOneField


class UpdateMeBody(NeedsOneField):
    """PATCH /api/users/me. Only name and interests; email, role and password are rejected."""

    needs_message: ClassVar[str] = "Provide a name or interests to update"
    name: Name = None
    interests: Interests = None


class UpdateSettingsBody(NeedsOneField):
    """PATCH /api/users/me/settings. Any subset of the known settings."""

    needs_message: ClassVar[str] = "Provide at least one setting to update"
    notesPagination: Literal["pages", "infinite"] = None
    notesPerPage: StrictInt = None

    @field_validator("notesPerPage")
    @classmethod
    def _allowed(cls, value):
        if value is not None and value not in NOTES_PER_PAGE:
            raise PydanticCustomError("per_page", f"Notes per page must be one of {', '.join(map(str, NOTES_PER_PAGE))}")
        return value
