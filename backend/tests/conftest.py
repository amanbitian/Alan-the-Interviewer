"""Test-session defaults (set before `buddy` is imported).

The parity suite compares against production behaviour, so the whole test
session runs in `production` fidelity mode unless a test switches it. Tests of
the fidelity-gated fixes use the `improved_mode` fixture.
"""
import os

os.environ.setdefault("BUDDY_FIDELITY_MODE", "production")
os.environ.setdefault("BUDDY_LLM_WARM_UP", "false")
# Contract tests opt into AMD explicitly. The general suite uses its existing
# fake providers even when the operator's .env enables the GPU gateway.
os.environ.setdefault("BUDDY_LLM_RUNTIME", "default")
# Tests never touch the real voice store (data/voices) or import real voices.
import tempfile  # noqa: E402

# Tests never touch the real database either. This is set, not defaulted: before it was here, a test file that
# ran without test_api_smoke.py in the same process wrote its rows into data/alan.db.
os.environ["BUDDY_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp(prefix='buddy-db-test-')}/alan.db"
os.environ.setdefault("BUDDY_VOICE_STORE_DIR", tempfile.mkdtemp(prefix="buddy-voices-test-"))
os.environ.setdefault("BUDDY_VOICE_IMPORT_LEGACY", "false")
# Candidate code runs only in Docker on Windows (the app refuses to run it
# unjailed there), so test the runner the way main.py runs it. These tests
# still need Docker Desktop to be running.
if os.name == "nt":
    os.environ.setdefault("BUDDY_TECH_SANDBOX", "docker")

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _tables_exist():
    """The throwaway database starts empty."""
    from buddy.db import init_db

    init_db()


@pytest.fixture
def improved_mode(monkeypatch):
    """Run one test with BUDDY_FIDELITY_MODE=improved."""
    from buddy import config

    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "improved")
    config.get_properties.cache_clear()
    yield config.get_properties()
    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "production")
    config.get_properties.cache_clear()
# faster-whisper is installed locally, and "auto" would then transcribe every
# test's placeholder audio with a real model. Tests run on the client
# transcript; the speech-to-text tests switch the provider on themselves.
os.environ.setdefault("BUDDY_STT_PROVIDER", "client")
os.environ.setdefault("BUDDY_WHISPER_PRELOAD", "false")
