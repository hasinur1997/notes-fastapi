"""/api/admin: user management, all notes, and Scenario 1 (users grouped by interest)."""
from tests.conftest import create_note, make_admin, register

API = "/api/admin"


async def test_admin_routes_require_the_admin_role(client):
    user = await register(client)
    admin = await make_admin(client)
    urls = ["/users", "/users/1", "/users/1/notes", "/users/grouped-by-interest", "/notes"]
    for url in urls:
        assert (await client.get(f"{API}{url}")).status_code == 401, url
        denied = await client.get(f"{API}{url}", headers=user["headers"])
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "FORBIDDEN", url
        assert (await client.get(f"{API}{url}", headers=admin["headers"])).status_code in (200, 404), url
    assert (await client.post(f"{API}/users", json={}, headers=user["headers"])).status_code == 403


async def test_role_comes_from_the_database_not_the_token(client):
    from sqlalchemy import text

    from app.core import db

    admin = await make_admin(client)
    assert (await client.get(f"{API}/users", headers=admin["headers"])).status_code == 200
    async with db.engine.begin() as connection:
        await connection.execute(text("UPDATE users SET role = 'user'"))
    assert (await client.get(f"{API}/users", headers=admin["headers"])).status_code == 403


async def test_list_users_search_exclude_self_and_pagination(client):
    admin = await make_admin(client)
    for i in range(12):
        await register(client, f"Person {i}", f"person{i}@example.com")
    await register(client, "Zed", "zed@corp.test")
    listing = (await client.get(f"{API}/users", headers=admin["headers"])).json()
    assert listing["meta"]["total"] == 14 and len(listing["data"]) == 10
    assert listing["data"][0]["name"] == "Zed", "newest first"
    assert set(listing["data"][0]) == {"_id", "name", "email", "role", "interests", "avatar", "createdAt", "updatedAt"}
    assert (await client.get(f"{API}/users?q=CORP.TEST", headers=admin["headers"])).json()["meta"]["total"] == 1
    assert (await client.get(f"{API}/users?q=person", headers=admin["headers"])).json()["meta"]["total"] == 12
    assert (await client.get(f"{API}/users?q=%25", headers=admin["headers"])).json()["meta"]["total"] == 0
    without_self = (await client.get(f"{API}/users?excludeSelf=true&limit=50", headers=admin["headers"])).json()
    assert without_self["meta"]["total"] == 13 and all(u["_id"] != admin["id"] for u in without_self["data"])
    assert (await client.get(f"{API}/users?page=2", headers=admin["headers"])).json()["data"][0]["email"] != "zed@corp.test"


async def test_create_get_update_user(client):
    admin = await make_admin(client)
    h = admin["headers"]
    created = await client.post(f"{API}/users", json={"name": "New", "email": "New@Example.com", "password": "password1", "role": "admin", "interests": ["Go"]}, headers=h)
    assert created.status_code == 201
    user = created.json()["user"]
    assert user["role"] == "admin" and user["email"] == "new@example.com" and user["interests"] == ["go"]
    assert "password" not in user
    dup = await client.post(f"{API}/users", json={"name": "N", "email": "new@example.com", "password": "password1"}, headers=h)
    assert dup.status_code == 409
    assert (await client.get(f"{API}/users/{user['_id']}", headers=h)).json()["user"]["name"] == "New"
    assert (await client.get(f"{API}/users/9999", headers=h)).status_code == 404

    updated = await client.patch(f"{API}/users/{user['_id']}", json={"name": "Renamed", "role": "user", "interests": ["Chess", "chess"]}, headers=h)
    assert updated.json()["user"]["role"] == "user" and updated.json()["user"]["interests"] == ["chess"]
    assert (await client.patch(f"{API}/users/{user['_id']}", json={}, headers=h)).status_code == 400
    assert (await client.patch(f"{API}/users/{user['_id']}", json={"tokenVersion": 5}, headers=h)).status_code == 400
    clash = await client.patch(f"{API}/users/{user['_id']}", json={"email": admin["email"]}, headers=h)
    assert clash.status_code == 409


async def test_new_password_signs_the_user_out_and_works_for_login(client):
    admin = await make_admin(client)
    user = await register(client, "Ann", "ann@example.com")
    changed = await client.patch(f"{API}/users/{user['id']}", json={"password": "changed-pass1"}, headers=admin["headers"])
    assert changed.status_code == 200
    assert (await client.get("/api/auth/me", headers=user["headers"])).json()["error"]["code"] == "TOKEN_REVOKED"
    assert (await client.post("/api/auth/login", json={"email": "ann@example.com", "password": "changed-pass1"})).status_code == 200


async def test_admin_cannot_demote_or_delete_themselves(client):
    admin = await make_admin(client)
    demote = await client.patch(f"{API}/users/{admin['id']}", json={"role": "user"}, headers=admin["headers"])
    assert demote.status_code == 403 and demote.json()["error"]["code"] == "SELF_ROLE_CHANGE"
    assert (await client.patch(f"{API}/users/{admin['id']}", json={"role": "admin", "name": "Still"}, headers=admin["headers"])).status_code == 200
    delete = await client.delete(f"{API}/users/{admin['id']}", headers=admin["headers"])
    assert delete.status_code == 403 and delete.json()["error"]["code"] == "SELF_DELETE"


