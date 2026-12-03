"""Runs EXPLAIN (ANALYZE) on every query the API makes and checks the plan.

Each query must use its intended index, with no sequential scan and no in-memory Sort node.

  python -m scripts.explain

It runs inside a transaction that is rolled back. It first loads a realistic volume of throwaway data
(1000 users, 5000 notes, 2000 posts) and runs ANALYZE, so the planner sees real statistics, and it sets
enable_seqscan = off (and enable_bitmapscan = off, except for the GIN query) so the check proves each query
*can* use its index and deliver its order, even where a tiny table would make a sequential scan or a bitmap
scan plus Sort cheaper. Nothing is written permanently. Exits with code 1 if any query fails.
"""
import json
from collections.abc import Callable

from sqlalchemy import any_, func, literal, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core import db
from app.models import Note, NoteCollaborator, Post, User
from app.services import note_service
from app.services.interest_groups import build_interest_groups_sql
from app.services.post_service import USER_POSTS_SQL, feed_query
from scripts._common import run

U, N, C, P = User.__table__, Note.__table__, NoteCollaborator.__table__, Post.__table__
# Notes branches: the collaborators index, plus the owner index or (when the planner finds it cheaper for a
# selective filter) a backward walk of the primary key. Both are ordered index scans, never a sequential scan.
BOTH = ("note_collaborators_user_id_idx", ("notes_owner_id_idx", "pk_notes"))

# User 1 of the volume data ("the busy user") owns 1500 notes, collaborates on 300 and wrote 400 posts, so
# ordered index scans (not a sort of a handful of rows) are what the planner should choose.
FIRST_USER = "(SELECT min(id) FROM users WHERE email LIKE 'explain%')"
VOLUME_SQL = [
    """INSERT INTO users (name, email, password, interests)
       SELECT 'User ' || g, 'explain' || g || '@example.test', 'x',
              ARRAY['interest' || (g % 200), 'interest' || ((g / 7) % 200)]
         FROM generate_series(1, 1000) g""",
    f"""INSERT INTO notes (owner_id, title, content, labels, pinned, reminder_at)
       SELECT CASE WHEN g % 4 = 0 THEN {FIRST_USER} ELSE {FIRST_USER} + 1 + (g % 999) END,
              'Note ' || g, 'index strategy ' || g, ARRAY['Work', 'Label ' || (g % 20)],
              g % 10 = 0, CASE WHEN g % 8 = 0 THEN now() END
         FROM generate_series(1, 6000) g""",
    f"""INSERT INTO note_collaborators (note_id, user_id)
       SELECT id, {FIRST_USER} FROM notes WHERE owner_id <> {FIRST_USER} AND title LIKE 'Note %' ORDER BY id LIMIT 300""",
    f"""INSERT INTO note_collaborators (note_id, user_id)
       SELECT n.id, {FIRST_USER} + 1 + ((n.id + 7) % 999) FROM notes n
        WHERE n.id % 5 = 0 AND n.title LIKE 'Note %' AND n.owner_id <> {FIRST_USER} + 1 + ((n.id + 7) % 999) ON CONFLICT DO NOTHING""",
    f"""INSERT INTO posts (author_id, title, content)
       SELECT CASE WHEN g % 5 = 0 THEN {FIRST_USER} ELSE {FIRST_USER} + 1 + (g % 200) END, 'Post ' || g, 'content'
         FROM generate_series(1, 2000) g""",
    "ANALYZE users, notes, note_collaborators, posts",
]


def compiled(statement) -> str:
    """Renders a Core statement as SQL with literal values, so it can be passed to EXPLAIN."""
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def walk(node: dict, out: dict, in_subplan: bool = False) -> dict:
    """Collects node types and index names from a JSON plan tree.

    A Sort inside a SubPlan orders the handful of rows of one ordered aggregate (e.g. the collaborators of
    one note), not a table scan, so it is recorded as `Sort (aggregate)` and allowed.
    """
    in_subplan = in_subplan or node.get("Parent Relationship") in ("SubPlan", "InitPlan")
    kind = node["Node Type"]
    out["nodes"].append("Sort (aggregate)" if kind == "Sort" and in_subplan else kind)
    if "Index Name" in node:
        out["indexes"].append(node["Index Name"])
    for child in node.get("Plans", []):
        walk(child, out, in_subplan)
    return out


