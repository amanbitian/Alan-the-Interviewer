"""Scenario tests for SessionService / OrchestratorService / AbandonStale /
Liveness / FaceSnapshot / NetworkTelemetry against a temp SQLite DB.

The scenarios live in tests/scenarios/buddy_session_scenarios.py and run in ONE
subprocess (so `BUDDY_DATABASE_URL` is bound before `buddy.db` is imported);
each scenario is reported as its own test here.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "scenarios" / "buddy_session_scenarios.py"
NAMES = re.findall(r"^def (scenario_\w+)\(", SCRIPT.read_text(), re.M)


@pytest.fixture(scope="module")
def results() -> dict:
    with tempfile.TemporaryDirectory(prefix="buddy-scenarios-") as tmp:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), tmp], capture_output=True, text=True, timeout=600,
            cwd=str(SCRIPT.parents[2]),
        )
    assert proc.returncode == 0, proc.stderr[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("name", NAMES)
def test_scenario(results, name):
    assert name in results, f"{name} did not run"
    assert results[name] == "ok", results[name]
