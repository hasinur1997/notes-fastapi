"""Scenario 1: users grouped by interest, using exactly ONE statement.

Pagination happens inside the statement (a count plus one page of groups in a single row), so
there is no second query for the total. Nothing else touches the database in this code path.
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.jsonutil import as_json
from app.utils.pagination import build_list_response

# Each group lists at most this many users; `count` is always the full group size, which keeps the
# response small however popular an interest gets.
MAX_USERS_PER_GROUP = 20

_SQL = """
WITH exploded AS (
  SELECT u.id, u.name, u.email, i AS interest
    FROM users u CROSS JOIN LATERAL unnest(u.interests) AS i
   WHERE {where}
), grouped AS (
  SELECT interest,
         count(*) AS count,
         (array_agg(jsonb_build_object('_id', id::text, 'name', name, 'email', email) ORDER BY id))[1:{max_users}] AS users
    FROM exploded
   GROUP BY interest
)
SELECT (SELECT count(*) FROM grouped) AS total,
       COALESCE((
         SELECT jsonb_agg(jsonb_build_object('interest', interest, 'count', count, 'users', to_jsonb(users))
                          ORDER BY count DESC, interest ASC)
           FROM (SELECT * FROM grouped ORDER BY count DESC, interest ASC OFFSET :skip LIMIT :limit) page
       ), '[]'::jsonb) AS data
"""


def build_interest_groups_sql(interest: str | None) -> str:
    """Builds the group-by-interest statement.

    With `interest`, the first condition (`interests @> ARRAY[interest]`) uses the GIN index
    users_interests_idx, so only users who have that interest are read. The second condition
    (`i = interest`, after unnesting) keeps just that interest's group, since those users usually have
    other interests too. Without `interest`, every user must be read to build every group.
    """
    where = "u.interests @> ARRAY[CAST(:interest AS text)] AND i = :interest" if interest else "true"
    return _SQL.format(where=where, max_users=MAX_USERS_PER_GROUP)


async def get_interest_groups(session: AsyncSession, *, page: int, limit: int, interest: str | None = None) -> dict:
    """A page of interest groups, largest first (ties by interest name).

    `total` is the number of groups; each group lists at most MAX_USERS_PER_GROUP users while `count`
    is the full number. One `session.execute` call, nothing else.
    """
    params = {"skip": (page - 1) * limit, "limit": limit}
    if interest:
        params["interest"] = interest
    row = (await session.execute(text(build_interest_groups_sql(interest)), params)).mappings().one()
    return build_list_response(as_json(row["data"]), page=page, limit=limit, total=row["total"])
