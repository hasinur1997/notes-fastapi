# notes-fastapi

REST API for **Notes** (private notes, public posts, sharing, labels, reminders, images and an admin area), written with **Python, FastAPI and PostgreSQL**. It is a port of [`notes-api`](../notes-api) (Node.js, Express, MongoDB) with the same endpoints, request and response shapes, error codes and rules, so the existing [`notes-web`](../notes-web) client works against either backend.

**Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async) + asyncpg, Alembic, Pydantic v2, PyJWT, bcrypt, pytest.

## What is the same, what differs

| Topic | notes-api (Mongo) | notes-fastapi (PostgreSQL) |
|---|---|---|
| Ids | ObjectId strings | `bigint` identity columns, sent as strings under `_id` (so `ORDER BY id DESC` = newest first) |
| JSON | `_id`, camelCase, ISO timestamps | identical |
| Validation | zod `.strict()` | Pydantic models with `extra="forbid"`; errors are `400 VALIDATION_ERROR` |
| Collaborators | `collaborators: [ObjectId]` on the note | `note_collaborators` join table (so shared notes can be read in id order from an index) |
| Scenario 1 (group by interest) | one `User.aggregate()` with `$facet` | one SQL statement: `unnest` + `GROUP BY`, returning the total and one page of groups in a single row |
| Scenario 2 (user's posts) | one pipeline with two `$lookup` | one SQL statement: two `LEFT JOIN LATERAL` into `posts` (a page and a count) |
| Cascade on user delete | several queries | `ON DELETE CASCADE`, in one transaction; files are deleted afterwards |
| Images | embedded array | `jsonb` array on the note / post (image ids are 24-character hex strings) |
| Hosting | cPanel (Passenger) | not set up yet (deployment was intentionally left out) |

## Requirements

- Python 3.12+
- PostgreSQL 14+ (developed on 17)

## Development setup

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

cp .env.example .env        # then set DATABASE_URL and JWT_SECRET (at least 32 characters)
createdb notes_fastapi
alembic upgrade head        # creates the tables and the approved indexes
python -m scripts.seed      # creates the admin from ADMIN_* (idempotent; never promotes an existing user)
uvicorn app.main:app --reload --port 5000
```

> **macOS:** AirPlay Receiver already uses port 5000. Use `--port 5001` and point `NEXT_PUBLIC_API_URL` in `notes-web` at `http://localhost:5001/api`.

Check it: `curl http://localhost:5000/api/health` returns `{"status":"ok","db":"connected","uptime":3}`. Interactive API docs are served at `/docs` outside production.

## Commands

| Command | What it does |
|---|---|
| `uvicorn app.main:app --reload` | Development server |
| `uvicorn app.main:app --host 0.0.0.0 --port $PORT` | Production server (set `NODE_ENV=production`; docs are then disabled) |
| `alembic upgrade head` | Apply migrations (tables, constraints, indexes) |
| `alembic revision --autogenerate -m "msg"` | New migration after a model change (review it, especially indexes) |
| `python -m scripts.seed` | Create the admin from `ADMIN_*` |
| `python -m scripts.seed --fake --email you@x.com [--count 120]` | Add marked test notes (labels, pins, colours, reminders, sharing) |
| `python -m scripts.seed --clear-fake --email you@x.com` | Remove exactly the marked test data |
| `python -m scripts.seed --sample-posts` / `--clear-sample-posts` | Add or remove 4 sample authors and 15 public posts |
| `python -m scripts.sync_indexes` | Print every index and fail if any index is missing or not on the approved list |
| `python -m scripts.explain` | `EXPLAIN (ANALYZE)` on every API query against throwaway volume data; fails on a sequential scan, an unexpected Sort or a missing index |
| `pytest` | Unit tests, plus database tests when `TEST_DATABASE_URL` is set |

## Environment variables

Same names as `notes-api`, except `DATABASE_URL` replaces `MONGO_URI` and `TEST_DATABASE_URL` replaces `TEST_MONGO_URI`. `.env.example` lists them all and `app/config.py` validates them at startup.

| Variable | Required | Default | Description |
|---|---|---|---|
| `DATABASE_URL` | ✅ | | `postgresql://user:pass@host:5432/db` (`postgres://` and `postgresql+asyncpg://` also work) |
| `JWT_SECRET` | ✅ | | At least 32 characters |
| `PORT` | | `5000` | Used by your process manager; `uvicorn --port` takes precedence |
| `NODE_ENV` | | `development` | `development`, `production` or `test` (the name is kept so the same `.env` works for both backends) |
| `JWT_EXPIRES_IN` | | `1d` | `30m`, `12h`, `7d` or seconds |
| `CORS_ORIGIN` | | `http://localhost:3000` | Comma-separated allowed origins |
| `APP_URL` | | `http://localhost:3000` | Web app URL used in password reset emails |
| `ADMIN_NAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD` | for the seed | | First admin account |
| `CLOUDINARY_*` | | | Set all three to store images on Cloudinary; otherwise they go to `UPLOAD_DIR` and are served at `/uploads` |
| `SMTP_*`, `MAIL_FROM` | | | Without `SMTP_HOST`, emails are printed to the console in development |
| `TEST_DATABASE_URL` | | | The database name must contain `test`; its tables are dropped after the run |

## Testing

```bash
createdb notes_fastapi_test
# in .env: TEST_DATABASE_URL=postgresql://you@localhost:5432/notes_fastapi_test
pytest
```

Unit tests need nothing. Integration tests call the real HTTP API (through an ASGI client) against the test database and are skipped when `TEST_DATABASE_URL` is not set. Tests assert, among other things, that Scenario 1 runs one SQL statement (plus authentication) and Scenario 2 exactly one.

## Project structure

```
app/
├── config.py        settings validated at startup
├── main.py          FastAPI app: middleware, routers, /uploads
├── core/            db, deps (auth, roles), errors, handlers, middleware, rate_limit, uploads
├── models/          User, Note, NoteCollaborator, Post  ← columns + Index() only
├── schemas/         Pydantic request models (strict) and shared field rules
├── routers/         one file per resource, mounted under /api (thin)
├── services/        business logic and the SQL for both scenarios
└── utils/           pagination, security (JWT, bcrypt), image storage and sniffing, mailer, serializers
alembic/versions/    migrations
scripts/             seed, sync_indexes, explain
tests/               unit/ (no DB), integration/ (needs TEST_DATABASE_URL)
```

## Database indexes

Only these indexes exist besides the primary keys (approved 2026-12-03 as the PostgreSQL equivalent of the five MongoDB indexes):

| Table | Index | Serves |
|---|---|---|
| `users` | `UNIQUE (email)` | login, registration, duplicate check, sharing by email |
| `users` | `GIN (interests)` | Scenario 1 filter (`interests @> ARRAY[...]`) |
| `notes` | `(owner_id, id DESC)` | a user's notes, newest first |
| `note_collaborators` | `(user_id, note_id DESC)` | notes shared with a user, newest first |
| `posts` | `(author_id, id DESC)` | Scenario 2, author-only edits, delete cascade |

Rules: indexes are declared only with `Index()` in `__table_args__` of the models and created only by Alembic. Every list sorts by `id DESC` (never by `created_at`). Pagination is `page` (from 1) and `limit` (default 10, max 50).

**How "owned or shared" lists stay sort-free.** PostgreSQL will not merge two index scans from a plain `UNION ALL`. Each branch is therefore cut with `ORDER BY id DESC LIMIT skip+limit` (served in order by its own index), and the two ordered streams are merged by a *Merge Append* node, so there is no `Sort` node, and each branch reads at most `skip + limit` index entries.

`python -m scripts.explain` proves this for every query. It sets `enable_seqscan = off` and `enable_bitmapscan = off` (GIN needs bitmap scans, so that one query keeps them), because on small tables the planner would otherwise prefer a sequential scan.

## Security notes

- bcrypt cost 12 (passwords are cut at 72 bytes, as bcrypt does), JWT `HS256` pinned, payload `{ sub, role, tv }`; the role is always re-read from the database; a password change or reset bumps `token_version` and revokes older tokens.
- Password reset: random 32-byte token, only its SHA-256 stored, 30-minute single use, same reply for unknown emails.
- Ownership and access are part of the SQL (`WHERE id = :id AND owner_id = :user`), so missing and not-yours both return 404.
- Every request part is validated with a strict Pydantic model; updates copy an explicit whitelist of fields.
- Security headers like helmet, CORS limited to `CORS_ORIGIN`, 100 kB JSON limit, 5 MB image limit with the real file type checked from its bytes, rate limits on login, register, password reset and uploads (in memory, per process).
- Client address for rate limits is the last `X-Forwarded-For` entry, like `trust proxy = 1` in `notes-api`: run the API behind exactly one reverse proxy.
- Production errors never include stack traces; `/docs` is off in production.
