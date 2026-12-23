"""Dry test: every dataset scenario can be set up in Buddy and lands on the intended track. No GPU.

  python evaluation/dataset/dry_setup_check.py

Runs Buddy in-process on a throwaway database (FastAPI TestClient, model calls
replaced by a stand-in), and for each of the 77 scenarios creates the
candidate, uploads the résumé, creates the challenge with the scenario's Buddy
configuration, assigns it and opens a session, exactly as run_live.py does.
Checks the session's interview type against the scenario's track, and that the
dataset candidate gives an answer to a few typical questions.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
tmp = Path(tempfile.mkdtemp(prefix="buddy-dry-"))
os.environ.update(BUDDY_DATABASE_URL=f"sqlite:///{(tmp / 'dry.db').as_posix()}", BUDDY_DATA_DIR=str(tmp),
                  BUDDY_AUTH_DISABLED="true", BUDDY_DISABLE_SWEEPER="true", BUDDY_FIDELITY_MODE="improved",
                  BUDDY_LLM_WARM_UP="false", BUDDY_LLM_BASE_URL="http://127.0.0.1:9/v1", BUDDY_STT_PROVIDER="client",
                  BUDDY_WHISPER_PRELOAD="false", BUDDY_JOB_WORKERS="0", BUDDY_LLM_RUNTIME="default")
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "evaluation"))

EXPECTED_TYPE = {"technical_interview": "technical_interview", "domain_expertise_screen": "domain_expertise_screen",
                 "background": "non_technical_authenticity_screen"}


def main():
    from buddy.db import init_db

    init_db()
    from scripts.seed import seed

    seed()
    from buddy.services.buddy.brain import brain_llm_client as blc

    def stand_in(self, args):
        return blc.BrainCallResult(text="{}", usage=blc.TokenUsage(inputTokens=0, outputTokens=0), latencyMs=0,
                                   model="stand-in", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = stand_in
    from fastapi.testclient import TestClient

    from buddy.main import app
    from harness.candidate import make_candidate
    from run_live import identity, prepare, request

    scenarios = [json.loads(line) for line in (HERE / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if line]
    ok, problems = 0, []
    with TestClient(app) as c:
        admin = identity(c, userId=1, admin=True)
        for sc in scenarios:
            try:
                prepared = prepare(c, admin, sc, "dry")
                cand = identity(c, userId=prepared["userId"], admin=False)
                session = request(c, "POST", "/api/buddy/sessions", cand,
                                  json={"trackChallengeId": prepared["trackChallengeId"], "consentSigned": True})
                got = session.get("interviewType")
                want = EXPECTED_TYPE[sc["track"]]
                person = make_candidate(sc)
                sample = [person.answer(q) for q in ("Which city are you joining from today?",
                                                     "Tell me about the kind of work you do in your current role.",
                                                     sc["datasetAnswers"][0]["question"])]
                if got != want:
                    problems.append({"id": sc["id"], "problem": f"interview type {got}, expected {want}"})
                elif not all(sample) or sample[2] != sc["datasetAnswers"][0]["answer"]:
                    problems.append({"id": sc["id"], "problem": "dataset candidate did not give its own answer", "sample": sample})
                else:
                    ok += 1
            except Exception as err:  # noqa: BLE001
                problems.append({"id": sc["id"], "problem": repr(err)[:300]})
    print(json.dumps({"scenarios": len(scenarios), "ok": ok, "problems": problems[:15], "problemCount": len(problems)},
                     indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
