"""JSON helpers."""
import json
from typing import Any


def as_json(value: Any) -> Any:
    """Returns parsed JSON. Raw `text()` results arrive from asyncpg as strings, typed columns as objects."""
    return json.loads(value) if isinstance(value, (str, bytes)) else value
