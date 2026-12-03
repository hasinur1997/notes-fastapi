"""Field types shared by every request schema.

Every request model uses `extra="forbid"` (the zod `.strict()` of notes-api), so unknown fields
are rejected. Custom errors use PydanticCustomError so the message has no "Value error," prefix.
"""
import re
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator
from pydantic_core import PydanticCustomError

MAX_BIGINT = 2**63 - 1
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Strict(BaseModel):
    """Base for request bodies and queries: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


class NeedsOneField(Strict):
    """A PATCH body that must contain at least one field."""

    needs_message: ClassVar[str] = "Provide at least one field to update"

    @model_validator(mode="after")
    def _at_least_one(self):
        if not self.model_fields_set:
            raise PydanticCustomError("empty_update", self.needs_message)
        return self


def _parse_id(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_BIGINT:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value) and 0 < int(value) <= MAX_BIGINT:
        return int(value)
    raise PydanticCustomError("invalid_id", "Invalid id")


# A database id arriving as a string such as "42" (path params, query strings, bodies).
Id = Annotated[int, BeforeValidator(_parse_id)]


def _lower_email(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


def _check_email(value: str) -> str:
    if not _EMAIL_RE.match(value):
        raise PydanticCustomError("invalid_email", "Invalid email")
    return value


# Email: trimmed and lowercased first, then format-checked.
Email = Annotated[str, BeforeValidator(_lower_email), Field(max_length=254), AfterValidator(_check_email)]


def _required(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _non_empty(message: str):
    def check(value: str) -> str:
        if not value:
            raise PydanticCustomError("required", message)
        return value

    return check


# Display name: trimmed, 1-100 characters.
Name = Annotated[str, BeforeValidator(_required), AfterValidator(_non_empty("Name is required")), Field(max_length=100)]
# Title: trimmed, 1-200 characters.
Title = Annotated[str, BeforeValidator(_required), AfterValidator(_non_empty("Title is required")), Field(max_length=200)]
# Markdown body: up to 20,000 characters (may be empty).
Content = Annotated[str, Field(max_length=20000)]
# Password: 8-72 characters (bcrypt only uses the first 72 bytes).
def _check_password(value: str) -> str:
    if len(value) < 8:
        raise PydanticCustomError("password_short", "Password must be at least 8 characters")
    return value


Password = Annotated[str, Field(max_length=72), AfterValidator(_check_password)]
# Interests: up to 20 entries of 1-50 characters. The service normalizes case and duplicates.
Interests = Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]], Field(max_length=20)]


def _bool_query(value: Any) -> bool:
    if value in ("true", "false"):
        return value == "true"
    if isinstance(value, bool):
        return value
    raise PydanticCustomError("invalid_bool", "Must be true or false")


# A "true" / "false" query value as a boolean.
BoolQuery = Annotated[bool, BeforeValidator(_bool_query)]


def _parse_image_id(value: Any) -> str:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{24}", value):
        return value
    raise PydanticCustomError("invalid_id", "Invalid id")


# The 24-character hex id of one image inside a note, post or avatar list.
ImageId = Annotated[str, BeforeValidator(_parse_image_id)]
