"""/api/notes: CRUD, ownership, filters, labels, sharing and images."""
from tests.conftest import create_note, make_admin, png_bytes, register

API = "/api/notes"


async def test_requires_authentication(client):
    for method, url in (("get", API), ("post", API), ("get", f"{API}/1"), ("get", f"{API}/summary")):
        response = await getattr(client, method)(url)
        assert response.status_code == 401, (method, url)


async def test_create_get_update_delete(client):
    user = await register(client)
    note = await create_note(client, user, title="  Plan ", content="# Hi", labels=["Work", "work", "Home"], pinned=True, color="sky")
    assert note["title"] == "Plan" and note["labels"] == ["Work", "Home"] and note["isOwner"] is True
    assert note["owner"] == {"_id": user["id"], "name": "Ann", "email": "ann@example.com", "avatar": None}
    assert note["collaborators"] == [] and note["images"] == []

    got = await client.get(f"{API}/{note['_id']}", headers=user["headers"])
    assert got.json()["note"]["title"] == "Plan"

    patched = await client.patch(f"{API}/{note['_id']}", json={"title": "Plan B", "reminderAt": "2030-05-06T07:08:09Z"}, headers=user["headers"])
    assert patched.json()["note"]["title"] == "Plan B"
    assert patched.json()["note"]["reminderAt"] == "2030-05-06T07:08:09.000Z"
    cleared = await client.patch(f"{API}/{note['_id']}", json={"reminderAt": None}, headers=user["headers"])
    assert cleared.json()["note"]["reminderAt"] is None

    assert (await client.delete(f"{API}/{note['_id']}", headers=user["headers"])).status_code == 204
    assert (await client.get(f"{API}/{note['_id']}", headers=user["headers"])).status_code == 404


async def test_validation_errors_are_400(client):
    user = await register(client)
    h = user["headers"]
    assert (await client.post(API, json={}, headers=h)).status_code == 400
    assert (await client.post(API, json={"title": "x" * 201}, headers=h)).status_code == 400
    assert (await client.post(API, json={"title": "x", "owner_id": 1}, headers=h)).status_code == 400
    assert (await client.post(API, json={"title": "x", "color": "pink"}, headers=h)).status_code == 400
    assert (await client.post(API, json={"title": "x", "labels": [str(i) for i in range(11)]}, headers=h)).status_code == 400
    assert (await client.patch(f"{API}/1", json={}, headers=h)).status_code == 400
    bad_id = await client.get(f"{API}/abc", headers=h)
    assert bad_id.status_code == 400 and bad_id.json()["error"] == {"message": "id: Invalid id", "code": "VALIDATION_ERROR"}
    assert (await client.get(f"{API}/99999999999999999999", headers=h)).status_code == 400


async def test_other_users_notes_are_404_never_403(client):
    owner, other = await register(client, "Own", "own@example.com"), await register(client, "Oth", "oth@example.com")
    note = await create_note(client, owner)
    url = f"{API}/{note['_id']}"
    assert (await client.get(url, headers=other["headers"])).status_code == 404
    assert (await client.patch(url, json={"title": "hacked"}, headers=other["headers"])).status_code == 404
    assert (await client.delete(url, headers=other["headers"])).status_code == 404
    assert (await client.post(f"{url}/copy", headers=other["headers"])).status_code == 404
    assert (await client.post(f"{url}/collaborators", json={"email": "oth@example.com"}, headers=other["headers"])).status_code == 404
    assert (await client.get(url, headers=owner["headers"])).json()["note"]["title"] == "Note"
    assert (await client.get(API, headers=other["headers"])).json()["data"] == []