async def test_delete_user_removes_their_data_and_shares(client):
    from pathlib import Path

    from app.config import settings
    from tests.conftest import png_bytes

    admin = await make_admin(client)
    victim = await register(client, "Vic", "vic@example.com")
    friend = await register(client, "Fri", "fri@example.com")
    mine = await create_note(client, victim)
    await client.post(f"/api/notes/{mine['_id']}/images", files={"image": ("a.png", png_bytes(), "image/png")}, headers=victim["headers"])
    file = Path(settings.UPLOAD_DIR) / (await client.get(f"/api/notes/{mine['_id']}", headers=victim["headers"])).json()["note"]["images"][0]["url"].removeprefix("/uploads/")
    assert file.is_file()
    await client.post("/api/posts", json={"title": "bye"}, headers=victim["headers"])
    theirs = await create_note(client, friend, title="Friend's")
    await client.post(f"/api/notes/{theirs['_id']}/collaborators", json={"email": "vic@example.com"}, headers=friend["headers"])

    assert (await client.delete(f"{API}/users/{victim['id']}", headers=admin["headers"])).status_code == 204
    assert (await client.get(f"{API}/users/{victim['id']}", headers=admin["headers"])).status_code == 404
    assert (await client.get("/api/posts")).json()["data"] == []
    assert [n["title"] for n in (await client.get(f"{API}/notes", headers=admin["headers"])).json()["data"]] == ["Friend's"]
    assert (await client.get(f"/api/notes/{theirs['_id']}", headers=friend["headers"])).json()["note"]["collaborators"] == []
    assert not file.exists()
    assert (await client.delete(f"{API}/users/{victim['id']}", headers=admin["headers"])).status_code == 404


async def test_admin_notes_lists(client):
    admin = await make_admin(client)
    ann, bob = await register(client, "Ann", "ann@example.com"), await register(client, "Bob", "bob@example.com")
    a1 = await create_note(client, ann, title="A1", pinned=True)
    a2 = await create_note(client, ann, title="A2")
    b1 = await create_note(client, bob, title="B1")
    await client.post(f"/api/notes/{b1['_id']}/collaborators", json={"email": "ann@example.com"}, headers=bob["headers"])

    everything = (await client.get(f"{API}/notes", headers=admin["headers"])).json()
    assert [n["_id"] for n in everything["data"]] == [b1["_id"], a2["_id"], a1["_id"]] and everything["meta"]["total"] == 3
    assert all(n["isOwner"] is False for n in everything["data"])
    only_bob = (await client.get(f"{API}/notes?owner={bob['id']}", headers=admin["headers"])).json()
    assert [n["title"] for n in only_bob["data"]] == ["B1"]
    assert (await client.get(f"{API}/notes?owner=abc", headers=admin["headers"])).status_code == 400

    as_ann = (await client.get(f"{API}/users/{ann['id']}/notes", headers=admin["headers"])).json()
    assert [n["title"] for n in as_ann["data"]] == ["B1", "A2", "A1"], "owned and shared, as Ann sees them"
    pinned = (await client.get(f"{API}/users/{ann['id']}/notes?pinned=true", headers=admin["headers"])).json()
    assert [n["title"] for n in pinned["data"]] == ["A1"]
    assert (await client.get(f"{API}/users/99999/notes", headers=admin["headers"])).status_code == 404


async def test_interest_groups_one_statement_counts_and_pagination(client, statements):
    admin = await make_admin(client)
    await register(client, "A", "a@example.com", interests=["chess", "go"])
    await register(client, "B", "b@example.com", interests=["chess"])
    await register(client, "C", "c@example.com", interests=["chess", "music"])
    await register(client, "D", "d@example.com", interests=["music"])
    await register(client, "E", "e@example.com")

    statements.clear()
    response = await client.get(f"{API}/users/grouped-by-interest", headers=admin["headers"])
    assert len(statements) == 2, "one statement to authenticate, one for the whole scenario"
    scenario = statements[-1]
    assert "unnest" in scenario and "count(*)" in scenario and "OFFSET" in scenario

    body = response.json()
    assert [(g["interest"], g["count"]) for g in body["data"]] == [("chess", 3), ("music", 2), ("go", 1)]
    assert body["meta"] == {"page": 1, "limit": 10, "total": 3, "totalPages": 1}
    assert [u["name"] for u in body["data"][0]["users"]] == ["A", "B", "C"]
    assert set(body["data"][0]["users"][0]) == {"_id", "name", "email"}

    page2 = (await client.get(f"{API}/users/grouped-by-interest?limit=2&page=2", headers=admin["headers"])).json()
    assert [g["interest"] for g in page2["data"]] == ["go"] and page2["meta"]["total"] == 3 and page2["meta"]["totalPages"] == 2
    beyond = (await client.get(f"{API}/users/grouped-by-interest?page=9", headers=admin["headers"])).json()
    assert beyond["data"] == [] and beyond["meta"]["total"] == 3, "the total survives an empty page"

    statements.clear()
    one = (await client.get(f"{API}/users/grouped-by-interest?interest=%20CHESS%20", headers=admin["headers"])).json()
    assert len(statements) == 2
    assert [(g["interest"], g["count"]) for g in one["data"]] == [("chess", 3)]
    assert "@>" in statements[-1], "filters with the GIN-indexed containment operator first"
    none = (await client.get(f"{API}/users/grouped-by-interest?interest=nothing", headers=admin["headers"])).json()
    assert none["data"] == [] and none["meta"]["total"] == 0


async def test_interest_group_lists_at_most_20_users_but_counts_all(client):
    from sqlalchemy import text

    from app.core import db

    admin = await make_admin(client)
    async with db.engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO users (name, email, password, interests) SELECT 'U' || g, 'u' || g || '@x.test', 'x', ARRAY['popular'] FROM generate_series(1, 30) g")
        )
    group = (await client.get(f"{API}/users/grouped-by-interest", headers=admin["headers"])).json()["data"][0]
    assert group["count"] == 30 and len(group["users"]) == 20
