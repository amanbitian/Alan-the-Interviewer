"""B11 (STT provider "auto"), P5.2 (backups) and P5.4 (Prometheus /metrics)."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import textwrap
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _subprocess(tmp_path: Path, script: str, extra_env: dict | None = None, args: list[str] | None = None):
    env = {
        **os.environ,
        "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'alan.db'}",
        "BUDDY_DATA_DIR": str(tmp_path / "data"),
        "BUDDY_SKIP_SEED": "1",
        "BUDDY_LLM_BASE_URL": "http://127.0.0.1:9/v1",
        "PYTHONPATH": str(BACKEND),
        **(extra_env or {}),
    }
    cmd = [sys.executable, *(args or ["-c", textwrap.dedent(script)])]
    proc = subprocess.run(cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-6000:]
    return proc.stdout


# ── B11: STT provider ────────────────────────────────────────────────────────
@pytest.fixture
def stt(monkeypatch):
    from buddy import config
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    def configure(provider: str, installed: bool):
        monkeypatch.setenv("BUDDY_STT_PROVIDER", provider)
        monkeypatch.setattr(SpeechToTextService, "is_whisper_installed", staticmethod(lambda: installed))
        config.get_properties.cache_clear()
        return SpeechToTextService()

    yield configure
    monkeypatch.undo()
    config.get_properties.cache_clear()


@pytest.mark.parametrize(
    "provider,installed,expected",
    [
        ("auto", True, "whisper"),
        ("auto", False, "client"),
        ("whisper", True, "whisper"),
        ("whisper", False, "client"),
        ("client", True, "client"),
        ("client", False, "client"),
        ("AUTO", True, "whisper"),
    ],
)
def test_b11_effective_provider(stt, provider, installed, expected):
    svc = stt(provider, installed)
    assert svc.effective_provider() == expected
    assert svc.is_enabled() is (expected == "whisper")
    assert svc.provider() == ("whisper" if expected == "whisper" else "browser")


def test_b11_default_is_auto():
    from buddy.config import SpeechConfig

    env = os.environ.pop("BUDDY_STT_PROVIDER", None)
    try:
        assert SpeechConfig().stt_provider == "auto"
    finally:
        if env is not None:
            os.environ["BUDDY_STT_PROVIDER"] = env


def test_b11_client_mode_never_transcribes(stt):
    svc = stt("client", True)
    assert svc.transcribe(b"audio", "audio/webm") is None


def test_b11_auto_uses_whisper_when_available(stt, monkeypatch):
    svc = stt("auto", True)

    class _Seg:
        text = " hello world "

    class _Model:
        def transcribe(self, path, **kw):
            assert Path(path).read_bytes() == b"audio"
            return [_Seg()], None

    monkeypatch.setattr(svc, "_get_model", lambda: _Model())
    out = svc.transcribe(b"audio", "audio/webm")
    assert out["text"] == "hello world" and out["provider"] == "whisper"


def test_b11_health_reports_effective_provider(tmp_path):
    script = r'''
        import json
        from buddy.db import init_db
        init_db()
        from fastapi.testclient import TestClient
        from buddy.main import app
        stt = TestClient(app).get("/api/local/health").json()["data"]["stt"]
        print("@@" + json.dumps(stt))
    '''
    for configured in ("auto", "client", "whisper"):
        out = _subprocess(tmp_path, script, {"BUDDY_STT_PROVIDER": configured})
        stt = json.loads(out.split("@@")[-1])
        assert stt["configuredProvider"] == configured
        expected = "whisper" if configured != "client" and stt["whisperAvailable"] else "client"
        assert stt["provider"] == expected, stt


# ── P5.2: backups ────────────────────────────────────────────────────────────
def test_backup_helpers(tmp_path):
    from scripts.backup import backup_media, backup_sqlite, prune, sqlite_path_from_url

    assert sqlite_path_from_url("sqlite:////abs/alan.db") == Path("/abs/alan.db")
    assert sqlite_path_from_url("sqlite:///rel/alan.db") == Path("rel/alan.db")
    assert sqlite_path_from_url("sqlite:///a%20b/alan.db") == Path("a b/alan.db")
    assert sqlite_path_from_url("sqlite://") is None
    assert sqlite_path_from_url("mysql+pymysql://u:p@h/db") is None

    src = tmp_path / "src.db"
    live = sqlite3.connect(src)
    live.execute("PRAGMA journal_mode=WAL")
    live.execute("CREATE TABLE t (x INTEGER)")
    live.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(100)])
    live.commit()
    # Uncommitted work in an open connection is not in the backup; committed
    # WAL pages are.
    live.execute("INSERT INTO t VALUES (999)")
    dest = backup_sqlite(src, tmp_path / "out" / "buddy-20261030T000000Z.db")
    live.rollback()
    live.close()
    copy = sqlite3.connect(dest)
    assert copy.execute("SELECT COUNT(*), MAX(x) FROM t").fetchone() == (100, 99)
    copy.close()

    media = tmp_path / "media"
    (media / "s1" / "tts").mkdir(parents=True)
    (media / "s1" / "tts" / "a.wav").write_bytes(b"RIFF")
    tar_path = backup_media(media, tmp_path / "out" / "media-20261030T000000Z.tar.gz")
    with tarfile.open(tar_path) as tar:
        assert "media/s1/tts/a.wav" in tar.getnames()

    out = tmp_path / "out"
    old = time.time() - 20 * 86400
    for name in ("buddy-20260101T000000Z.db", "media-20260101T000000Z.tar.gz", "notes.txt"):
        (out / name).write_text("x")
        os.utime(out / name, (old, old))
    assert prune(out, 0) == []  # retention 0 = keep everything
    removed = sorted(p.name for p in prune(out, 14))
    assert removed == ["buddy-20260101T000000Z.db", "media-20260101T000000Z.tar.gz"]
    assert (out / "notes.txt").exists() and dest.exists() and tar_path.exists()


def test_backup_cli(tmp_path):
    data = tmp_path / "data"
    (data / "media" / "s1").mkdir(parents=True)
    (data / "media" / "s1" / "r.webm").write_bytes(b"VID")
    init = r'''
        from buddy.db import init_db, db_session
        init_db()
        from buddy.models.platform import UserListV4
        with db_session() as s:
            s.add(UserListV4(email="a@b.test"))
        print("ready")
    '''
    _subprocess(tmp_path, init)
    backups = data / "backups"
    backups.mkdir()
    stale = backups / "buddy-20250101T000000Z.db"
    stale.write_text("old")
    os.utime(stale, (time.time() - 30 * 86400,) * 2)
    out = _subprocess(tmp_path, "", {"BUDDY_BACKUP_RETENTION_DAYS": "14"}, args=["-m", "scripts.backup"])
    assert "database:" in out and "media:" in out and "pruned:" in out, out
    assert not stale.exists()
    dbs = list(backups.glob("buddy-*.db"))
    assert len(dbs) == 1
    assert sqlite3.connect(dbs[0]).execute("SELECT email FROM user_list_v4").fetchall() == [("a@b.test",)]
    tars = list(backups.glob("media-*.tar.gz"))
    assert len(tars) == 1 and "media/s1/r.webm" in tarfile.open(tars[0]).getnames()
    # A second run in the same second does not overwrite the first.
    _subprocess(tmp_path, "", args=["-m", "scripts.backup", "--no-media"])
    assert len(list(backups.glob("buddy-*.db"))) == 2


# ── P5.4: Prometheus /metrics ────────────────────────────────────────────────
_SAMPLE_RE = re.compile(r'^[a-zA-Z_:][a-zA-Z0-9_:]*(\{([a-zA-Z_][a-zA-Z0-9_]*="([^"\\]|\\.)*",?)*\})? [0-9.eE+-]+$')


def test_prometheus_text_format():
    from buddy import metrics

    metrics.record_turn(outcome="gap_test_success", durationMs=1500)
    metrics.record_turn(outcome="gap_test_success", durationMs=200_000)
    metrics.record_session_event('weird "name"\nwith\\slash')
    metrics.record_plan_generation_failure("gap_test_reason")
    text = metrics.prometheus_text()
    lines = text.splitlines()
    assert text.endswith("\n")
    for line in lines:
        if line.startswith("#"):
            assert re.match(r"^# (HELP|TYPE) [a-zA-Z_:][a-zA-Z0-9_:]* .+$", line), line
        else:
            assert _SAMPLE_RE.match(line), line
    assert "# TYPE ve_alan_turn_count counter" in lines
    assert 've_alan_turn_count{outcome="gap_test_success"} 2' in lines
    assert 've_alan_plan_generation_failure_count{arg0="gap_test_reason"} 1' in lines
    assert 've_alan_session_event_count{arg0="weird \\"name\\"\\nwith\\\\slash"} 1' in lines
    # Histogram: cumulative buckets, +Inf == count, sum present.
    assert "# TYPE ve_alan_turn_seconds histogram" in lines
    buckets = [
        (m.group(1), int(m.group(2)))
        for m in (re.match(r've_alan_turn_seconds_bucket\{le="([^"]+)"\} (\d+)$', ln) for ln in lines)
        if m
    ]
    counts = [c for _, c in buckets]
    assert counts == sorted(counts) and buckets[-1][0] == "+Inf"
    count = int(next(ln.split()[-1] for ln in lines if ln.startswith("ve_alan_turn_seconds_count ")))
    assert buckets[-1][1] == count >= 2
    assert dict(buckets)["300.0"] - dict(buckets)["120.0"] >= 1  # the 200 s observation
    assert any(ln.startswith("ve_alan_turn_seconds_sum ") for ln in lines)
    # The JSON snapshot keeps its shape.
    snap = metrics.snapshot()
    assert snap["counters"]["ve_alan_turn_count{outcome=gap_test_success}"] == 2


def test_metrics_endpoint():
    from fastapi.testclient import TestClient

    from buddy import metrics
    from buddy.main import app

    metrics.record_brain_call(callType="gap_test_m4", provider="ollama", latencyMs=120)
    r = TestClient(app).get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain") and "version=0.0.4" in r.headers["content-type"]
    assert 've_alan_brain_call_count{callType="gap_test_m4",provider="ollama"} 1' in r.text
    assert "ve_alan_brain_call_seconds_bucket" in r.text
    # Not swallowed by the SPA fallback, and the JSON snapshot route still works.
    assert TestClient(app).get("/api/buddy/_metrics").json()["success"] is True
