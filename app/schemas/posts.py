"""Request schemas for /api/posts and GET /api/users/:id/posts."""
from app.schemas.common import Content, NeedsOneField, Strict, Title
from app.schemas.notes import Color
from app.utils.pagination import PaginationQuery


class ListPostsQuery(PaginationQuery):
    """Query for list endpoints: pagination only."""


class CreatePostBody(Strict):
    """POST /api/posts. The author is always the authenticated user."""

    title: Title
    content: Content = None
    color: Color = None


class UpdatePostBody(NeedsOneField):
    """PATCH /api/posts/:id. At least one field is required."""

    title: Title = None
    content: Content = None
    color: Color = None
