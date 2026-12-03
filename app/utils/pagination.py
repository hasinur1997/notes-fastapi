"""Pagination helpers shared by every list endpoint."""
import math
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_LIMIT = 10
MAX_LIMIT = 50


class PaginationQuery(BaseModel):
    """`?page=&limit=`. Subclass it to add filters; unknown query fields are rejected."""

    model_config = ConfigDict(extra="forbid")

    page: Annotated[int, Field(ge=1)] = 1
    limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT

    @property
    def skip(self) -> int:
        """Rows to skip for the requested page."""
        return (self.page - 1) * self.limit


def build_list_response(data: list, *, page: int, limit: int, total: int) -> dict:
    """Builds the standard list body `{ data, meta: { page, limit, total, totalPages } }`."""
    return {"data": data, "meta": {"page": page, "limit": limit, "total": total, "totalPages": math.ceil(total / limit)}}
