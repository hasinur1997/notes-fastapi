"""/api/users: profile, settings and avatar."""
import os
from pathlib import Path

from app.config import settings
from tests.conftest import bearer, png_bytes, register


async def test_update_me_changes_only_name_and_interests(client):
    user = await register(client)
    response = await client.patch("/api/users/me", json={"name": "Anna", "interests": [" Chess", "chess", "Go "]}, headers=user["headers"])
    assert response.status_code == 200
    assert response.json()["user"]["name"] == "Anna"
    assert response.json()["user"]["interests"] == ["chess", "go"]
    for forbidden in ({"role": "admin"}, {"email": "x@y.co"}, {"password": "password123"}):
        assert (await client.patch("/api/users/me", json=forbidden, headers=user["headers"])).status_code == 400
    assert (await client.patch("/api/users/me", json={}, headers=user["headers"])).status_code == 400
    assert (await client.patch("/api/users/me", json={"name": "x"})).status_code == 401


async def test_settings_accept_only_allowed_values(client):
    user = await register(client)
    ok = await client.patch("/api/users/me/settings", json={"notesPagination": "infinite", "notesPerPage": 24}, headers=user["headers"])
    assert ok.json()["user"]["settings"] == {"notesPagination": "infinite", "notesPerPage": 24}
    for bad in ({"notesPerPage": 13}, {"notesPagination": "scroll"}, {"theme": "dark"}, {}):
        assert (await client.patch("/api/users/me/settings", json=bad, headers=user["headers"])).status_code == 400


async def test_avatar_upload_replace_and_remove(client):
    user = await register(client)
    files = {"image": ("a.png", png_bytes(40, 50), "image/png")}
    first = await client.post("/api/users/me/avatar", files=files, headers=user["headers"])
    assert first.status_code == 200
    avatar = first.json()["user"]["avatar"]
    assert avatar["width"] == 40 and avatar["url"].startswith("/uploads/avatars/") and "publicId" not in avatar
    stored = Path(settings.UPLOAD_DIR) / avatar["url"].removeprefix("/uploads/")
    assert stored.is_file()

    served = await client.get(avatar["url"])
    assert served.status_code == 200 and served.headers["access-control-allow-origin"] == "*"
    assert served.headers["content-security-policy"] == "default-src 'none'; sandbox"

    second = await client.post("/api/users/me/avatar", files={"image": ("b.png", png_bytes(5, 5), "image/png")}, headers=user["headers"])
    assert second.json()["user"]["avatar"]["width"] == 5
    assert not stored.exists(), "the previous file is deleted"

    removed = await client.delete("/api/users/me/avatar", headers=user["headers"])
    assert removed.json()["user"]["avatar"] is None


async def test_upload_rejects_non_images_wrong_fields_and_big_files(client):
    user = await register(client)
    fake = await client.post("/api/users/me/avatar", files={"image": ("a.png", b"<html>not an image</html>", "image/png")}, headers=user["headers"])
    assert fake.status_code == 400 and fake.json()["error"]["code"] == "INVALID_IMAGE"
    wrong_type = await client.post("/api/users/me/avatar", files={"image": ("a.txt", b"hello", "text/plain")}, headers=user["headers"])
    assert wrong_type.status_code == 400
    wrong_field = await client.post("/api/users/me/avatar", files={"file": ("a.png", png_bytes(), "image/png")}, headers=user["headers"])
    assert wrong_field.status_code == 400 and wrong_field.json()["error"]["code"] == "INVALID_UPLOAD"
    huge = await client.post("/api/users/me/avatar", files={"image": ("a.png", png_bytes() + b"0" * (5 * 1024 * 1024), "image/png")}, headers=user["headers"])
    assert huge.status_code == 413
    anonymous = await client.post("/api/users/me/avatar", files={"image": ("a.png", png_bytes(), "image/png")})
    assert anonymous.status_code == 401
