"""`POST /api/buddy/sessions/{sessionId}/screen_snapshot` (M5 v4 Tier 4 screen
snapshots) — route + `FaceSnapshotService.record_screen_snapshot`, against a
temp SQLite DB and a temp media dir, in the style of `test_api_smoke.py`.

Every expectation is read off the TS sources:
`server/router/api/alan/sessions/[sessionId]/screen_snapshot.ts` (decode,
empty / 2MB checks, mime normalisation), the joiful DTO of the same name
(`image` ≤ 3 000 000 chars, `sequenceNum` integer 1..1000) and
`FaceSnapshotService.ts` (`screen_snapshots` folder, type `screen_snapshot`,
20-per-session limit, `sequenceNum ?? existing + 1`).
"""
from __future__ import annotations

import base64
import calendar
import os
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ENV = {
    "BUDDY_SKIP_SEED": "1",
    "BUDDY_DISABLE_SWEEPER": "true",
    "BUDDY_AUTH_DISABLED": "true",
}
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes\xff\xd9"
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    """App on a private temp DB + media dir; everything global is restored."""
    tmp = tmp_path_factory.mktemp("buddy-screen-snapshot")
    saved_env = {k: os.environ.get(k) for k in (*ENV, "BUDDY_DATA_DIR")}
    os.environ.update(ENV, BUDDY_DATA_DIR=str(tmp))

    from sqlalchemy import create_engine

    import buddy.db as _db
    from buddy.config import get_properties
    from buddy.container import Container

    get_properties.cache_clear()
    saved_engine = _db.engine
    engine = create_engine(
        f"sqlite:///{tmp / 'alan.db'}", future=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    _db.engine = engine
    _db.SessionLocal.configure(bind=engine)
    saved_instances = dict(Container._instances)
    Container.reset()

    from fastapi.testclient import TestClient

    from buddy.api.auth import generate_token
    from buddy.main import app

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield SimpleNamespace(client=client, tmp=tmp, media=tmp / "media", token=generate_token)
    finally:
        Container.reset()
        Container._instances.update(saved_instances)
        _db.engine = saved_engine
        _db.SessionLocal.configure(bind=saved_engine)
        engine.dispose()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_properties.cache_clear()


def _make_session(user_id: int = 1) -> str:
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession, BuddyProfileSnapshot

    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=user_id, source_types=[], raw_profile={}, checksum=uuid.uuid4().hex)
        s.add(snap)
        s.flush()
        s.add(
            BuddyInterviewSession(
                id=sid, user_id=user_id, profile_snapshot_id=snap.id, submit_id=1, track_challenge_id=1,
                status="device_check",
            )
        )
    return sid


def _artifacts(sid: str, type_: str = "screen_snapshot"):
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy.buddy_media_artifact import BuddyMediaArtifact

    with db_session() as s:
        return list(
            s.scalars(
                select(BuddyMediaArtifact)
                .where(BuddyMediaArtifact.session_id == sid, BuddyMediaArtifact.type == type_)
                .order_by(BuddyMediaArtifact.created_at, BuddyMediaArtifact.sequence_num)
            ).all()
        )


def _post(api, sid: str, body: dict, **kw):
    return api.client.post(f"/api/buddy/sessions/{sid}/screen_snapshot", json=body, **kw)


def _message(res) -> str:
    return res.json()["error"]["message"]


