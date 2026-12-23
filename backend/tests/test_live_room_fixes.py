"""Two faults found by the live interview-room run (evaluation/latency/live_endpointing.py)."""
from __future__ import annotations

from contextlib import contextmanager


def test_test_status_accepts_a_challenge_without_a_description():
    # The response the live run got for a challenge created without a description.
    from buddy.api.schemas.buddy_interview import GetRlhfTestStatusResponse

    body = {
        "challenge": {"id": 9, "name": "Live endpointing", "description": None, "totalProblems": 1,
                      "useProblemDuration": False, "useWaitingRoom": False, "proctoringType": "NONE"},
        "currentState": {"step": 1, "durationInSec": {"total": 2100, "passed": 209}, "timePassedByProblem": []},
        "problemIds": [], "recording": None, "autoEvaluationCreditCount": 0,
    }
    assert GetRlhfTestStatusResponse.model_validate(body).challenge.description is None
    body["challenge"]["description"] = "A data science interview"
    assert GetRlhfTestStatusResponse.model_validate(body).challenge.description == "A data science interview"


def test_turn_timing_survives_a_lost_insert_race(monkeypatch):
    # Server and browser timing for one question arrive together: both find no row,
    # the other writer's insert lands first, and ours hits the unique key.
    from sqlalchemy.exc import IntegrityError

    import buddy.services.buddy.local_turn_timing_service as svc

    existing = svc.BuddyLocalTurnTiming(session_id="s1", interviewer_turn_id="t1")
    attempts = {"n": 0}

    class Result:
        def __init__(self, row):
            self.row = row

        def first(self):
            return self.row

    class Session:
        def __init__(self, row):
            self.row = row

        def scalars(self, _query):
            return Result(self.row)

        def add(self, _row):
            pass

    @contextmanager
    def db_session():
        attempts["n"] += 1
        first = attempts["n"] == 1
        yield Session(None if first else existing)
        if first:
            raise IntegrityError("INSERT INTO alan_local_turn_timings", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(svc, "db_session", db_session)
    assert svc._upsert("s1", "t1", {"round_trip_ms": 900}, ("round_trip_ms",)) is True
    assert attempts["n"] == 2
    assert existing.round_trip_ms == 900


def test_backup_includes_resume_originals(tmp_path):
    import hashlib
    import tarfile

    from scripts.backup import backup_media

    media, originals = tmp_path / "media", tmp_path / "resume-originals"
    media.mkdir()
    originals.mkdir()
    (media / "a.wav").write_bytes(b"audio")
    original = b"%PDF-1.4 resume bytes"
    (originals / "doc1.pdf").write_bytes(original)
    out = backup_media(media, tmp_path / "b" / "media.tar.gz", {"resume-originals": originals})
    with tarfile.open(out) as tar:
        names = tar.getnames()
        restored = tar.extractfile("resume-originals/doc1.pdf").read()
    assert "media/a.wav" in names
    assert hashlib.sha256(restored).hexdigest() == hashlib.sha256(original).hexdigest()


def test_coding_track_calls_use_the_session_challenge_prompt(monkeypatch):
    import buddy.tech.llm as llm

    asked = []
    monkeypatch.setattr(llm, "system_prompt", lambda key, scope: asked.append((key, scope)) or None)
    monkeypatch.setitem(llm._SCOPE_CACHE, "sess-1", 42)
    assert llm.call_json(prompt_key="m4_tech", call_type="m4_tech", payload={}, session_id="sess-1",
                         track_challenge_id=None, max_tokens=10) is None
    llm.warm_up("m4_tech", "m4_tech", None, "", "sess-1")
    llm.call_json(prompt_key="m4_tech", call_type="m4_tech", payload={}, session_id="sess-1", track_challenge_id=7,
                  max_tokens=10)
    assert asked == [("m4_tech", 42), ("m4_tech", 42), ("m4_tech", 7)]   # an explicit scope still wins


def test_buddy_starts_without_the_gpu_gateway_unless_strict(monkeypatch):
    from types import SimpleNamespace

    import pytest

    import buddy.amd_runtime as amd

    monkeypatch.setattr(amd, "probe_amd", lambda cfg: {"ready": False, "error": "connection refused"})
    cfg = SimpleNamespace(runtime="amd_dual_gpu")
    monkeypatch.delenv("BUDDY_REQUIRE_LLM_AT_STARTUP", raising=False)
    assert amd.check_amd_at_startup(cfg)["ready"] is False          # starts, degraded
    monkeypatch.setenv("BUDDY_REQUIRE_LLM_AT_STARTUP", "true")
    with pytest.raises(RuntimeError):
        amd.check_amd_at_startup(cfg)                                  # strict: refuses to start
    assert amd.check_amd_at_startup(SimpleNamespace(runtime="default"))["ready"] is True