class Check:
    """One query to explain: its SQL builder, the indexes it must use, and plan rules."""

    def __init__(
        self, name: str, sql: Callable[[dict], str], indexes: tuple, *, any_of=False, allow_sort=False, bitmap=False
    ):
        self.name, self.sql, self.indexes = name, sql, indexes
        self.any_of, self.allow_sort, self.bitmap = any_of, allow_sort, bitmap


def checks() -> list[Check]:
    """Every query in the index map. `ctx` holds real ids found in the volume data."""
    uid = lambda c: c["user"]  # noqa: E731
    notes_where = lambda **f: lambda c: compiled(  # noqa: E731
        note_service.page_query(uid(c), note_service.filter_conditions(**f), 0, 10)
    )
    return [
        Check("login / register: user by email", lambda c: compiled(select(U).where(U.c.email == "explain5@example.test")), ("users_email_idx",)),
        Check("auth: user by id", lambda c: compiled(select(U).where(U.c.id == uid(c))), ("pk_users",)),
        Check("notes list (owned + shared, newest first)", notes_where(), BOTH),
        Check("notes list: pinned only", notes_where(pinned=True), BOTH),
        Check("notes list: by label", notes_where(label="Work"), BOTH),
        Check("notes list: search", notes_where(q="index"), BOTH),
        Check("notes list: multi-word search", notes_where(q="index strategy"), BOTH),
        Check("notes list: with reminders", notes_where(reminder=True), BOTH),
        Check("notes list: total (count)", lambda c: compiled(note_service.count_query(uid(c), [])), BOTH),
        Check(
            "note by id, owner or collaborator (get / update)",
            lambda c: compiled(select(N).where(N.c.id == c["note"], note_service.accessible_clause(uid(c)))),
            ("pk_notes",),
        ),
        Check("note by id + owner (delete / share)", lambda c: compiled(select(N).where(N.c.id == c["note"], N.c.owner_id == uid(c))), ("pk_notes", "notes_owner_id_idx"), any_of=True),
        Check(
            "labels: rename / delete, owned notes (bulk update filter)",
            lambda c: compiled(select(N.c.id).where(N.c.owner_id == uid(c), literal("Work") == any_(N.c.labels))),
            (("notes_owner_id_idx", "pk_notes"),),
        ),
        Check(
            "labels: rename / delete, shared notes (bulk update filter)",
            lambda c: compiled(select(N.c.id).where(N.c.id.in_(select(C.c.note_id).where(C.c.user_id == uid(c))), literal("Work") == any_(N.c.labels))),
            ("note_collaborators_user_id_idx",),
        ),
        Check("notes summary (one aggregate)", lambda c: str(note_service._SUMMARY_SQL.text).replace(":uid", str(uid(c))).replace(":max_labels", "100"), BOTH, allow_sort=True),
        Check("admin: users list (newest first)", lambda c: compiled(select(U).order_by(U.c.id.desc()).limit(10)), ("pk_users",)),
        Check("admin: users list without the signed-in admin", lambda c: compiled(select(U).where(U.c.id != uid(c)).order_by(U.c.id.desc()).limit(10)), ("pk_users",)),
        # Approved exception: substring search cannot use an index; it walks the primary key (newest first,
        # no sort) and filters every user.
        Check(
            "admin: user search by name or email (approved full read)",
            lambda c: compiled(select(U).where(U.c.name.icontains("ahmed", autoescape=True) | U.c.email.icontains("ahmed", autoescape=True)).order_by(U.c.id.desc()).limit(10)),
            ("pk_users",),
        ),
        Check("admin: a user's notes as they see them", notes_where(pinned=False), BOTH),
        Check("admin: all notes (newest first)", lambda c: compiled(select(N).order_by(N.c.id.desc()).limit(10)), ("pk_notes",)),
        Check("admin: notes by owner (list, count, delete cascade)", lambda c: compiled(select(N).where(N.c.owner_id == uid(c)).order_by(N.c.id.desc()).limit(10)), (("notes_owner_id_idx", "pk_notes"),)),
        Check("admin: delete cascade, shared notes", lambda c: compiled(select(C).where(C.c.user_id == uid(c))), ("note_collaborators_user_id_idx",)),
        # Without ?interest= every user must be read to build every group, so that variant is a full scan by design.
        # The Sort here orders the groups, not rows of a table.
        Check(
            "admin: users grouped by interest, one interest (Scenario 1)",
            lambda c: build_interest_groups_sql("interest7").replace(":interest", "'interest7'").replace(":skip", "0").replace(":limit", "10"),
            ("users_interests_idx",), allow_sort=True, bitmap=True,
        ),
        Check("posts feed, newest first (+ author join on users id)", lambda c: compiled(feed_query(0, 10)), ("pk_posts", "pk_users")),
        Check("post by id + author (update / delete / images)", lambda c: compiled(select(P).where(P.c.id == c["post"], P.c.author_id == uid(c))), ("pk_posts", "posts_author_id_idx"), any_of=True),
        Check(
            "user's posts: users by id + LATERAL into posts (Scenario 2)",
            lambda c: str(USER_POSTS_SQL.text).replace(":user_id", str(c["poster"])).replace(":skip", "0").replace(":limit", "10"),
            ("pk_users", "posts_author_id_idx"),
        ),
        Check("admin: delete cascade, posts by author", lambda c: compiled(select(P).where(P.c.author_id == uid(c))), ("posts_author_id_idx",)),
    ]


