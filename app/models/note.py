"""Note model: a private note with labels, pin, colour, reminder, images and collaborators."""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Identity, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import NOTE_COLORS, Base


class Note(Base):
    """A note owned by one user and optionally shared with up to 10 collaborators."""

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    # Markdown text; rendered safely by the client.
    content: Mapped[str] = mapped_column(String(20000), server_default="")
    labels: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    pinned: Mapped[bool] = mapped_column(Boolean, server_default="false")
    color: Mapped[str] = mapped_column(String(10), server_default="default")
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # [{ _id, url, publicId, width, height }]
    images: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Marks rows written by the seed script, so --clear-fake / --clear-sample-posts remove exactly them.
    fake_seed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("color IN (" + ", ".join(repr(c) for c in NOTE_COLORS) + ")", name="color"),
        # Notes a user owns: filtered by owner, newest first (CLAUDE.md, Hard Rules).
        Index("notes_owner_id_idx", "owner_id", text("id DESC")),
    )


class NoteCollaborator(Base):
    """Join table: a note shared with a user. Holds at most 10 rows per note (enforced by the service)."""

    __tablename__ = "note_collaborators"

    note_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Keeps collaborators in the order they were added.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())

    __table_args__ = (
        # Notes shared with a user: filtered by collaborator, newest first (approved index).
        Index("note_collaborators_user_id_idx", "user_id", text("note_id DESC")),
    )
