"""Post model: a public post with Markdown text, a colour and images."""
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Identity, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import NOTE_COLORS, Base


class Post(Base):
    """A public post. Anyone can read it; only the author can change it."""

    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    author_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(String(20000), server_default="")
    color: Mapped[str] = mapped_column(String(10), server_default="default")
    images: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Marks rows written by the seed script, so --clear-fake / --clear-sample-posts remove exactly them.
    fake_seed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("color IN (" + ", ".join(repr(c) for c in NOTE_COLORS) + ")", name="color"),
        # A user's posts, newest first: Scenario 2, author-only edits and the delete cascade.
        Index("posts_author_id_idx", "author_id", text("id DESC")),
    )
