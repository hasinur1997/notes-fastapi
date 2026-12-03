# Notes API (FastAPI)

A production-minded REST API for **Notes**: private notes, public posts, sharing, labels, reminders, image uploads and an admin area. Built with **FastAPI**, **PostgreSQL** and **JWT** authentication with role-based access control.

This is the Python port of [`notes-api`](https://github.com/hasinur1997/notes-api) (Node.js, Express, MongoDB). Endpoints, request and response shapes, status codes and error codes are identical, so the [`notes-web`](https://github.com/hasinur1997/notes-web) client works against either backend.

## Table of contents

- [Features](#features)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Usage](#usage)
- [API overview](#api-overview)
- [Database design](#database-design)
- [Security](#security)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Differences from notes-api](#differences-from-notes-api)
- [Troubleshooting](#troubleshooting)

## Features

- **Accounts:** registration, login with JWT, profile (name, interests, avatar), per-account settings, and password reset by email.
- **Notes:** Markdown content, labels, pinning, colours, reminders, up to 5 images, and multi-word search.
- **Sharing:** share a note with up to 10 registered users. Collaborators can edit; only the owner can delete.
- **Public posts:** a public feed, single posts, and user profiles with their posts. Only the author can edit or delete a post.
- **Administration:** manage users (create, edit, delete, change role, search), read any user's notes, and list users grouped by interest.
- **Role-based access control:** `user` and `admin`, checked on the server against the database on every request.
- **Uploads:** JPEG, PNG, WebP and GIF up to 5 MB, verified from the file's bytes; stored on Cloudinary or on local disk.
- **Operations:** health endpoint, rate limits, strict validation, uniform error responses, and database scripts for seeding and index verification.

## Tech stack

| Area | Technology |
|---|---|
| Language / framework | Python 3.12, FastAPI |
| Database | PostgreSQL 14+ (developed on 17) |
| Data access | SQLAlchemy 2.0 (async) with asyncpg |
| Migrations | Alembic |
| Validation | Pydantic v2 |
| Auth | PyJWT (HS256), bcrypt |
| Testing | pytest, pytest-asyncio, httpx |

## Getting started

### Prerequisites

- Python 3.12 or newer
- PostgreSQL 14 or newer, with a database you can create tables in

### Installation

```bash
# 1. Clone and enter the project
git clone https://github.com/hasinur1997/notes-fastapi.git
cd notes-fastapi

# 2. Create a virtual environment and install dependencies
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt        # use requirements.txt for production

# 3. Configure the environment
cp .env.example .env
```

Edit `.env` and set at least:

```dotenv
DATABASE_URL=postgresql://user:password@localhost:5432/notes_fastapi
JWT_SECRET=<at least 32 random characters>   # openssl rand -hex 32
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=<at least 8 characters>
```

```bash
# 4. Create the database and the schema
createdb notes_fastapi
alembic upgrade head

# 5. Create the admin account (safe to run again)
python -m scripts.seed

# 6. Start the server
uvicorn app.main:app --reload --port 5000
```

Verify it is running:

```bash
curl http://localhost:5000/api/health
# {"status":"ok","db":"connected","uptime":3}
```

Interactive API documentation is available at `http://localhost:5000/docs` outside production.

> **macOS:** AirPlay Receiver uses port 5000. Use `--port 5001` and set `NEXT_PUBLIC_API_URL=http://localhost:5001/api` in `notes-web`.

### Optional sample data

```bash
python -m scripts.seed --fake --email you@example.com [--count 120]   # marked test notes for an account
python -m scripts.seed --clear-fake --email you@example.com           # remove exactly that data
python -m scripts.seed --sample-posts                                 # 4 sample authors and 15 public posts
python -m scripts.seed --clear-sample-posts
```

Sample data is marked in the database, so clearing it never touches real data.

## Configuration

All settings are environment variables, validated at startup (`app/config.py`). The app stops with a clear message if one is missing or invalid.

| Variable | Required | Default | Description |
|---|---|---|---|
| `DATABASE_URL` | yes | | PostgreSQL URL. `postgres://` and `postgresql+asyncpg://` also work |
| `JWT_SECRET` | yes | | Signing secret, at least 32 characters |
| `NODE_ENV` | | `development` | `development`, `production` or `test`. In production, `/docs` is disabled and errors hide stack traces |
| `PORT` | | `5000` | For your process manager; `uvicorn --port` takes precedence |
| `JWT_EXPIRES_IN` | | `1d` | Token lifetime: `30m`, `12h`, `7d`, or seconds |
| `CORS_ORIGIN` | | `http://localhost:3000` | Allowed browser origins, comma-separated |
| `APP_URL` | | `http://localhost:3000` | Web app URL used in password reset emails |
| `ADMIN_NAME`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | for the seed | `Admin` | First admin account |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | | | Set all three to store images on Cloudinary |
| `UPLOAD_DIR` | | `./uploads` | Image folder when Cloudinary is not used; served at `/uploads` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURE`, `SMTP_USER`, `SMTP_PASS`, `MAIL_FROM` | | | Email delivery. Without `SMTP_HOST`, emails are printed to the console in development |
| `TEST_DATABASE_URL` | | | Database for tests. Its name must contain `test`; its tables are dropped after the run |

`NODE_ENV` keeps its name so the same `.env` works for both this API and `notes-api`. Never commit `.env`.

## Usage

| Command | Purpose |
|---|---|
| `uvicorn app.main:app --reload` | Development server |
| `uvicorn app.main:app --host 0.0.0.0 --port $PORT` | Production server (with `NODE_ENV=production`) |
| `alembic upgrade head` | Apply database migrations |
| `alembic revision --autogenerate -m "message"` | Create a migration after a model change (review it) |
| `python -m scripts.seed` | Create the admin account |
| `python -m scripts.sync_indexes` | Fail unless only the approved indexes exist |
| `python -m scripts.explain` | Check that every query uses its index |
| `pytest` | Run the test suite |

## API overview

All routes are under `/api`. Lists return `{ "data": [], "meta": { "page", "limit", "total", "totalPages" } }`, sorted newest first, with `page` starting at 1, default `limit` 10 and maximum 50. Errors return `{ "error": { "message", "code" } }`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, `POST /auth/forgot-password`, `POST /auth/reset-password` |
| Account | `PATCH /users/me`, `PATCH /users/me/settings`, `POST` and `DELETE /users/me/avatar` |
| Notes | `GET`, `POST /notes` · `GET /notes/summary` · `GET`, `PATCH`, `DELETE /notes/{id}` · `POST /notes/{id}/copy` |
| Labels | `POST /notes/labels` · `PATCH`, `DELETE /notes/labels/{name}` |
| Sharing | `POST /notes/{id}/collaborators` · `DELETE /notes/{id}/collaborators/{userId}` |
| Images | `POST /notes/{id}/images` · `PUT`, `DELETE /notes/{id}/images/{imageId}` (same for `/posts`) |
| Posts | `GET`, `POST /posts` · `GET`, `PATCH`, `DELETE /posts/{id}` · `GET /users/{id}/posts` |
| Admin | `GET`, `POST /admin/users` · `GET`, `PATCH`, `DELETE /admin/users/{id}` · `GET /admin/users/{id}/notes` · `GET /admin/notes` · `GET /admin/users/grouped-by-interest` |
| Health | `GET /health` |

| Status | Meaning |
|---|---|
| 400 | Validation error or invalid id |
| 401 | Missing, invalid, expired or revoked token |
| 403 | Not an admin, or an admin changing or deleting their own account |
| 404 | Not found, or not accessible (the API never reveals that another user's note exists) |
| 409 | Duplicate email |
| 413 | JSON body over 100 kB, or image over 5 MB |
| 429 | Rate limit exceeded |

## Database design

Tables: `users`, `notes`, `note_collaborators` (join table), `posts`. Ids are `bigint` identity columns, sent as strings under `_id`, so `ORDER BY id DESC` means newest first.

Only these indexes exist besides the primary keys:

| Table | Index | Serves |
|---|---|---|
| `users` | unique `(email)` | login, registration, sharing by email |
| `users` | GIN `(interests)` | the group-by-interest filter |
| `notes` | `(owner_id, id DESC)` | a user's notes, newest first |
| `note_collaborators` | `(user_id, note_id DESC)` | notes shared with a user, newest first |
| `posts` | `(author_id, id DESC)` | a user's posts, author-only edits, delete cascade |

- Indexes are declared only with `Index()` in the models and created only by Alembic. Lists never sort by `created_at`.
- **Notes a user can see** are two index-ordered branches (owned, shared), each limited to `skip + limit` rows and combined with Merge Append, so there is no sort step.
- **Users grouped by interest** is one SQL statement that returns the total and one page of groups.
- **A user's posts** is one SQL statement: the user joined to two `LATERAL` subqueries on `posts` (a page and a count).
- Deleting a user cascades to their notes, posts and shares in one transaction; stored files are removed afterwards.

`python -m scripts.sync_indexes` verifies the index set, and `python -m scripts.explain` runs `EXPLAIN (ANALYZE)` on every query with realistic throwaway data and fails on a sequential scan, an unexpected sort or a missing index.

## Security

- Passwords are hashed with bcrypt (cost 12) and never returned. JWTs are pinned to HS256 and carry `{ sub, role, tv }`; the role is re-read from the database on every request.
- A password change or reset increments a token version and revokes all older tokens.
- Password reset uses a random 32-byte token, stores only its SHA-256 hash, expires after 30 minutes, works once, and gives the same reply for unknown emails.
- Access control is part of each SQL query, so missing and not-yours both return 404.
- Every `params`, `query` and `body` is validated by a strict Pydantic model that rejects unknown fields; updates copy an explicit whitelist. Users can never set their own role.
- Helmet-style security headers, CORS limited to `CORS_ORIGIN`, a 100 kB JSON limit, and rate limits on login, registration, password reset and uploads (in memory, per process).
- Uploaded files are identified from their bytes, never from the name or declared type.
- The client address for rate limits is the last `X-Forwarded-For` entry, so run the API behind exactly one reverse proxy.

## Testing

```bash
createdb notes_fastapi_test
echo 'TEST_DATABASE_URL=postgresql://user:password@localhost:5432/notes_fastapi_test' >> .env
pytest
```

- **Unit tests** (`tests/unit`) need no database.
- **Integration tests** (`tests/integration`) call the real HTTP API through an ASGI client against the test database. They are skipped when `TEST_DATABASE_URL` is not set.
- The tests also assert that the two aggregation scenarios run a single SQL statement.

A GitHub Actions workflow (`.github/workflows/ci.yml`) runs the suite against a PostgreSQL service on every push and pull request.

## Project structure

```
app/
├── config.py        settings, validated at startup
├── main.py          FastAPI app: middleware, routers, /uploads
├── core/            database, auth dependencies, errors, middleware, rate limits, uploads
├── models/          tables, constraints and indexes
├── schemas/         strict Pydantic request models
├── routers/         thin route handlers, one file per resource
├── services/        business logic and SQL
└── utils/           pagination, security, serializers, images, mailer
alembic/versions/    database migrations
scripts/             seed, sync_indexes, explain
tests/               unit/ and integration/
```

## Differences from notes-api

| Topic | notes-api | notes-fastapi |
|---|---|---|
| Database | MongoDB | PostgreSQL |
| Ids | ObjectId strings | `bigint` identities sent as strings |
| Collaborators | array on the note | `note_collaborators` join table |
| Images | embedded array | `jsonb` column |
| Env names | `MONGO_URI`, `TEST_MONGO_URI` | `DATABASE_URL`, `TEST_DATABASE_URL` |
| List totals | metadata estimate for unfiltered lists | exact `count(*)` |

Behaviour, routes, JSON shapes and error codes are otherwise the same.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Invalid environment variables` at startup | Copy `.env.example` to `.env` and set `DATABASE_URL` and `JWT_SECRET` (32+ characters) |
| `"db":"disconnected"` from `/api/health` | Check that PostgreSQL is running and `DATABASE_URL` is correct |
| `relation "users" does not exist` | Run `alembic upgrade head` |
| Port 5000 already in use on macOS | Use `--port 5001` |
| Integration tests are skipped | Set `TEST_DATABASE_URL` to a database whose name contains `test` |
| Password reset emails do not arrive | Set `SMTP_*`; without `SMTP_HOST` the link is printed in the server console |
