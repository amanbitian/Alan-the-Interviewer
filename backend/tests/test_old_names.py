"""What was set up or saved while the project was called Alan still works (buddy/old_names.py)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buddy import old_names

BACKEND = Path(__file__).resolve().parents[1]


def test_old_setting_names_are_read_and_new_ones_win():
    env = {"ALAN_LLM_MODEL": "old", "BUDDY_LLM_MODEL": "new", "ALAN_REALITY_DEFENDER_API_KEY": "", "JWT_SECRET": "s"}
    old_names.adopt_old_env(env)
    assert env["BUDDY_LLM_MODEL"] == "new" and env["BUDDY_REALITY_DEFENDER_API_KEY"] == ""


def test_the_old_start_command_with_an_old_setting(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ALAN_", "BUDDY_"))}
    env.update(ALAN_DATABASE_URL=f"sqlite:///{(tmp_path / 'x.db').as_posix()}", ALAN_WHISPER_MODEL="tiny.en", PYTHONUTF8="1")
    code = ("from alan.main import app; from buddy.config import get_properties as g; "
            "import buddy.main; assert app is buddy.main.app; print(g().database_url, g().speech.whisper_model)")
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == [env["ALAN_DATABASE_URL"], "tiny.en"]


@pytest.mark.parametrize("old, new", [
    ("/api/alan/sessions/1/status", "/api/buddy/sessions/1/status"),
    ("/api/alan/media/alan/alan_x.wav", "/api/buddy/media/alan/alan_x.wav"),   # the file name is not touched
    ("/api/admin/alan/policies", "/api/admin/buddy/policies"),
    ("/api/admin/get_alan_ai_models", "/api/admin/get_buddy_ai_models"),
    ("/api/challenges/alan_interview/active", "/api/challenges/buddy_interview/active"),
    ("/api/alan_interview/5/mode", "/api/buddy_interview/5/mode"),
    ("/api/alanis", "/api/alanis"),
    ("/admin/alan/sessions", "/admin/alan/sessions"),
])
def test_old_addresses(old, new):
    assert old_names.current_path(old) == new


def test_an_old_address_reaches_the_same_route():
    from buddy.main import app

    client = TestClient(app)
    assert client.get("/api/alan/_ping").json() == client.get("/api/buddy/_ping").json() == {"success": True, "data": {"ok": True}}


def test_a_media_link_saved_before_the_rename_opens(tmp_path, monkeypatch):
    from buddy.main import app
    from buddy.security import sign_media_url
    from buddy.services.buddy.media_service import MediaService

    monkeypatch.setattr(MediaService, "root", lambda self: tmp_path)
    (tmp_path / "s1").mkdir()
    (tmp_path / "s1" / "answer.wav").write_bytes(b"RIFFold")
    signed = sign_media_url("/api/alan/media/s1/answer.wav")
    assert signed.startswith("/api/buddy/media/s1/answer.wav?exp=")
    client = TestClient(app)
    for url in (signed, signed.replace("/api/buddy/", "/api/alan/")):   # also a link handed out earlier
        assert client.get(url).content == b"RIFFold"


def test_a_voice_recorded_with_the_old_script_keeps_its_transcript():
    from buddy.services.buddy import voice_clone as vc

    assert "I'm Alan" in vc.guide_text_read("I agree to Alan speaking with it")
    assert vc.guide_text_read(vc.CONSENT_CHECKBOX_TEXT) == vc.GUIDE_TEXT and "I'm Buddy" in vc.GUIDE_TEXT


def test_a_job_queued_before_the_rename_finds_its_handler():
    from buddy import queues
    from buddy.services.buddy.post_session_pipeline_service import process_post_session_job

    old = "alan.services.alan.post_session_pipeline_service:process_post_session_job"
    assert queues._import_dotted(old) is process_post_session_job


def test_every_service_the_api_names_can_be_loaded():
    from buddy.api._services import SERVICE_REFS, service_class

    assert all(service_class(name) for name in SERVICE_REFS)


def test_the_demo_challenges_already_in_a_database_are_retitled_not_added_again(tmp_path):
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{(tmp_path / 's.db').as_posix()}", "PYTHONUTF8": "1"}
    code = """
from sqlalchemy import func, select, update
from buddy.db import db_session, init_db
from buddy.models.platform import Dv2Challenge as C
from scripts.seed import seed
init_db(); seed()
with db_session() as s:
    before = s.scalar(select(func.count()).select_from(C))
    s.execute(update(C).values(challenge_name=func.replace(C.challenge_name, "Buddy", "Alan")))
seed()
with db_session() as s:
    left = s.scalar(select(func.count()).select_from(C).where(C.challenge_name.like("%Alan%")))
    print(before, s.scalar(select(func.count()).select_from(C)), left)
"""
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=90)
    assert out.returncode == 0, out.stderr
    before, after, old_titles = map(int, out.stdout.split()[-3:])
    assert before == after >= 5 and old_titles == 0
