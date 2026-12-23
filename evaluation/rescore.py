"""Rescore every interview of a run with the model now on the background lane.

  python evaluation/rescore.py --db <run's alan.db> --media <run's media dir> --out <folder> --tag <name>

Copies the database and media into <out>/rescore-<tag>/ (the original is only
read), starts Buddy on the copy (port 18100; gateway on 18090, which must already
be running), rescores every session through the normal reviewer API, waits,
then saves each verdict, the full report and the background model calls to
<out>/rescore-<tag>.json. Run it two or three times and compare with
scorecard.py to check that verdicts and scores repeat. Port 18100 must be free.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

import httpx

HERE = Path(__file__).resolve().parent
ARGS = __import__("argparse").ArgumentParser(description="Rescore a run with the model now on the background lane: python evaluation/rescore.py --db <run db> --media <run media dir> --out <folder> --tag <name>")
for _a in ("--db", "--media", "--out", "--tag"):
    ARGS.add_argument(_a, required=True)
ARGS = ARGS.parse_args()
RUN_DB, RUN_MEDIA = Path(ARGS.db), Path(ARGS.media)
BACKEND = HERE.parent / "backend"
tag = ARGS.tag
OUT = Path(ARGS.out)
OUT.mkdir(parents=True, exist_ok=True)
work = OUT / f"rescore-{tag}"
if work.exists():
    shutil.rmtree(work)
work.mkdir()
src = sqlite3.connect(f"file:{RUN_DB.as_posix()}?mode=ro", uri=True)
dst = sqlite3.connect(work / "e2e-alan.db")
src.backup(dst)
dst.close()
src.close()
shutil.copytree(RUN_MEDIA, work / "buddy-media")
_db = sqlite3.connect(f"file:{RUN_DB.as_posix()}?mode=ro", uri=True)
sessions = [{"sessionId": sid, "slug": sid} for (sid,) in _db.execute("select id from alan_interview_sessions")]
_db.close()

env = {**os.environ,
       "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": "http://127.0.0.1:18090",
       "BUDDY_AMD_PROJECT": f"buddy-bench-{tag}", "BUDDY_AUTH_DISABLED": "true",
       "BUDDY_DATABASE_URL": f"sqlite:///{(work / 'e2e-alan.db').as_posix()}",
       "BUDDY_DATA_DIR": str(work / "buddy-media"), "BUDDY_DISABLE_SWEEPER": "true",
       "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning", "BUDDY_AMD_SUPPRESS_THINKING": "true",
       "BUDDY_REALITY_DEFENDER_API_KEY": "", "HF_HUB_OFFLINE": "1", "BUDDY_BIND_HOST": "127.0.0.1",
       "PYTHONPATH": str(BACKEND)}
log = (work / "buddy.log").open("w", encoding="utf-8")
buddy = subprocess.Popen([str(HERE.parent / (".venv-win/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")), "-m", "uvicorn", "buddy.main:app", "--host", "127.0.0.1", "--port", "18100",
                         "--no-access-log"], cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)


def tech_session(db, sid):
    row = db.execute("select interview_type from alan_interview_sessions where id=?", (sid,)).fetchone()
    return bool(row) and "tech" in str(row[0] or "")


def call(c, method, path, headers=None, **kw):
    r = c.request(method, path, headers=headers, **kw)
    r.raise_for_status()
    body = r.json()
    if not body.get("success"):
        raise RuntimeError(f"{method} {path}: {body}")
    return body["data"] if "data" in body else body


started = time.time()
try:
    with httpx.Client(base_url="http://127.0.0.1:18100", timeout=60, trust_env=False) as c:
        for _ in range(120):
            try:
                c.get("/api/local/health").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(1)
        else:
            raise RuntimeError("Buddy did not start; see buddy.log")
        admin = {"Authorization": "Bearer " + call(c, "POST", "/api/local/login", json={"userId": 1, "admin": True})["token"]}
        db = sqlite3.connect(f"file:{(work / 'e2e-alan.db').as_posix()}?mode=ro", uri=True)
        submit = dict(db.execute("select id, submit_id from alan_interview_sessions").fetchall())
        result = call(c, "POST", "/api/buddy/review/rescore", admin, json={"submitIds": sorted(submit.values())})
        print("enqueued", result, flush=True)
        deadline = time.time() + 3 * 3600
        while time.time() < deadline:
            states = dict(db.execute("select id, status from alan_interview_sessions").fetchall())
            pending = [s for s, st in states.items() if st not in ("completed", "failed")]
            if not pending:
                break
            time.sleep(10)
        print("scored in", round(time.time() - started), "s", flush=True)
        # the reviewer summary can still be writing; wait for every report to settle
        out = {"tag": tag, "seconds": round(time.time() - started), "sessions": {}}
        for s in sessions:
            sid, slug = s["sessionId"], s["slug"]
            report = {}
            for _ in range(90):
                try:
                    report = (call(c, "GET", f"/api/buddy/review/sessions/{sid}/report", admin) or {}).get("report") or {}
                except Exception as exc:  # noqa: BLE001
                    report = {"error": repr(exc)[:300]}
                    break
                if report.get("narrativeStatus") != "generating":
                    break
                time.sleep(10)
            tech = {}
            if tech_session(db, sid):
                try:
                    tech = call(c, "GET", f"/api/buddy/review/sessions/{sid}/tech", admin)
                except Exception as exc:  # noqa: BLE001
                    tech = {"error": repr(exc)[:300]}
            row = db.execute("select status, recommended_action, recommendation_reason from alan_interview_sessions where id=?",
                             (sid,)).fetchone()
            out["sessions"][slug] = {
                "status": row[0], "recommendedAction": row[1], "reason": row[2],
                "verdict": report.get("finalVerdict") or report.get("verdict") or report.get("hireLevel"),
                "reasons": report.get("finalVerdictReasonBullets") or report.get("reasons"),
                "report": report, "tech": tech,
            }
        rescore_start = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(started - 5))
        out["calls"] = [dict(zip(("callType", "sessionId", "latencyMs", "queueMs", "inputTokens", "outputTokens", "isError",
                                  "errorName", "response"), r))
                        for r in db.execute("select call_type, session_id, latency_ms, queue_ms, input_tokens, output_tokens, "
                                            "is_error, error_name, response from alan_llm_calls where created_at >= ? "
                                            "order by created_at", (rescore_start,))]
        pass
        (OUT / f"rescore-{tag}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                                                               encoding="utf-8")
        for slug, v in out["sessions"].items():
            print(f"{slug:30} {v['status']:10} {v['recommendedAction']} verdict={v['verdict']}", flush=True)
        print(len(out["calls"]), "calls", flush=True)
finally:
    buddy.terminate()
    try:
        buddy.wait(timeout=20)
    except subprocess.TimeoutExpired:
        buddy.kill()
