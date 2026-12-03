"""Declarative base and shared constants."""
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Explicit names keep constraint names predictable in migrations and error messages.
NAMING = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    """Base class of every model."""

    metadata = MetaData(naming_convention=NAMING)


NOTE_COLORS = ("default", "amber", "coral", "rose", "lavender", "sky", "mint", "sand")
ROLES = ("user", "admin")
NOTES_PAGINATION = ("pages", "infinite")
NOTES_PER_PAGE = (12, 24, 48)
MAX_COLLABORATORS = 10
MAX_IMAGES_PER_NOTE = 5
MAX_LABELS_PER_NOTE = 10
MAX_LABEL_LENGTH = 30
MAX_USER_LABELS = 100