def uses_indexes(used: set[str], check: Check) -> bool:
    """True if the plan used the required indexes. A tuple inside `indexes` means any one of them will do."""
    if check.any_of:
        return bool(used & set(check.indexes))
    return all(used & set(item) if isinstance(item, tuple) else item in used for item in check.indexes)


async def explain(connection: AsyncConnection, sql: str) -> dict:
    """Runs EXPLAIN (ANALYZE, FORMAT JSON) and returns the plan root."""
    raw = (await connection.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + sql))).scalar_one()
    return (json.loads(raw) if isinstance(raw, str) else raw)[0]["Plan"]


async def main() -> int:
    """Runs every check against throwaway volume data and returns 1 if any query fails."""
    ok = True
    async with db.engine.connect() as connection:
        transaction = await connection.begin()
        try:
            for statement in VOLUME_SQL:
                await connection.execute(text(statement))
            await connection.execute(text("SET LOCAL enable_seqscan = off"))
            ctx = {
                "user": (await connection.execute(select(func.min(U.c.id)).where(U.c.email.like("explain%")))).scalar_one(),
            }
            ctx["note"] = (await connection.execute(select(func.max(N.c.id)))).scalar_one()
            ctx["post"] = (await connection.execute(select(func.max(P.c.id)))).scalar_one()
            ctx["poster"] = ctx["user"]
            for check in checks():
                # Bitmap scans are switched off, so a tiny table cannot hide a missing ordered index scan behind
                # "bitmap + sort". GIN supports only bitmap scans, so its check keeps them on.
                await connection.execute(text(f"SET LOCAL enable_bitmapscan = {'on' if check.bitmap else 'off'}"))
                plan = walk(await explain(connection, check.sql(ctx)), {"nodes": [], "indexes": []})
                used = set(plan["indexes"])
                has_index = uses_indexes(used, check)
                bad = [n for n in plan["nodes"] if n == "Seq Scan" or (n == "Sort" and not check.allow_sort)]
                passed = has_index and not bad
                ok &= passed
                print(f"{'PASS' if passed else 'FAIL'}  {check.name}")
                print(f"      indexes: {', '.join(sorted(used)) or '-'}   nodes: {' > '.join(dict.fromkeys(plan['nodes']))}")
                if bad:
                    print(f"      NOT ALLOWED: {', '.join(sorted(set(bad)))}")
        finally:
            await transaction.rollback()
    print("\nOK: every query uses its index." if ok else "\nFAILED: see FAIL lines above.")
    return 0 if ok else 1


if __name__ == "__main__":
    run(main)