async def test_list_is_newest_first_and_paginated(client):
    user = await register(client)
    ids = [(await create_note(client, user, title=f"N{i}"))["_id"] for i in range(25)]
    page1 = (await client.get(API, headers=user["headers"])).json()
    assert [n["_id"] for n in page1["data"]] == ids[::-1][:10]
    assert page1["meta"] == {"page": 1, "limit": 10, "total": 25, "totalPages": 3}
    page3 = (await client.get(f"{API}?page=3", headers=user["headers"])).json()
    assert [n["_id"] for n in page3["data"]] == ids[::-1][20:]
    custom = (await client.get(f"{API}?page=2&limit=20", headers=user["headers"])).json()
    assert len(custom["data"]) == 5 and custom["meta"]["totalPages"] == 2
    for bad in ("limit=51", "limit=0", "page=0", "page=x", "sort=createdAt"):
        assert (await client.get(f"{API}?{bad}", headers=user["headers"])).status_code == 400, bad


async def test_filters_pinned_label_search_reminder(client):
    user = await register(client)
    h = user["headers"]
    await create_note(client, user, title="Index strategy", content="users: email", labels=["Work"], pinned=True)
    await create_note(client, user, title="Groceries", content="strategy for the index of rice", labels=["Home"], reminderAt="2030-01-01T00:00:00Z")
    await create_note(client, user, title="100% done_", content="")

    async def titles(query):
        return sorted(n["title"] for n in (await client.get(f"{API}?{query}", headers=h)).json()["data"])

    assert await titles("pinned=true") == ["Index strategy"]
    assert len(await titles("pinned=false")) == 2
    assert await titles("label=Work") == ["Index strategy"]
    assert await titles("label=work") == []
    assert await titles("q=INDEX") == ["Groceries", "Index strategy"]
    assert await titles("q=strategy%20rice") == ["Groceries"]
    assert await titles("reminder=true") == ["Groceries"]
    assert await titles("q=100%25") == ["100% done_"], "% is searched literally"
    assert await titles("q=%25") == ["100% done_"]
    assert await titles("q=_") == ["100% done_"]
    assert (await client.get(f"{API}?pinned=maybe", headers=h)).status_code == 400
    total = (await client.get(f"{API}?pinned=true", headers=h)).json()["meta"]["total"]
    assert total == 1


async def test_summary_counts_labels_and_reminders(client):
    user = await register(client)
    await create_note(client, user, labels=["Work", "Home"], reminderAt="2030-01-01T00:00:00Z")
    await create_note(client, user, labels=["work"])
    created = await client.post(f"{API}/labels", json={"name": "Alpha"}, headers=user["headers"])
    assert created.status_code == 201 and created.json()["label"] == {"name": "Alpha", "count": 0}
    summary = (await client.get(f"{API}/summary", headers=user["headers"])).json()
    assert summary["totalNotes"] == 2 and summary["reminders"] == 1
    assert summary["labels"] == [
        {"name": "Alpha", "count": 0}, {"name": "Home", "count": 1}, {"name": "Work", "count": 1}, {"name": "work", "count": 1},
    ]


async def test_label_create_rename_delete(client):
    user = await register(client)
    h = user["headers"]
    a = await create_note(client, user, labels=["Work", "Home"])
    b = await create_note(client, user, labels=["Work", "Play"])
    assert (await client.post(f"{API}/labels", json={"name": "WORK"}, headers=h)).status_code == 409
    assert (await client.post(f"{API}/labels", json={"name": "Spare"}, headers=h)).status_code == 201

    renamed = await client.patch(f"{API}/labels/Work", json={"name": "Job"}, headers=h)
    assert renamed.json() == {"label": "Job", "notesUpdated": 2}
    assert (await client.get(f"{API}/{a['_id']}", headers=h)).json()["note"]["labels"] == ["Job", "Home"]
    merged = await client.patch(f"{API}/labels/Home", json={"name": "Job"}, headers=h)
    assert merged.json()["notesUpdated"] == 1
    assert (await client.get(f"{API}/{a['_id']}", headers=h)).json()["note"]["labels"] == ["Job"], "merged without a duplicate"
    assert (await client.patch(f"{API}/labels/Missing", json={"name": "x"}, headers=h)).status_code == 404

    assert (await client.patch(f"{API}/labels/Spare", json={"name": "Kept"}, headers=h)).json()["notesUpdated"] == 0
    assert (await client.delete(f"{API}/labels/Job", headers=h)).status_code == 204
    assert (await client.get(f"{API}/{b['_id']}", headers=h)).json()["note"]["labels"] == ["Play"]
    assert (await client.delete(f"{API}/labels/Job", headers=h)).status_code == 404
    names = [label["name"] for label in (await client.get(f"{API}/summary", headers=h)).json()["labels"]]
    assert names == ["Kept", "Play"]


