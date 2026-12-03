"""Label and interest normalization shared by notes and users."""
import re
from functools import cmp_to_key

from app.models.base import MAX_LABEL_LENGTH, MAX_LABELS_PER_NOTE, MAX_USER_LABELS  # noqa: F401  (re-exported)


def normalize_labels(values: list | None) -> list[str]:
    """Trims labels, collapses inner whitespace, drops empties and case-insensitive duplicates.

    The first spelling wins and the original order is kept. Applied on every write path.
    """
    seen: set[str] = set()
    labels: list[str] = []
    for value in values or []:
        label = re.sub(r"\s+", " ", str(value).strip())
        key = label.lower()
        if not label or key in seen:
            continue
        seen.add(key)
        labels.append(label)
    return labels


def normalize_interests(values: list | None) -> list[str]:
    """Trims and lowercases interests, dropping empties and duplicates (original order kept)."""
    cleaned = (str(v).strip().lower() for v in values or [])
    return list(dict.fromkeys(v for v in cleaned if v))


def _fold(text: str) -> tuple[str, str]:
    return (text.casefold(), text)


def compare_labels(a: str, b: str) -> int:
    """Case-insensitive comparison for sorting label names ("bedIQ" before "JavaScript")."""
    (fa, _), (fb, _) = _fold(a), _fold(b)
    return (fa > fb) - (fa < fb)


def sort_labels(labels: list[dict]) -> list[dict]:
    """Sorts `{ name, count }` labels by name, ignoring case."""
    return sorted(labels, key=cmp_to_key(lambda x, y: compare_labels(x["name"], y["name"])))
