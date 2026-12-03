"""Checks that the database has exactly the allowed indexes, prints every index, and fails otherwise.

  python -m scripts.sync_indexes

Indexes are created only by Alembic migrations, which take them from `Index()` in the models.
This script never creates or drops anything: it reports missing and unexpected indexes, so a
mismatch is a decision for the developer (run `alembic upgrade head`, or fix the migration).
"""
from sqlalchemy import text

from app.core import db
from scripts._common import run

# Allowed indexes per table (CLAUDE.md, Hard Rules): the primary keys plus the approved custom ones.
ALLOWED = {
    "users": {
        "pk_users": "UNIQUE (id)",
        "users_email_idx": "UNIQUE (email)",
        "users_interests_idx": "GIN (interests)",
    },
    "notes": {"pk_notes": "UNIQUE (id)", "notes_owner_id_idx": "(owner_id, id DESC)"},
    "note_collaborators": {
        "pk_note_collaborators": "UNIQUE (note_id, user_id)",
        "note_collaborators_user_id_idx": "(user_id, note_id DESC)",
    },
    "posts": {"pk_posts": "UNIQUE (id)", "posts_author_id_idx": "(author_id, id DESC)"},
}
IGNORED_TABLES = {"alembic_version"}

_SQL = text(
    "SELECT tablename, indexname, indexdef FROM pg_indexes "
    "WHERE schemaname = current_schema() ORDER BY tablename, indexname"
)


def describe(indexdef: str) -> str:
    """Shortens a CREATE INDEX statement to `[UNIQUE] [METHOD] (columns)`."""
    columns = indexdef[indexdef.index("(") :]
    prefix = "UNIQUE " if "UNIQUE" in indexdef.split(" ON ")[0] else ""
    method = indexdef.split(" USING ")[1].split(" ")[0] if " USING " in indexdef else "btree"
    return f"{prefix}{method.upper() + ' ' if method != 'btree' else ''}{columns}"


async def main() -> int:
    """Prints the indexes of every table and returns 1 if any is missing or not allowed."""
    async with db.engine.connect() as connection:
        rows = (await connection.execute(_SQL)).all()
    found: dict[str, dict[str, str]] = {}
    for table, name, definition in rows:
        if table not in IGNORED_TABLES:
            found.setdefault(table, {})[name] = describe(definition)

    ok = True
    for table in ALLOWED:
        print(f"\n{table}")
        for name, shape in sorted(found.get(table, {}).items()):
            print(f"  {name:34} {shape}")
        unexpected = sorted(set(found.get(table, {})) - set(ALLOWED[table]))
        missing = sorted(set(ALLOWED[table]) - set(found.get(table, {})))
        wrong = [n for n, s in found.get(table, {}).items() if n in ALLOWED[table] and ALLOWED[table][n] != s]
        if unexpected:
            ok = False
            print(f"  NOT ALLOWED: {', '.join(unexpected)}")
        if missing:
            ok = False
            print(f"  MISSING: {', '.join(missing)} (run: alembic upgrade head)")
        if wrong:
            ok = False
            print(f"  WRONG DEFINITION: {', '.join(wrong)}")
    extra_tables = sorted(set(found) - set(ALLOWED))
    if extra_tables:
        ok = False
        print(f"\nNOT ALLOWED: indexes on unknown tables: {', '.join(extra_tables)}")
    print("\nOK: only the primary keys and the allowed indexes exist." if ok else "\nFAILED: index mismatch.")
    return 0 if ok else 1


if __name__ == "__main__":
    run(main)
