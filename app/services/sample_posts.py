"""Sample public posts for `python -m scripts.seed --sample-posts`.

A few sample authors (with interests, so the interest groups have data too) and hand-written posts.
Every row carries the `fake_seed` marker, so `--clear-sample-posts` removes exactly them and nothing real.
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Post, User
from app.utils.security import hash_password

P = Post.__table__
U = User.__table__

# Sample authors. Their passwords are random and never shown, so nobody can sign in as them.
SAMPLE_AUTHORS = [
    {"key": 'ayesha', "name": 'Ayesha Rahman', "email": 'ayesha.sample@example.com', "interests": ['reading', 'travel', 'cooking']},
    {"key": 'tanvir', "name": 'Tanvir Hasan', "email": 'tanvir.sample@example.com', "interests": ['programming', 'postgresql', 'chess']},
    {"key": 'nusrat', "name": 'Nusrat Jahan', "email": 'nusrat.sample@example.com', "interests": ['photography', 'travel', 'reading']},
    {"key": 'rafiq', "name": 'Rafiq Ahmed', "email": 'rafiq.sample@example.com', "interests": ['chess', 'fitness', 'programming']},
]

# Sample posts, oldest first. `hours_ago` spreads them over the last few weeks.
SAMPLE_POSTS = [
    {
        "author": 'tanvir',
        "hours_ago": 520,
        "color": 'sky',
        "title": 'Why I stopped sorting by createdAt',
        "content": 'Every list in my API used to sort by created_at. That needs its own index, or PostgreSQL sorts in memory.\n\n## The fix\n- The id column already grows over time, so sorting by it (descending) gives newest first.\n- A compound index like (author_id, id DESC) serves the filter **and** the sort.\n\nOne index fewer, and no in-memory **Sort** node in EXPLAIN.',
    },
    {
        "author": 'ayesha',
        "hours_ago": 470,
        "color": 'amber',
        "title": 'Three days in Sylhet',
        "content": 'Tea gardens, rain and the clearest water I have ever seen at **Ratargul**.\n\n1. Day one: Jaflong and the stone collectors by the river\n2. Day two: a boat through the swamp forest\n3. Day three: tea tasting at Srimangal (try the seven-layer tea!)\n\nPack a raincoat. Seriously.',
    },
    {
        "author": 'rafiq',
        "hours_ago": 430,
        "color": 'mint',
        "title": 'My 20-minute morning routine',
        "content": 'No gym, no equipment:\n\n- 5 minutes of stretching\n- 3 rounds of 15 squats, 10 push-ups, 30 second plank\n- 5 minutes of walking outside\n\nThe trick is not motivation, it is doing it **before** checking the phone.',
    },
    {
        "author": 'nusrat',
        "hours_ago": 400,
        "color": 'lavender',
        "title": 'Golden hour on the Padma',
        "content": 'I spent an evening on a small boat near Mawa, waiting for the light.\n\nThe best shots came in the *ten minutes after sunset*, not during it. The sky turns pink and the water goes perfectly still.\n\nSettings I used: f/8, ISO 200, a light tripod on the boat edge.',
    },
    {
        "author": 'tanvir',
        "hours_ago": 360,
        "color": 'default',
        "title": 'One statement, no ORM lazy loading',
        "content": "An ORM can run a second query behind your back. For a user's profile with their posts, one statement is enough:\n\n1. Select the user by id\n2. Pick only public fields\n3. A LATERAL join into posts: order, offset, limit\n4. A second LATERAL join with count(*) for the total\n\nOne round trip, and each join uses the (author_id, id DESC) index.",
    },
    {
        "author": 'ayesha',
        "hours_ago": 330,
        "color": 'coral',
        "title": 'Beef bhuna, the slow way',
        "content": "My grandmother's rule: **never rush the onions**.\n\n- Fry sliced onions on low heat until deep brown (25 minutes)\n- Add garlic, ginger, cumin, coriander and chilli; cook until the oil separates\n- Add the beef, then cover and let it cook in its own juices for an hour\n\nServe with plain rice and a squeeze of lime.",
    },
    {
        "author": 'rafiq',
        "hours_ago": 290,
        "color": 'sand',
        "title": 'The London System saved my rating',
        "content": 'I used to lose games in the first ten moves. Then I picked **one** opening and stuck with it.\n\nThe London is not flashy, but:\n- the same setup works against almost everything\n- the plans are easy to remember\n- you reach a solid middle game every time\n\nUp 150 points in two months.',
    },
    {
        "author": 'nusrat',
        "hours_ago": 250,
        "color": 'default',
        "title": 'Books I read this month',
        "content": '- **Deep Work** by Cal Newport: changed how I plan my mornings\n- **The Pragmatic Programmer**: still relevant after twenty years\n- **Padma Nadir Majhi** by Manik Bandopadhyay: a re-read, still heartbreaking\n\nNext up: *Designing Data-Intensive Applications*.',
    },
    {
        "author": 'tanvir',
        "hours_ago": 210,
        "color": 'sky',
        "title": 'Counting the right way',
        "content": 'count(*) on a big table reads an index end to end. Keep it bounded:\n\n- run it in the same request as the page, never in a loop\n- count with the same filter as the list, or the page count lies\n- for huge tables, consider an estimate from the planner statistics\n\nOn a small table it is simply fast.',
    },
    {
        "author": 'ayesha',
        "hours_ago": 170,
        "color": 'mint',
        "title": 'A reading corner for under 3000 taka',
        "content": 'A floor cushion, a clamp lamp with a warm bulb, and a small shelf made from two wooden crates.\n\nThe lamp makes the biggest difference: *warm light, aimed at the page*, not at your eyes.',
    },
    {
        "author": 'rafiq',
        "hours_ago": 140,
        "color": 'default',
        "title": 'Learning to code at 35',
        "content": "Six months ago I wrote my first console.log. Things that helped:\n\n1. Building small tools I actually needed (a chess score tracker)\n2. Reading other people's code on GitHub\n3. Writing notes after every session, even three lines\n\nThings that did not help: watching tutorials without typing along.",
    },
    {
        "author": 'nusrat',
        "hours_ago": 100,
        "color": 'rose',
        "title": 'Street food walk in Old Dhaka',
        "content": 'Start at **Chawkbazar** in the late afternoon:\n\n- shahi jilapi the size of a plate\n- bakarkhani straight from the clay oven\n- lassi at Beauty, of course\n\nGo hungry, bring cash, and wear shoes you do not mind getting dusty.',
    },
    {
        "author": 'tanvir',
        "hours_ago": 60,
        "color": 'lavender',
        "title": 'One statement, grouped and paginated',
        "content": "To show users grouped by interest with pagination, you do not need a second query for the total.\n\nOne SELECT can return both:\n- total: a count over the grouped rows\n- data: one page of groups, as JSON\n\nFilter first with interests @> ARRAY['chess'] so the GIN index does the work.",
    },
    {
        "author": 'ayesha',
        "hours_ago": 30,
        "color": 'amber',
        "title": 'Packing light for a week',
        "content": "Everything fit in a 30 litre backpack:\n\n- 3 shirts, 2 trousers, 1 light jacket\n- a sarong (towel, blanket and beach mat in one)\n- a power bank and one universal charger\n\nRule of thumb: if you are not sure you need it, you don't.",
    },
    {
        "author": 'rafiq',
        "hours_ago": 6,
        "color": 'sand',
        "title": 'Weekend chess meetup',
        "content": 'We are meeting at the **Dhanmondi Lake** café on Saturday at 4 pm. All levels welcome; bring a board if you have one.\n\nBlitz first, then a small rapid tournament. Tea is on me.',
    },
]


async def _ensure_author(session: AsyncSession, author: dict) -> int:
    """Finds or creates one sample author (marked), returning its id."""
    existing = (await session.execute(select(U.c.id).where(U.c.email == author["email"]))).scalar_one_or_none()
    if existing:
        return existing
    return (
        await session.execute(
            insert(U).returning(U.c.id).values(
                name=author["name"], email=author["email"], interests=author["interests"],
                password=await hash_password(secrets.token_hex(24)), fake_seed=True,
            )
        )
    ).scalar_one()


async def seed_sample_posts(session: AsyncSession, now: datetime | None = None) -> dict:
    """Creates the sample authors and their posts, oldest first, so their id order (the feed order) matches their dates.

    Running it again first removes the previous sample posts, so it never duplicates them.
    """
    now = now or datetime.now(timezone.utc)
    ids = {author["key"]: await _ensure_author(session, author) for author in SAMPLE_AUTHORS}
    await clear_sample_posts(session, keep_authors=True)
    # One at a time, in order, so each new id is greater than the previous one.
    for post in SAMPLE_POSTS:
        date = now - timedelta(hours=post["hours_ago"])
        await session.execute(
            insert(P).values(
                author_id=ids[post["author"]], title=post["title"], content=post["content"], color=post["color"],
                created_at=date, updated_at=date, fake_seed=True,
            )
        )
    return {"authors": len(SAMPLE_AUTHORS), "posts": len(SAMPLE_POSTS)}


async def clear_sample_posts(session: AsyncSession, *, keep_authors: bool = False) -> dict:
    """Removes the sample posts (only marked ones) and, unless kept, the marked sample authors."""
    emails = [author["email"] for author in SAMPLE_AUTHORS]
    authors = (await session.execute(select(U.c.id).where(U.c.email.in_(emails), U.c.fake_seed.is_(True)))).scalars().all()
    posts = 0
    # One author at a time, so each delete uses posts_author_id_idx.
    for author_id in authors:
        posts += (await session.execute(delete(P).where(P.c.author_id == author_id, P.c.fake_seed.is_(True)))).rowcount
    if keep_authors or not authors:
        return {"posts": posts, "users": 0}
    users = (await session.execute(delete(U).where(U.c.id.in_(authors)))).rowcount
    return {"posts": posts, "users": users}
