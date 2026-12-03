"""/api/posts and Scenario 2 (GET /api/users/:id/posts)."""
from tests.conftest import png_bytes, register

API = "/api/posts"


async def make_post(client, user, **fields):
    response = await client.post(API, json={"title": "Hello", **fields}, headers=user["headers"])
    assert response.status_code == 201, response.text
    return response.json()["post"]


async def test_feed_is_public_newest_first_with_authors(client):
    ann, bob = await register(client, "Ann", "ann@example.com"), await register(client, "Bob", "bob@example.com")
    first = await make_post(client, ann, title="One", content="**md**", color="sky")
    second = await make_post(client, bob, title="Two")
    feed = (await client.get(API)).json()
    assert [p["_id"] for p in feed["data"]] == [second["_id"], first["_id"]]
    assert feed["meta"] == {"page": 1, "limit": 10, "total": 2, "totalPages": 1}
    assert feed["data"][1]["author"] == {"_id": ann["id"], "name": "Ann", "avatar": None}
    assert "email" not in feed["data"][1]["author"]
    assert feed["data"][1]["color"] == "sky" and feed["data"][1]["content"] == "**md**"
    assert (await client.get(f"{API}?limit=1&page=2")).json()["data"][0]["_id"] == first["_id"]
    assert (await client.get(f"{API}?limit=100")).status_code == 400


async def test_get_one_post(client):
    ann = await register(client)
    post = await make_post(client, ann)
    assert (await client.get(f"{API}/{post['_id']}")).json()["post"]["author"]["name"] == "Ann"
    assert (await client.get(f"{API}/12345")).status_code == 404
    assert (await client.get(f"{API}/nope")).status_code == 400


async def test_only_signed_in_users_publish_and_only_the_author_changes(client):
    ann, bob = await register(client, "Ann", "ann@example.com"), await register(client, "Bob", "bob@example.com")
    assert (await client.post(API, json={"title": "x"})).status_code == 401
    assert (await client.post(API, json={"title": "x", "author": ann["id"]}, headers=ann["headers"])).status_code == 400
    post = await make_post(client, ann)
    url = f"{API}/{post['_id']}"
    assert (await client.patch(url, json={"title": "Mine"}, headers=bob["headers"])).status_code == 404
    assert (await client.delete(url, headers=bob["headers"])).status_code == 404
    assert (await client.patch(url, json={"title": "Edited", "color": "mint"}, headers=ann["headers"])).json()["post"]["title"] == "Edited"
    assert (await client.patch(url, json={}, headers=ann["headers"])).status_code == 400
    assert (await client.delete(url, headers=ann["headers"])).status_code == 204
    assert (await client.get(url)).status_code == 404


async def test_post_images_hide_storage_ids(client):
    ann = await register(client)
    post = await make_post(client, ann)
    url = f"{API}/{post['_id']}/images"
    added = await client.post(url, files={"image": ("a.png", png_bytes(8, 9), "image/png")}, headers=ann["headers"])
    assert added.status_code == 201
    image = added.json()["post"]["images"][0]
    assert set(image) == {"_id", "url", "width", "height"}
    replaced = await client.put(f"{url}/{image['_id']}", files={"image": ("b.png", png_bytes(1, 1), "image/png")}, headers=ann["headers"])
    assert replaced.json()["post"]["images"][0]["width"] == 1
    new_id = replaced.json()["post"]["images"][0]["_id"]
    assert (await client.delete(f"{url}/{new_id}", headers=ann["headers"])).json()["post"]["images"] == []
    assert (await client.delete(f"{url}/{new_id}", headers=ann["headers"])).status_code == 404
    bob = await register(client, "Bob", "bob@example.com")
    assert (await client.post(url, files={"image": ("a.png", png_bytes(), "image/png")}, headers=bob["headers"])).status_code == 404


async def test_user_posts_is_one_statement_with_public_fields_only(client, statements):
    ann = await register(client, "Ann", "ann@example.com", interests=["chess"])
    ids = [(await make_post(client, ann, title=f"P{i}"))["_id"] for i in range(12)]
    other = await register(client, "Bob", "bob@example.com")
    await make_post(client, other, title="not Ann's")

    statements.clear()
    response = await client.get(f"/api/users/{ann['id']}/posts?limit=5&page=2")
    assert len(statements) == 1, statements
    assert "LATERAL" in statements[0] and "posts" in statements[0]

    body = response.json()
    assert body["user"]["_id"] == ann["id"] and body["user"]["interests"] == ["chess"] and body["user"]["name"] == "Ann"
    assert "email" not in body["user"] and "role" not in body["user"] and "password" not in str(body)
    assert [p["_id"] for p in body["data"]] == ids[::-1][5:10]
    assert body["meta"] == {"page": 2, "limit": 5, "total": 12, "totalPages": 3}
    assert body["data"][0]["author"]["name"] == "Ann" and body["data"][0]["createdAt"].endswith("Z")


async def test_user_posts_for_empty_unknown_and_invalid_users(client):
    ann = await register(client)
    empty = await client.get(f"/api/users/{ann['id']}/posts")
    assert empty.status_code == 200 and empty.json()["data"] == [] and empty.json()["meta"]["total"] == 0
    assert (await client.get("/api/users/99999/posts")).status_code == 404
    assert (await client.get("/api/users/me/posts")).status_code == 400