# ── accepts ──────────────────────────────────────────────────────────────────
def test_accepts_a_frame_and_stores_it_under_screen_snapshots(api):
    sid = _make_session()
    res = _post(
        api,
        sid,
        {
            # A `data:` prefix and mime parameters are tolerated (same as face_snapshot).
            "image": "data:image/jpeg;base64," + _b64(JPEG),
            "mimeType": "IMAGE/JPEG; charset=binary",
            "capturedAt": "2026-11-20T10:00:00.123Z",
            "sequenceNum": 7,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is True and set(body["data"]) == {"accepted", "artifactId"}
    assert body["data"]["accepted"] is True

    (row,) = _artifacts(sid)
    assert row.id == body["data"]["artifactId"]
    assert row.type == "screen_snapshot"
    assert row.mime_type == "image/jpeg" and row.size_bytes == len(JPEG)
    assert row.sequence_num == 7 and row.liveness_result_id is None
    # `buddy/<sessionId>/screen_snapshots/<epochMs>-<uuid>.<ext>` — the local media
    # dir drops the `buddy/` bucket prefix, exactly like face snapshots.
    epoch_ms = calendar.timegm(datetime(2026, 11, 20, 10, 0, 0).utctimetuple()) * 1000 + 123
    assert re.fullmatch(rf"{sid}/screen_snapshots/{epoch_ms}-{UUID_RE}\.jpg", row.gcs_path), row.gcs_path
    stored = api.media / row.gcs_path
    assert stored.is_file() and stored.read_bytes() == JPEG
    # Served back through the local media route.
    assert api.client.get(f"/api/buddy/media/{row.gcs_path}").content == JPEG


def test_sequence_defaults_to_the_next_slot_and_png_webp_are_allowed(api):
    sid = _make_session()
    for mime, ext in (("image/png", "png"), ("image/webp", "webp"), ("image/jpeg", "jpg")):
        res = _post(api, sid, {"image": _b64(JPEG), "mimeType": mime})
        assert res.status_code == 200, res.text
    rows = _artifacts(sid)
    # `sequenceNum ?? existing + 1`
    assert sorted(r.sequence_num for r in rows) == [1, 2, 3]
    assert sorted(r.gcs_path.rsplit(".", 1)[1] for r in rows) == ["jpg", "png", "webp"]
    # No capturedAt → the key carries "now" in epoch ms.
    now_ms = calendar.timegm(datetime.utcnow().utctimetuple()) * 1000
    for r in rows:
        stamp = int(r.gcs_path.split("/")[-1].split("-")[0])
        assert abs(stamp - now_ms) < 120_000


# ── rejects ──────────────────────────────────────────────────────────────────
def test_rejects_an_image_over_2mb_decoded(api):
    sid = _make_session()
    limit = 2 * 1024 * 1024
    at_limit = _post(api, sid, {"image": _b64(b"\x00" * limit), "mimeType": "image/jpeg"})
    assert at_limit.status_code == 200, at_limit.text
    over = _post(api, sid, {"image": _b64(b"\x00" * (limit + 1)), "mimeType": "image/jpeg"})
    assert over.status_code == 400, over.text
    assert over.json()["success"] is False
    assert _message(over) == "image payload exceeds the snapshot size limit"
    assert len(_artifacts(sid)) == 1


def test_rejects_an_image_string_over_the_dto_limit(api):
    sid = _make_session()
    res = _post(api, sid, {"image": "A" * 3_000_001, "mimeType": "image/jpeg"})
    assert res.status_code == 400 and res.json()["error_code"] == "API_VALIDATION_ERROR"
    assert _artifacts(sid) == []


def test_rejects_an_empty_image(api):
    sid = _make_session()
    # Only a data-URL prefix: passes Joi (non-empty string) but decodes to nothing.
    res = _post(api, sid, {"image": "data:image/jpeg;base64,", "mimeType": "image/jpeg"})
    assert res.status_code == 400 and _message(res) == "image payload is empty"
    # An empty string / a missing field never reaches the handler.
    for body in ({"image": "", "mimeType": "image/jpeg"}, {"mimeType": "image/jpeg"}, {"image": _b64(JPEG)}):
        res = _post(api, sid, body)
        assert res.status_code == 400 and res.json()["error_code"] == "API_VALIDATION_ERROR", body
    assert _artifacts(sid) == []


@pytest.mark.parametrize("mime", ["image/gif", "application/pdf", "text/html", "image/svg+xml", "jpeg"])
def test_rejects_a_mime_type_outside_the_allowlist(api, mime):
    sid = _make_session()
    res = _post(api, sid, {"image": _b64(JPEG), "mimeType": mime})
    assert res.status_code == 400, res.text
    assert _message(res) == f"Unsupported snapshot mime type: {mime}"
    assert _artifacts(sid) == []
    assert not (api.media / sid).exists()


@pytest.mark.parametrize("seq", [0, -1, 1001, 1.5, "abc", None])
def test_rejects_an_out_of_range_sequence_number(api, seq):
    sid = _make_session()
    res = _post(api, sid, {"image": _b64(JPEG), "mimeType": "image/jpeg", "sequenceNum": seq})
    assert res.status_code == 400 and res.json()["error_code"] == "API_VALIDATION_ERROR"


def test_rejects_a_bad_captured_at_and_a_bad_session_id(api):
    sid = _make_session()
    res = _post(api, sid, {"image": _b64(JPEG), "mimeType": "image/jpeg", "capturedAt": "yesterday"})
    assert res.status_code == 400 and res.json()["error_code"] == "API_VALIDATION_ERROR"
    res = _post(api, "not-a-uuid", {"image": _b64(JPEG), "mimeType": "image/jpeg"})
    assert res.status_code == 400 and res.json()["error_code"] == "API_VALIDATION_ERROR"


def test_only_the_owning_candidate_may_upload(api):
    sid = _make_session(user_id=1)
    intruder = {"Authorization": f"Bearer {api.token(4242)}"}
    res = _post(api, sid, {"image": _b64(JPEG), "mimeType": "image/jpeg"}, headers=intruder)
    assert res.status_code == 403, res.text
    res = _post(api, str(uuid.uuid4()), {"image": _b64(JPEG), "mimeType": "image/jpeg"})
    assert res.status_code == 404, res.text
    assert _artifacts(sid) == []


# ── 20-per-session limit ─────────────────────────────────────────────────────
def test_enforces_the_20_per_session_limit_independently_of_face_snapshots(api):
    from buddy.services.buddy.face_snapshot_service import FaceSnapshotService

    assert FaceSnapshotService.MAX_SCREEN_SNAPSHOTS_PER_SESSION == 20
    assert FaceSnapshotService.MAX_SNAPSHOTS_PER_SESSION == 120

    sid = _make_session()
    # Face snapshots already on record do not eat into the screen budget.
    for _ in range(3):
        res = api.client.post(
            f"/api/buddy/sessions/{sid}/face_snapshot", json={"image": _b64(JPEG), "mimeType": "image/jpeg"}
        )
        assert res.status_code == 200, res.text

    # The 12 scheduled frames (1..12) plus headroom for a screen-share restart.
    for n in range(1, 21):
        res = _post(api, sid, {"image": _b64(JPEG), "mimeType": "image/jpeg", "sequenceNum": (n - 1) % 12 + 1})
        assert res.status_code == 200, (n, res.text)
    res = _post(api, sid, {"image": _b64(JPEG), "mimeType": "image/jpeg", "sequenceNum": 9})
    assert res.status_code == 400, res.text
    assert _message(res) == "Screen snapshot limit reached for this session"

    assert len(_artifacts(sid, "screen_snapshot")) == 20
    assert len(_artifacts(sid, "snapshot")) == 3
    assert len(list((api.media / sid / "screen_snapshots").iterdir())) == 20
    assert len(list((api.media / sid / "face_snapshots").iterdir())) == 3
    # …and a face snapshot is still accepted after the screen limit is hit.
    res = api.client.post(
        f"/api/buddy/sessions/{sid}/face_snapshot", json={"image": _b64(JPEG), "mimeType": "image/jpeg"}
    )
    assert res.status_code == 200, res.text
    # Another session has its own budget.
    other = _make_session()
    assert _post(api, other, {"image": _b64(JPEG), "mimeType": "image/jpeg"}).status_code == 200
