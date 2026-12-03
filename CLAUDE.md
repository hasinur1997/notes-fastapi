# CLAUDE.md — Backend Agent Guide (`notes-fastapi`)

> Guidance for AI coding agents working on this repo. It is the Python / FastAPI / PostgreSQL port of `../notes-api`.
> **Behaviour must stay identical to `notes-api`**: endpoints, request and response shapes, status codes, error codes. `../notes-api/CLAUDE.md` is the specification; where this file and it differ, only the technology differs.

## 1. Hard rules (never break these)

1. **Indexes are declared only with `Index()` in `__table_args__` of the models, and created only by Alembic migrations.** Never put `unique=True` or `index=True` on a column. Never create an index by hand or from code.
2. **Only these custom indexes may exist** (besides primary keys). Do not add, remove or change one without explicit approval from the developer.

   | Table | Index |
   |---|---|
   | users | `users_email_idx` UNIQUE `(email)` |
   | users | `users_interests_idx` GIN `(interests)` |
   | notes | `notes_owner_id_idx` `(owner_id, id DESC)` |
   | note_collaborators | `note_collaborators_user_id_idx` `(user_id, note_id DESC)` (primary key `(note_id, user_id)` is automatic) |
   | posts | `posts_author_id_idx` `(author_id, id DESC)` |

   Approved exception: admin user search (`?q=`) walks the users primary key and filters every user. Do not copy it to notes.
3. **Every list sorts by `id DESC`.** Never by `created_at`.
4. **Every list is paginated:** `page` from 1, default `limit` 10, max 50.
5. **Scenario 1 (`services/interest_groups.py`) is exactly ONE statement** (`session.execute` once): `unnest` + `GROUP BY` + a total and one page of groups in one row. **Scenario 2 (`post_service.USER_POSTS_SQL`) is exactly ONE statement:** the user row with two `LEFT JOIN LATERAL` into `posts`. No second query. Tests count the statements.
6. **Owned-or-shared note lists** go through `note_service.accessible_union`: each branch has `ORDER BY id DESC LIMIT skip+limit`, so PostgreSQL uses Merge Append over two index scans (no `Sort`). Do not remove the per-branch `ORDER BY ... LIMIT`: without it PostgreSQL falls back to sorting everything.
7. **Access is enforced inside the query** (`WHERE id = :id AND owner_id = :user`, or `accessible_clause`). Never fetch a row and compare the owner in Python. Missing and not-accessible both return 404.
8. **Passwords never leave the server.** Serializers (`utils/serializers.py`) are the only place that builds user JSON; they never include `password`, reset fields or `token_version`.
9. **No lazy-loading ORM tricks, no per-row queries (no N+1).** Notes, posts and users are read with Core `select()` and plain SQL; only `User` is loaded as an ORM object (for the signed-in user).
10. **No secrets in git.** Only `.env.example` is committed.

## 2. Commands

```bash
uvicorn app.main:app --reload --port 5001   # dev
alembic upgrade head                        # apply migrations
alembic revision --autogenerate -m "msg"    # after a model change; review the generated indexes
python -m scripts.seed [--fake --email x | --clear-fake --email x | --sample-posts | --clear-sample-posts]
python -m scripts.sync_indexes              # fails unless only the approved indexes exist
python -m scripts.explain                   # EXPLAIN (ANALYZE) on every query; fails on Seq Scan / Sort / wrong index
pytest                                      # unit tests; integration tests need TEST_DATABASE_URL
```

## 3. Structure

```
app/config.py   settings (pydantic-settings), read once
app/core/       db, deps (current_user, require_admin), errors, handlers, middleware, rate_limit, uploads
app/models/     columns, constraints and Index() only
app/schemas/    Pydantic request models; every model has extra="forbid"
app/routers/    thin: declare the route, dependencies and response; call a service
app/services/   business logic and SQL
app/utils/      pagination, security, serializers, image_storage, image_info, mailer, labels, time
scripts/ tests/ alembic/
```

## 4. Conventions

- Ids are `bigint`; JSON uses string `_id` and camelCase keys, timestamps as `2026-01-02T03:04:05.678Z` (`utils/time.iso`).
- Response contracts, error shape `{ "error": { "message", "code" } }`, status codes and codes (`NO_TOKEN`, `TOKEN_REVOKED`, `INVALID_RESET_TOKEN`, `LIMIT_REACHED`, `SELF_DELETE`, ...) are those of `notes-api`.
- Validate `params`, `query` and `body` with Pydantic models; reject unknown fields; use `body.model_dump(exclude_unset=True)` and an explicit whitelist for updates. A field that may not be null is declared without `| None` so an explicit `null` is rejected.
- Auth runs before validation errors and before multipart parsing (routes read uploads with `read_image_upload(request)` after their dependencies).
- Tests that touch the database use `tests/conftest.py` fixtures and a database whose name contains `test`.
- Docstrings on every public function and class; comments explain why. No dead code.

## 5. Workflow

1. Read before writing. 2. One feature per commit (`feat:`, `fix:`, `chore:`, `docs:`, `test:`).
   Commits are authored only by the repository owner: never add `Co-Authored-By:` or any AI attribution.
3. **Ask before** adding a dependency, an index or an endpoint.
4. After any query or model change run `python -m scripts.explain` and `python -m scripts.sync_indexes`.
5. Before finishing run `pytest` with `TEST_DATABASE_URL` set.
6. Do not invent requirements: if it is not in `../notes-api` or here, ask.
