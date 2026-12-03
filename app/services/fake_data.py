"""Realistic test data for `python -m scripts.seed --fake`.

Pure functions with a seeded random generator, so the same seed always produces the same notes.
"""
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from app.models.base import NOTE_COLORS

DAY = timedelta(days=1)


def create_random(seed: int) -> Callable[[], float]:
    """Small deterministic random generator (mulberry32). Returns a function yielding floats in [0, 1)."""
    state = seed & 0xFFFFFFFF

    def imul(a: int, b: int) -> int:
        return (a * b) & 0xFFFFFFFF

    def random() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = imul(t ^ (t >> 15), t | 1)
        t ^= (t + imul(t ^ (t >> 7), t | 61)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

    return random


def _pick(random, items):
    return items[int(random() * len(items))]


def _pick_many(random, items, count):
    pool = list(items)
    chosen = []
    while len(chosen) < count and pool:
        chosen.append(pool.pop(int(random() * len(pool))))
    return chosen


# 40 labels, enough to make the sidebar list overflow.
FAKE_LABELS = [
    "Work", "Personal", "Ideas", "Reading", "Interview prep", "JavaScript", "TypeScript", "NodeJS", "React", "Next.js",
    "PostgreSQL", "Python", "Laravel", "DevOps", "Design", "Travel", "Recipes", "Fitness", "Finance", "Shopping",
    "Family", "Health", "Books", "Movies", "Music", "Learning", "Meetings", "Projects", "Side hustle", "Home",
    "Garden", "Car", "Taxes", "Gifts", "Birthdays", "Quotes", "Journal", "Goals", "Habits", "Someday",
]

TOPICS = [
    ("Sprint planning", ["Groom the backlog", "Estimate the auth stories", "Agree on the release date", "Assign reviewers"]),
    ("Grocery list", ["Rice", "Lentils", "Mustard oil", "Eggs", "Green chillies", "Tea", "Onions"]),
    ("Index strategy", ["users: email (unique), interests (GIN)", "notes: owner + id", "note_collaborators: user + note", "Nothing else"]),
    ("Book notes", ["Designing Data-Intensive Applications", "The Pragmatic Programmer", "Clean Architecture", "Deep Work"]),
    ("Trip to Cox’s Bazar", ["Book the bus tickets", "Reserve a hotel near the beach", "Pack sunscreen", "Charge the camera"]),
    ("Weekly review", ["What went well", "What to improve", "Top three goals for next week"]),
    ("Recipe: chicken curry", ["Marinate the chicken", "Fry onions until golden", "Add spices and tomatoes", "Simmer for 30 minutes"]),
    ("Workout plan", ["Monday: push", "Wednesday: pull", "Friday: legs", "Daily: 20 minute walk"]),
    ("Interview questions", ["Explain the event loop", "How does a LATERAL join work?", "Design a rate limiter", "Trade-offs of indexes"]),
    ("Side project ideas", ["Shared expense tracker", "Habit streak app", "Recipe scaler", "Reading list with reminders"]),
    ("Meeting notes", ["Decisions", "Action items", "Open questions", "Next meeting on Thursday"]),
    ("Budget", ["Rent", "Utilities", "Groceries", "Savings", "Fun money"]),
    ("Learning plan", ["Finish the PostgreSQL course", "Build one small project", "Write a blog post about it"]),
    ("Gift ideas", ["Headphones", "A good notebook", "Cooking class", "Plant for the balcony"]),
    ("Release checklist", ["Run the tests", "Run the explain script", "Tag the release", "Deploy the API and the web app"]),
]

SENTENCES = [
    "Ship simple and explain every decision clearly.",
    "Remember to back up the laptop before the update.",
    "Call the bank about the card on Monday morning.",
    "Index the filter first, then the sort order.",
    "Keep the scope small and finish what you start.",
    "Share live URLs and demo accounts before the call.",
    "Water the plants and clean the desk this weekend.",
    "Pagination belongs inside the query, with one statement for the page and the total.",
]


def _build_content(random, items) -> str:
    style = int(random() * 5)
    chosen = _pick_many(random, items, 2 + int(random() * (len(items) - 1)))
    if style == 0:
        return "\n".join(f"- {item}" for item in chosen)
    if style == 1:
        return "\n".join(f"{i + 1}. {item}" for i, item in enumerate(chosen))
    if style == 2:
        bullets = "\n".join(f"- {item}" for item in chosen)
        return f"## Plan\n{bullets}\n\n**Note:** {_pick(random, SENTENCES)}"
    if style == 3:
        return f"{_pick(random, SENTENCES)} _{_pick(random, SENTENCES)}_"
    return ""


def build_fake_notes(
    *, count: int, seed: int = 42, now: datetime | None = None, share_every: int = 0, shared: bool = False
) -> list[dict]:
    """Builds fake note fields (title, content, labels, pinned, color, reminder_at, timestamps, share flag).

    Every `share_every`-th note gets `"share": True`; the seed script then adds the collaborators.
    With `shared`, every note is shared.
    """
    now = now or datetime.now(timezone.utc)
    random = create_random(seed)
    notes = []
    for i in range(count):
        topic, items = _pick(random, TOPICS)
        updated = now - timedelta(milliseconds=int(random() * 60 * DAY.total_seconds() * 1000))
        has_reminder = random() < 0.12
        title = f"{topic} #{i + 1}"
        content = _build_content(random, items)
        labels = [FAKE_LABELS[i % len(FAKE_LABELS)], *_pick_many(random, FAKE_LABELS, int(random() * 3))]
        pinned = random() < 0.08
        color = _pick(random, NOTE_COLORS) if random() < 0.35 else "default"
        reminder = None
        if has_reminder:
            sign = -1 if random() < 0.25 else 1
            reminder = now + sign * (int(random() * 10) + 1) * DAY
        notes.append({
            "title": title, "content": content, "labels": labels, "pinned": pinned, "color": color,
            "reminder_at": reminder, "created_at": updated, "updated_at": updated,
            "share": shared or bool(share_every and (i + 1) % share_every == 0),
        })
    return notes
