"""Request schemas for /api/notes."""
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BeforeValidator, Field, StrictBool
from pydantic_core import PydanticCustomError

from app.models.base import MAX_LABEL_LENGTH, MAX_LABELS_PER_NOTE, NOTE_COLORS
from app.schemas.common import BoolQuery, Content, Email, NeedsOneField, Strict, Title
from app.utils.pagination import PaginationQuery

MAX_REMINDER = timedelta(days=5 * 365)


def _strip(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _label_required(value: str) -> str:
    if not value:
        raise PydanticCustomError("required", "Label is required")
    return value


# One label: trimmed, 1-30 characters.
Label = Annotated[str, BeforeValidator(_strip), AfterValidator(_label_required), Field(max_length=MAX_LABEL_LENGTH)]
# A label taken from a URL path.
LabelName = Label
# Labels on a note: up to 10. The service trims and removes duplicates.
Labels = Annotated[list[Label], Field(max_length=MAX_LABELS_PER_NOTE)]
Color = Literal[NOTE_COLORS]  # type: ignore[valid-type]


def _reminder(value: Any) -> Any:
    if value is None:
        return None
    if not isinstance(value, str):
        raise PydanticCustomError("invalid_date", "Invalid ISO 8601 date")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise PydanticCustomError("invalid_date", "Invalid ISO 8601 date") from None
    if parsed.tzinfo is None:
        raise PydanticCustomError("invalid_date", "Invalid ISO 8601 date")
    if parsed - datetime.now(timezone.utc) >= MAX_REMINDER:
        raise PydanticCustomError("too_far", "Reminder is too far in the future")
    return parsed


# Reminder time as an ISO 8601 string with an offset, or null to clear it.
Reminder = Annotated[datetime | None, BeforeValidator(_reminder)]


class ListNotesQuery(PaginationQuery):
    """GET /api/notes: pagination plus optional pinned, label and search filters."""

    pinned: BoolQuery = None
    label: Label = None
    q: Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=100)] = None
    reminder: BoolQuery = None


class CreateNoteBody(Strict):
    """POST /api/notes. The owner is always the authenticated user."""

    title: Title
    content: Content = None
    labels: Labels = None
    pinned: StrictBool = None
    color: Color = None
    reminderAt: Reminder = None


class UpdateNoteBody(NeedsOneField):
    """PATCH /api/notes/:id. At least one field is required."""

    title: Title = None
    content: Content = None
    labels: Labels = None
    pinned: StrictBool = None
    color: Color = None
    reminderAt: Reminder = None


class NameBody(Strict):
    """Body for POST /api/notes/labels and PATCH /api/notes/labels/:name."""

    name: Label


class AddCollaboratorBody(Strict):
    """POST /api/notes/:id/collaborators."""

    email: Email
