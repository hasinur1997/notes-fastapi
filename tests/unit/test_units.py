"""Unit tests: no database needed."""
import struct
from datetime import datetime, timezone

import jwt
import pytest
from pydantic import ValidationError

from app.config import normalize_database_url, parse_duration
from app.models import Base
from app.schemas.admin import UpdateUserBody
from app.schemas.auth import RegisterBody
from app.schemas.notes import CreateNoteBody, UpdateNoteBody
from app.services.fake_data import build_fake_notes, create_random
from app.services.interest_groups import MAX_USERS_PER_GROUP, build_interest_groups_sql
from app.services.note_service import merge_labels, search_words
from app.services.sample_posts import SAMPLE_AUTHORS, SAMPLE_POSTS
from app.utils import security
from app.utils.image_info import detect_image
from app.utils.labels import normalize_interests, normalize_labels
from app.utils.pagination import PaginationQuery, build_list_response
from app.utils.time import iso
from tests.conftest import png_bytes


def test_parse_duration():
    assert parse_duration("1d") == 86400
    assert parse_duration("12h") == 43200
    assert parse_duration("90") == 90
    with pytest.raises(ValueError):
        parse_duration("tomorrow")


def test_database_url_is_rewritten_for_asyncpg():
    assert normalize_database_url("postgres://u@h/db") == "postgresql+asyncpg://u@h/db"
    assert normalize_database_url("postgresql://u@h/db") == "postgresql+asyncpg://u@h/db"


def test_pagination_defaults_and_bounds():
    query = PaginationQuery()
    assert (query.page, query.limit, query.skip) == (1, 10, 0)
    assert PaginationQuery(page=3, limit=50).skip == 100
    for bad in ({"page": 0}, {"limit": 51}, {"limit": 0}, {"nope": 1}):
        with pytest.raises(ValidationError):
            PaginationQuery(**bad)


def test_list_response_shape():
    assert build_list_response([1], page=2, limit=10, total=25)["meta"] == {"page": 2, "limit": 10, "total": 25, "totalPages": 3}
    assert build_list_response([], page=1, limit=10, total=0)["meta"]["totalPages"] == 0


def test_normalize_labels_and_interests():
    assert normalize_labels([" Work ", "work", "Home  Office", "", "HOME office"]) == ["Work", "Home Office"]
    assert normalize_interests([" Chess ", "chess", "", "Go"]) == ["chess", "go"]


def test_merge_labels_skips_created_label_with_same_name_ignoring_case():
    merged = merge_labels([{"name": "Work", "count": 2}], ["work", "bedIQ", "Alpha"])
    assert [label["name"] for label in merged] == ["Alpha", "bedIQ", "Work"]
    assert merged[0]["count"] == 0


def test_search_words_are_distinct_and_capped():
    assert search_words("Index  index strategy") == ["Index", "strategy"]
    assert len(search_words(" ".join(f"w{i}" for i in range(20)))) == 8


def test_schemas_reject_unknown_and_privileged_fields():
    base = {"name": "A", "email": "a@b.co", "password": "password1"}
    with pytest.raises(ValidationError):
        RegisterBody(**base, role="admin")
    assert RegisterBody(name=" A ", email=" A@B.CO ", password="password1").email == "a@b.co"
    with pytest.raises(ValidationError):
        RegisterBody(**{**base, "password": "short"})
    with pytest.raises(ValidationError):
        CreateNoteBody(title="  ")
    with pytest.raises(ValidationError):
        CreateNoteBody(title="x", owner_id=1)
    with pytest.raises(ValidationError):
        UpdateNoteBody()
    with pytest.raises(ValidationError):
        UpdateUserBody()
    with pytest.raises(ValidationError):
        UpdateNoteBody(title=None)


def test_reminder_must_be_iso_with_offset_and_not_too_far():
    assert UpdateNoteBody(reminderAt=None).model_fields_set == {"reminderAt"}
    with pytest.raises(ValidationError):
        UpdateNoteBody(reminderAt="2030-01-01T00:00:00")
    with pytest.raises(ValidationError):
        UpdateNoteBody(reminderAt="2999-01-01T00:00:00Z")
    assert UpdateNoteBody(reminderAt="2030-01-01T00:00:00Z").reminderAt.tzinfo is not None


def test_png_detection_and_rejection():
    assert detect_image(png_bytes(10, 20)) == {"type": "png", "mime": "image/png", "ext": "png", "width": 10, "height": 20}
    assert detect_image(b"GIF89a" + struct.pack("<HH", 3, 4))["type"] == "gif"
    assert detect_image(b"<script>alert(1)</script>") is None
    assert detect_image(b"") is None
    assert detect_image(png_bytes(0, 5)) is None
    assert detect_image(png_bytes(30000, 5)) is None


def test_iso_matches_javascript_format():
    assert iso(datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=timezone.utc)) == "2026-01-02T03:04:05.678Z"
    assert iso(None) is None


def test_bcrypt_cost_is_12_and_long_passwords_do_not_crash():
    assert security.DUMMY_HASH.startswith("$2b$12$")
    hashed = security.hash_password_sync("é" * 60)  # 120 bytes
    assert hashed


def test_jwt_rejects_none_algorithm_and_wrong_secret():
    token = security.sign_token(1, "user", 0)
    assert security.verify_token(token)["sub"] == "1"
    unsigned = jwt.encode({"sub": "1", "exp": 9999999999}, key=None, algorithm="none")
    with pytest.raises(jwt.InvalidTokenError):
        security.verify_token(unsigned)
    with pytest.raises(jwt.InvalidTokenError):
        security.verify_token(jwt.encode({"sub": "1", "exp": 9999999999}, "x" * 40, algorithm="HS256"))


def test_only_the_approved_indexes_are_declared_in_the_models():
    declared = {
        table.name: sorted(index.name for index in table.indexes) for table in Base.metadata.sorted_tables
    }
    assert declared == {
        "users": ["users_email_idx", "users_interests_idx"],
        "notes": ["notes_owner_id_idx"],
        "note_collaborators": ["note_collaborators_user_id_idx"],
        "posts": ["posts_author_id_idx"],
    }
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            assert not column.unique and not column.index, f"{table.name}.{column.name} must not declare its own index"


def test_interest_groups_sql_filters_twice_only_when_an_interest_is_given():
    with_interest = build_interest_groups_sql("chess")
    assert "u.interests @> ARRAY[CAST(:interest AS text)] AND i = :interest" in with_interest
    assert ":interest" not in build_interest_groups_sql(None)
    assert f"[1:{MAX_USERS_PER_GROUP}]" in with_interest


def test_fake_data_is_deterministic_and_valid():
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    first = build_fake_notes(count=50, seed=7, now=now, share_every=10)
    assert first == build_fake_notes(count=50, seed=7, now=now, share_every=10)
    assert first != build_fake_notes(count=50, seed=8, now=now, share_every=10)
    assert sum(note["share"] for note in first) == 5
    assert all(1 <= len(note["title"]) <= 200 for note in first)
    assert len({label for note in first for label in note["labels"]}) >= 30
    random = create_random(1)
    assert all(0 <= random() < 1 for _ in range(100))


def test_sample_posts_reference_known_authors_and_are_oldest_first():
    keys = {author["key"] for author in SAMPLE_AUTHORS}
    assert len(SAMPLE_POSTS) == 15
    assert all(post["author"] in keys for post in SAMPLE_POSTS)
    hours = [post["hours_ago"] for post in SAMPLE_POSTS]
    assert hours == sorted(hours, reverse=True)