async def test_sharing_collaborators_can_edit_but_not_delete(client):
    owner = await register(client, "Own", "own@example.com")
    friend = await register(client, "Fri", "fri@example.com")
    stranger = await register(client, "Str", "str@example.com")
    note = await create_note(client, owner, title="Shared")
    url = f"{API}/{note['_id']}"

    shared = await client.post(f"{url}/collaborators", json={"email": "FRI@example.com"}, headers=owner["headers"])
    assert shared.status_code == 200
    assert [c["email"] for c in shared.json()["note"]["collaborators"]] == ["fri@example.com"]
    again = await client.post(f"{url}/collaborators", json={"email": "fri@example.com"}, headers=owner["headers"])
    assert len(again.json()["note"]["collaborators"]) == 1

    seen = (await client.get(url, headers=friend["headers"])).json()["note"]
    assert seen["isOwner"] is False and seen["owner"]["name"] == "Own"
    assert [n["_id"] for n in (await client.get(API, headers=friend["headers"])).json()["data"]] == [note["_id"]]
    assert (await client.patch(url, json={"title": "Edited"}, headers=friend["headers"])).json()["note"]["title"] == "Edited"
    assert (await client.delete(url, headers=friend["headers"])).status_code == 404
    assert (await client.post(f"{url}/collaborators", json={"email": "str@example.com"}, headers=friend["headers"])).status_code == 404
    assert (await client.get(url, headers=stranger["headers"])).status_code == 404

    summary = (await client.get(f"{API}/summary", headers=friend["headers"])).json()
    assert summary["totalNotes"] == 1

    copy = await client.post(f"{url}/copy", headers=friend["headers"])
    assert copy.status_code == 201 and copy.json()["note"]["isOwner"] is True and copy.json()["note"]["collaborators"] == []
    assert copy.json()["note"]["pinned"] is False

    assert (await client.delete(f"{url}/collaborators/{stranger['id']}", headers=friend["headers"])).status_code == 404
    left = await client.delete(f"{url}/collaborators/{friend['id']}", headers=friend["headers"])
    assert left.status_code == 204
    assert (await client.get(url, headers=friend["headers"])).status_code == 404

    await client.post(f"{url}/collaborators", json={"email": "fri@example.com"}, headers=owner["headers"])
    assert (await client.delete(f"{url}/collaborators/{friend['id']}", headers=owner["headers"])).status_code == 204
    assert (await client.get(url, headers=owner["headers"])).json()["note"]["collaborators"] == []


async def test_sharing_rules_and_limit(client):
    owner = await register(client, "Own", "own@example.com")
    note = await create_note(client, owner)
    url = f"{API}/{note['_id']}/collaborators"
    self_share = await client.post(url, json={"email": "own@example.com"}, headers=owner["headers"])
    assert self_share.status_code == 400 and self_share.json()["error"]["code"] == "IS_OWNER"
    unknown = await client.post(url, json={"email": "ghost@example.com"}, headers=owner["headers"])
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "USER_NOT_FOUND"
    for i in range(10):
        await register(client, f"P{i}", f"p{i}@example.com")
        assert (await client.post(url, json={"email": f"p{i}@example.com"}, headers=owner["headers"])).status_code == 200
    await register(client, "Late", "late@example.com")
    over = await client.post(url, json={"email": "late@example.com"}, headers=owner["headers"])
    assert over.status_code == 400 and over.json()["error"]["code"] == "LIMIT_REACHED"
    ordered = (await client.get(f"{API}/{note['_id']}", headers=owner["headers"])).json()["note"]["collaborators"]
    assert [c["email"] for c in ordered] == [f"p{i}@example.com" for i in range(10)], "kept in the order they were added"


