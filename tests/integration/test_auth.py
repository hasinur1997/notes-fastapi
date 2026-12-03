"""Auth endpoints: register, login, me, password reset, rate limits."""
import time

import jwt

from app.config import settings
from app.utils import mailer
from tests.conftest import bearer, register

API = "/api/auth"


async def test_register_creates_user_and_forces_role(client):
    user = await register(client, "Ann", "Ann@Example.com", interests=["Chess ", "chess", "Go"])
    assert user["user"]["email"] == "ann@example.com"
    assert user["user"]["role"] == "user"
    assert user["user"]["interests"] == ["chess", "go"]
    assert "password" not in user["user"] and "tokenVersion" not in user["user"]
    assert set(user["user"]) == {"_id", "name", "email", "role", "interests", "labels", "avatar", "settings", "createdAt", "updatedAt"}


async def test_register_rejects_role_unknown_fields_and_weak_passwords(client):
    body = {"name": "A", "email": "a@b.co", "password": "password1"}
    for extra in ({"role": "admin"}, {"_id": "1"}):
        response = await client.post(f"{API}/register", json={**body, **extra})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    response = await client.post(f"{API}/register", json={**body, "password": "short"})
    assert response.status_code == 400
    assert "Password must be at least 8 characters" in response.json()["error"]["message"]


async def test_register_duplicate_email_is_409_ignoring_case(client):
    await register(client, "Ann", "ann@example.com")
    response = await client.post(f"{API}/register", json={"name": "B", "email": "ANN@example.com", "password": "password1"})
    assert response.status_code == 409
    assert response.json() == {"error": {"message": "A record with this email already exists", "code": "DUPLICATE_KEY"}}


async def test_malformed_json_is_400(client):
    response = await client.post(f"{API}/login", content="{nope", headers={"content-type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_JSON"


async def test_login_success_and_identical_failures(client):
    await register(client, "Ann", "ann@example.com")
    ok = await client.post(f"{API}/login", json={"email": "ANN@example.com", "password": "password1"})
    assert ok.status_code == 200 and ok.json()["token"] and ok.json()["user"]["email"] == "ann@example.com"
    wrong = await client.post(f"{API}/login", json={"email": "ann@example.com", "password": "nope-nope"})
    unknown = await client.post(f"{API}/login", json={"email": "who@example.com", "password": "nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_login_is_rate_limited_after_ten_attempts(client):
    for _ in range(10):
        assert (await client.post(f"{API}/login", json={"email": "x@example.com", "password": "p"})).status_code == 401
    response = await client.post(f"{API}/login", json={"email": "x@example.com", "password": "p"})
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"


async def test_me_requires_a_valid_token(client):
    user = await register(client)
    assert (await client.get(f"{API}/me", headers=user["headers"])).json()["user"]["_id"] == user["id"]
    missing = await client.get(f"{API}/me")
    assert missing.status_code == 401 and missing.json()["error"]["code"] == "NO_TOKEN"
    bad = await client.get(f"{API}/me", headers=bearer("not-a-jwt"))
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "INVALID_TOKEN"
    now = int(time.time())
    expired = jwt.encode({"sub": user["id"], "role": "user", "tv": 0, "iat": now - 100, "exp": now - 50}, settings.JWT_SECRET)
    gone = await client.get(f"{API}/me", headers=bearer(expired))
    assert gone.status_code == 401 and gone.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_token_for_deleted_user_is_rejected(client):
    from tests.conftest import make_admin

    admin = await make_admin(client)
    victim = await register(client, "Vic", "vic@example.com")
    assert (await client.delete(f"/api/admin/users/{victim['id']}", headers=admin["headers"])).status_code == 204
    response = await client.get(f"{API}/me", headers=victim["headers"])
    assert response.status_code == 401 and response.json()["error"]["code"] == "USER_NOT_FOUND"


async def test_forgot_password_gives_the_same_reply_for_known_and_unknown_emails(client):
    await register(client, "Ann", "ann@example.com")
    known = await client.post(f"{API}/forgot-password", json={"email": "ann@example.com"})
    unknown = await client.post(f"{API}/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


async def _request_reset(client, email):
    """Asks for a reset and waits for the background task to put the email in the outbox."""
    import asyncio

    before = len(mailer.outbox)
    await client.post(f"{API}/forgot-password", json={"email": email})
    for _ in range(100):
        if len(mailer.outbox) > before:
            return mailer.outbox[-1]
        await asyncio.sleep(0.05)
    raise AssertionError("no reset email was sent")


async def test_password_reset_flow_is_single_use_and_revokes_old_tokens(client):
    import re

    user = await register(client, "Ann", "ann@example.com")
    mail = await _request_reset(client, "ann@example.com")
    token = re.search(r"token=([a-f0-9]{64})", mail["text"]).group(1)

    ok = await client.post(f"{API}/reset-password", json={"email": "ann@example.com", "token": token, "password": "brand-new-pass"})
    assert ok.status_code == 200
    again = await client.post(f"{API}/reset-password", json={"email": "ann@example.com", "token": token, "password": "another-pass1"})
    assert again.status_code == 400 and again.json()["error"]["code"] == "INVALID_RESET_TOKEN"

    old = await client.get(f"{API}/me", headers=user["headers"])
    assert old.status_code == 401 and old.json()["error"]["code"] == "TOKEN_REVOKED"
    assert (await client.post(f"{API}/login", json={"email": "ann@example.com", "password": "password1"})).status_code == 401
    assert (await client.post(f"{API}/login", json={"email": "ann@example.com", "password": "brand-new-pass"})).status_code == 200


async def test_reset_with_wrong_token_or_malformed_token(client):
    await register(client, "Ann", "ann@example.com")
    await _request_reset(client, "ann@example.com")
    wrong = await client.post(f"{API}/reset-password", json={"email": "ann@example.com", "token": "a" * 64, "password": "brand-new-pass"})
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "INVALID_RESET_TOKEN"
    malformed = await client.post(f"{API}/reset-password", json={"email": "ann@example.com", "token": "xyz", "password": "brand-new-pass"})
    assert malformed.status_code == 400 and malformed.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_health_and_unknown_routes(client):
    health = await client.get("/api/health")
    assert health.status_code == 200 and health.json()["db"] == "connected"
    missing = await client.get("/api/nope?x=1")
    assert missing.status_code == 404
    assert missing.json() == {"error": {"message": "Route not found: GET /api/nope?x=1", "code": "ROUTE_NOT_FOUND"}}


async def test_security_headers_and_body_limit(client):
    response = await client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "x-powered-by" not in response.headers
    big = await client.post(f"{API}/login", json={"email": "a@b.co", "password": "x" * 120_000})
    assert big.status_code == 413
    assert big.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_cors_allows_only_configured_origins(client):
    allowed = await client.options(
        "/api/notes", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"}
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"
    denied = await client.options("/api/notes", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in denied.headers
