"""Live check of offline_plan 1.5 on a second Buddy (port 18101): an answer resent for a
question that was already answered must not advance the interview again.

  python evaluation/dataset/idempotency_check.py [AT-067]
"""
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
from run_live import identity, prepare, request, wait_for  # noqa: E402

cid = sys.argv[1] if len(sys.argv) > 1 else "AT-067"
WORK = ROOT / "data" / "eval-idempotency"
WORK.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:18101"
env = {**os.environ, "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": "http://127.0.0.1:18090",
       "BUDDY_AMD_PROJECT": "buddy-idempotency", "BUDDY_AUTH_DISABLED": "true",
       "BUDDY_DATABASE_URL": f"sqlite:///{(WORK / 'alan.db').as_posix()}", "BUDDY_DATA_DIR": str(WORK / "media"),
       "BUDDY_DISABLE_SWEEPER": "true", "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning", "BUDDY_AMD_SUPPRESS_THINKING": "true",
       "BUDDY_REALITY_DEFENDER_API_KEY": "", "HF_HUB_OFFLINE": "1", "BUDDY_BIND_HOST": "127.0.0.1",
       "BUDDY_FIDELITY_MODE": "improved", "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / "backend")}
proc = subprocess.Popen([str(ROOT / ".venv-win" / "Scripts" / "python.exe"), "-m", "uvicorn", "buddy.main:app", "--host",
                         "127.0.0.1", "--port", "18101", "--no-access-log"], cwd=ROOT / "backend", env=env,
                        stdout=open(WORK / "buddy.log", "a", encoding="utf-8"), stderr=subprocess.STDOUT)
ok = True
try:
    for _ in range(120):
        try:
            if httpx.get(URL + "/api/local/health", timeout=5, trust_env=False).status_code == 200:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    scen = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l}
    with httpx.Client(base_url=URL, trust_env=False, timeout=180) as c:
        admin = identity(c, userId=1, admin=True)
        prepared = prepare(c, admin, scen[cid], f"idem-{int(time.time())}")
        cand = identity(c, userId=prepared["userId"], admin=False)
        sid = request(c, "POST", "/api/buddy/sessions", cand, json={"trackChallengeId": prepared["trackChallengeId"],
                                                                    "consentSigned": True})["sessionId"]
        api = lambda m, e, **kw: request(c, m, f"/api/buddy/sessions/{sid}{e}", cand, **kw)  # noqa: E731
        api("POST", "/consent", json={"recordingConsent": True})
        api("POST", "/device-check", json={"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True})
        wait_for(lambda: api("GET", "/status"), lambda s: s["planReady"] or s["planFailed"], 600)
        q1 = api("POST", "/start")["turn"]
        answer = {"transcriptText": "I lead evaluation for search and assistant quality.", "answersTurnId": q1["turnId"]}
        r1 = api("POST", "/turns", json=answer)
        q2 = r1["nextTurn"]
        print("first submit  -> new question", q2["turnId"] != q1["turnId"], "|", q2["contentText"][:80])
        r2 = api("POST", "/turns", json=answer)  # the same answer again (a reload or a retry)
        same = r2["nextTurn"]["turnId"] == q2["turnId"]
        print("resubmit      -> returns the open question, no advance:", same)
        ok &= same and q2["turnId"] != q1["turnId"]
        # two copies of the next answer at the same moment (double send): exactly one advance
        a2 = {"transcriptText": "I'd isolate retrieval from generation with oracle passages and paired comparisons.",
              "answersTurnId": q2["turnId"]}
        with ThreadPoolExecutor(max_workers=2) as ex:
            rs = list(ex.map(lambda _: api("POST", "/turns", json=a2), range(2)))
        ids = {r["nextTurn"]["turnId"] for r in rs}
        print("double send   -> one next question for both:", len(ids) == 1)
        ok &= len(ids) == 1
        import sqlite3

        db = sqlite3.connect(f"file:{(WORK / 'alan.db').as_posix()}?mode=ro", uri=True)
        n = db.execute("select count(*) from alan_interview_turns where session_id=? and role='candidate'", (sid,)).fetchone()[0]
        print("candidate turns stored:", n, "(expected 2)")
        ok &= n == 2
        # without answersTurnId the old behaviour is unchanged (the turn advances)
        r4 = api("POST", "/turns", json={"transcriptText": "Without an id."})
        print("no id         -> advances as before:", r4["nextTurn"]["turnId"] not in ids)
finally:
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
print("IDEMPOTENCY", "PASS" if ok else "FAIL")
