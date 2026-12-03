"""User model: accounts, credentials, roles and interests.

Indexes are declared only in `__table_args__` with Index(). Never use `unique=True` or
`index=True` on a column (CLAUDE.md, Hard Rules).
"""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Identity, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import NOTES_PAGINATION, NOTES_PER_PAGE, ROLES, Base

_in = lambda values: ", ".join(repr(v) for v in values)  # noqa: E731


class User(Base):
    """A person who can sign in. The password hash never leaves the server."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254))
    password: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(10), server_default="user")
    interests: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    # Labels created in "Edit labels" before any note uses them.
    labels: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    # Profile photo: { url, publicId, width, height } or NULL.
    avatar: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    notes_pagination: Mapped[str] = mapped_column(String(10), server_default="pages")
    notes_per_page: Mapped[int] = mapped_column(Integer, server_default="12")
    # Password reset: only a SHA-256 hash of the emailed token is stored.
    reset_password_token_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    reset_password_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Copied into every JWT as `tv`; a password change increments it, revoking older tokens.
    token_version: Mapped[int] = mapped_column(Integer, server_default="0")
    # Marks rows written by the seed script, so --clear-fake / --clear-sample-posts remove exactly them.
    fake_seed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint(f"role IN ({_in(ROLES)})", name="role"),
        CheckConstraint(f"notes_pagination IN ({_in(NOTES_PAGINATION)})", name="notes_pagination"),
        CheckConstraint(f"notes_per_page IN ({_in(NOTES_PER_PAGE)})", name="notes_per_page"),
        # The only indexes on this table besides the primary key (CLAUDE.md, Hard Rules).
        Index("users_email_idx", "email", unique=True),
        Index("users_interests_idx", "interests", postgresql_using="gin"),
    )
