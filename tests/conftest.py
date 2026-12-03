"""Test setup.

Unit tests need no database. Integration tests run against TEST_DATABASE_URL (the database name must
contain "test"); they are skipped when it is not set. The tables are created for the run, emptied after
every test and dropped at the end.
"""
import os
import shutil
import struct
from pathlib import Path

from dotenv import dotenv_values

_ROOT = Path(__file__).resolve().parent.parent
_file_env = dotenv_values(_ROOT / ".env")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or _file_env.get("TEST_DATABASE_URL")

# Must be set before the app is imported: settings are read once at import time.
os.environ["NODE_ENV"] = "test"
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-0123456789"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or "postgresql://unused:unused@localhost:1/unused_test"
os.environ["UPLOAD_DIR"] = str(_ROOT / "tests" / ".uploads")
for key in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET", "SMTP_HOST"):
    os.environ[key] = ""

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import event, text  # noqa: E402

from app.core import db, rate_limit  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.utils import mailer, security  # noqa: E402

security.BCRYPT_COST = 4  # fast hashes; the real cost (12) is asserted in a unit test

HAS_DB = bool(TEST_DATABASE_URL) and "test" in TEST_DATABASE_URL.rsplit("/", 1)[-1]


def pytest_collection_modifyitems(config, items):
    """Skips integration tests when no usable test database is configured."""
    if HAS_DB:
        return
    skip = pytest.mark.skip(reason="set TEST_DATABASE_URL (database name must contain 'test') to run database tests")
    for item in items:
        if "integration" in item.nodeid:
            item.add_marker(skip)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def _schema():
    """Creates the tables once for the whole run and drops them at the end."""
    if not HAS_DB:
        yield
        return
    async with db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield
    async with db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    shutil.rmtree(os.environ["UPLOAD_DIR"], ignore_errors=True)


@pytest_asyncio.fixture
async def client(_schema):
    """An ASGI client for the app, with an empty database and fresh rate limits."""
    for limiter in rate_limit.ALL_LIMITERS:
        limiter.reset()
    mailer.outbox.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        yield http
    async with db.engine.begin() as connection:
        await connection.execute(text("TRUNCATE users, notes, posts, note_collaborators RESTART IDENTITY CASCADE"))


@pytest.fixture
def statements():
    """Collects every SQL statement the app runs while the test uses it."""
    seen: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(db.engine.sync_engine, "before_cursor_execute", record)
    yield seen
    event.remove(db.engine.sync_engine, "before_cursor_execute", record)


def png_bytes(width: int = 10, height: int = 20) -> bytes:
    """A minimal PNG header, enough for the byte-level image check."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def bearer(token: str) -> dict:
    """Authorization header for a token."""
    return {"Authorization": f"Bearer {token}"}


async def register(client, name: str = "Ann", email: str | None = None, password: str = "password1", **extra) -> dict:
    """Registers a user; returns `{ token, user, headers }`."""
    email = email or f"{name.lower().replace(' ', '.')}@example.com"
    response = await client.post("/api/auth/register", json={"name": name, "email": email, "password": password, **extra})
    assert response.status_code == 201, response.text
    body = response.json()
    return {**body, "headers": bearer(body["token"]), "id": body["user"]["_id"], "email": email, "password": password}


async def make_admin(client, name: str = "Boss", email: str = "boss@example.com") -> dict:
    """Registers a user and promotes them to admin directly in the database."""
    user = await register(client, name, email)
    async with db.engine.begin() as connection:
        await connection.execute(text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": int(user["id"])})
    return user


async def create_note(client, user: dict, **fields) -> dict:
    """Creates a note for the user and returns it."""
    response = await client.post("/api/notes", json={"title": "Note", **fields}, headers=user["headers"])
    assert response.status_code == 201, response.text
    return response.json()["note"]