async def test_admin_can_read_any_note_but_not_edit_it(client):
    admin = await make_admin(client)
    user = await register(client)
    note = await create_note(client, user)
    assert (await client.get(f"{API}/{note['_id']}", headers=admin["headers"])).status_code == 200
    assert (await client.patch(f"{API}/{note['_id']}", json={"title": "x"}, headers=admin["headers"])).status_code == 404


async def test_image_upload_replace_remove_and_limit(client):
    user = await register(client)
    h = user["headers"]
    note = await create_note(client, user)
    url = f"{API}/{note['_id']}/images"

    added = await client.post(url, files={"image": ("a.png", png_bytes(11, 22), "image/png")}, headers=h)
    assert added.status_code == 201
    image = added.json()["note"]["images"][0]
    assert image["width"] == 11 and len(image["_id"]) == 24

    replaced = await client.put(f"{url}/{image['_id']}", files={"image": ("b.png", png_bytes(33, 44), "image/png")}, headers=h)
    assert replaced.status_code == 200
    new = replaced.json()["note"]["images"][0]
    assert new["width"] == 33 and new["_id"] != image["_id"]

    for _ in range(4):
        assert (await client.post(url, files={"image": ("a.png", png_bytes(), "image/png")}, headers=h)).status_code == 201
    full = await client.post(url, files={"image": ("a.png", png_bytes(), "image/png")}, headers=h)
    assert full.status_code == 400 and full.json()["error"]["code"] == "LIMIT_REACHED"

    removed = await client.delete(f"{url}/{new['_id']}", headers=h)
    assert removed.status_code == 200 and len(removed.json()["note"]["images"]) == 4
    assert (await client.delete(f"{url}/{new['_id']}", headers=h)).status_code == 404
    assert (await client.delete(f"{url}/zzz", headers=h)).status_code == 400
    assert (await client.post(f"{API}/999/images", files={"image": ("a.png", png_bytes(), "image/png")}, headers=h)).status_code == 404

    other = await register(client, "Oth", "oth@example.com")
    assert (await client.post(url, files={"image": ("a.png", png_bytes(), "image/png")}, headers=other["headers"])).status_code == 404


async def test_deleting_a_note_removes_its_image_files(client):
    from pathlib import Path

    from app.config import settings

    user = await register(client)
    note = await create_note(client, user)
    added = await client.post(f"{API}/{note['_id']}/images", files={"image": ("a.png", png_bytes(), "image/png")}, headers=user["headers"])
    path = Path(settings.UPLOAD_DIR) / added.json()["note"]["images"][0]["url"].removeprefix("/uploads/")
    assert path.is_file()
    await client.delete(f"{API}/{note['_id']}", headers=user["headers"])
    assert not path.exists()


async def test_uploads_route_refuses_path_traversal(client):
    for path in ("/uploads/../.env", "/uploads/%2e%2e/.env", "/uploads/.hidden", "/uploads/missing.png"):
        assert (await client.get(path)).status_code == 404, path


async def test_label_names_with_slashes_and_spaces_in_the_url(client):
    user = await register(client)
    h = user["headers"]
    note = await create_note(client, user, labels=["Work/Home", "Side hustle"])
    renamed = await client.patch(f"{API}/labels/Work%2FHome", json={"name": "Remote work"}, headers=h)
    assert renamed.status_code == 200 and renamed.json()["notesUpdated"] == 1
    assert (await client.delete(f"{API}/labels/Side%20hustle", headers=h)).status_code == 204
    assert (await client.get(f"{API}/{note['_id']}", headers=h)).json()["note"]["labels"] == ["Remote work"]
