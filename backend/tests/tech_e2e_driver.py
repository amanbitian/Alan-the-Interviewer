"""Subprocess driver for test_tech_e2e.py: one full Buddy Tech interview through
the HTTP API on a throwaway database, with the LLM unreachable so every
deterministic path (fast paths, fallbacks, policy, scoring rules) is used.
Prints one JSON object with what the test asserts on."""
import json
import os
import sys
import tempfile
import time

tmp = tempfile.mkdtemp(prefix="buddy-tech-e2e-")
os.environ.update(
    BUDDY_DATABASE_URL=f"sqlite:///{tmp}/alan.db",
    BUDDY_DATA_DIR=tmp,
    BUDDY_DISABLE_SWEEPER="true",
    BUDDY_LLM_WARM_UP="false",
    BUDDY_LLM_BASE_URL="http://127.0.0.1:9/v1",
    BUDDY_LLM_BACKGROUND_MAX_WAIT_S="0",
    # Polish on: with the model unreachable it fails in the background, and the
    # plan must still be ready at once.
    BUDDY_TECH_M1_LLM="true",
    BUDDY_TECH_OBSERVER_LLM="false",
    BUDDY_FIDELITY_MODE="improved",
)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from buddy.main import app  # noqa: E402

out: dict = {"turns": []}


def ok(r):
    assert r.status_code in (200, 202), (str(r.request.url), r.status_code, r.text[:500])
    return r.json()["data"]


SCENARIO = sys.argv[1] if len(sys.argv) > 1 else "coding"

with TestClient(app) as c:
    H = {"Authorization": "Bearer " + ok(c.post("/api/local/login", json={"userId": 1}))["token"]}
    chals = {ch["challengeId"]: ch for ch in ok(c.get("/api/local/challenges"))}
    name = "L4 technical screen" if SCENARIO == "screen" else "L4 coding"
    a = next(x for x in ok(c.get("/api/local/assignments", params={"userId": 1})) if name in chals[x["challengeId"]]["challengeName"])
    sid = ok(c.post("/api/buddy/sessions", json={"trackChallengeId": a["trackChallengeId"], "consentSigned": True}, headers=H))["sessionId"]
    t_plan = time.time()
    for _ in range(100):
        st = ok(c.get(f"/api/buddy/sessions/{sid}/status", headers=H))
        if st["planReady"] or st["planFailed"]:
            break
        time.sleep(0.2)
    out["interviewType"], out["planReady"] = st["interviewType"], st["planReady"]
    out["planReadySeconds"] = round(time.time() - t_plan, 2)
    ok(c.post(f"/api/buddy/sessions/{sid}/consent", json={"recordingConsent": True}, headers=H))
    ok(c.post(f"/api/buddy/sessions/{sid}/device-check", json={"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True}, headers=H))
    out["opening"] = ok(c.post(f"/api/buddy/sessions/{sid}/start", headers=H))["turn"]["contentText"]

    def state():
        return ok(c.get(f"/api/buddy/sessions/{sid}/tech/state", headers=H))["current"]

    def say(text):
        nt = ok(c.post(f"/api/buddy/sessions/{sid}/turns", json={"transcriptText": text}, headers=H))["nextTurn"]
        cur = state()
        out["turns"].append({"you": text, "buddy": (nt or {}).get("contentText"), "silent": bool((nt or {}).get("silent")), "section": cur["sectionId"], "phase": cur["phase"], "awaiting": (nt or {}).get("awaiting")})
        return nt

    def write_and_run(run=True):
        cur = state()
        from buddy.tech.problem_bank import load_problem

        code = load_problem(cur["problem"]["id"])["referenceSolution"]["python"]
        ok(c.post(f"/api/buddy/sessions/{sid}/tech/snapshot", json={"sectionId": cur["sectionId"], "language": "python", "code": code}, headers=H))
        if run:
            time.sleep(1.6)
            r = ok(c.post(f"/api/buddy/sessions/{sid}/tech/run", json={"sectionId": cur["sectionId"], "language": "python", "code": code}, headers=H))
            out.setdefault("runs", []).append([r["passed"], r["total"]])

    say("I'm a backend engineer with six years of Python experience at a fintech company.")
    if SCENARIO == "screen":
        out["sections"] = []
        # Distinct answers, as a real candidate gives: Buddy treats an answer that
        # repeats an earlier one as a non-answer and stops probing it.
        answers = [
            "In my last role I ran a payments service where we used async IO for the request path and a separate worker "
            "process pool for CPU heavy reconciliation, and we measured p99 latency to decide when to move work off the loop.",
            "The ledger API took a client request key, so a retried call returned the original response instead of posting twice.",
            "Settlement files arrived late from two banks, so we added a holding table and matched them in a nightly job.",
            "Our first version kept everything in one Postgres instance, which was fine until month end reporting slowed it.",
            "Monitoring was a Grafana board with error rates per merchant and a pager alert on duplicate postings.",
            "Growth would hit the single writer first, so I would shard the ledger by merchant before anything else.",
            "I would start from the change log of that deploy and compare which endpoints got slower against the old build.",
            "Rolling back is cheap for us, so I would revert first and debug the slow build on a canary afterwards.",
            "Traces from the slow requests usually show whether time goes to the database, a downstream call or our code.",
            "For a slow query I read the execution plan first to see whether it scans the whole table.",
            "A composite index on merchant and created date turned a nine second report into a sub second one.",
            "Indexes cost write time and disk, so on the hottest insert table we kept only two of them.",
            "We wrapped the transfer in one transaction at read committed and retried on serialization failures.",
            "Sometimes the problem was the application issuing one query per row, which batching fixed immediately.",
        ]
        for i in range(40):
            cur = state()
            if cur["type"] not in ("tech_discussion", "experience_deep_dive"):
                break
            out["sections"].append(cur["sectionId"])
            if len(out["sections"]) == 2:
                say("Can I get a hint?")
            say(answers[i % len(answers)])
        say("No more questions, thanks.")
        ok(c.post(f"/api/buddy/sessions/{sid}/complete", headers=H))
        for _ in range(300):
            st = ok(c.get(f"/api/buddy/sessions/{sid}/status", headers=H))
            if st["status"] in ("completed", "failed"):
                break
            time.sleep(0.2)
        rv = ok(c.get(f"/api/buddy/review/sessions/{sid}/tech", headers=H))
        out["finalStatus"] = st["status"]
        out["scoredTypes"] = sorted({s["type"] for s in rv["report"]["sections"]})
        out["dimensions"] = sorted({
            item.split(".", 1)[1] for item in rv["report"]["gradingProvenance"]["missingRatings"]
        })
        out["gradingStatus"] = rv["report"]["gradingStatus"]
        out["editor"] = any(t.get("phase") in ("code", "test") for t in out["turns"])
        print("E2E_RESULT " + json.dumps(out))
        sys.exit(0)
    out["warmupProblem"] = state()["problem"]["id"]
    say("Can the string be empty?")
    say("I'd use a stack: push openings, pop on a closing bracket and check it matches, and the stack must be empty at the end. That's O(n) time and O(n) space.")
    write_and_run()
    say("okay so the pop happens when we see a closer")
    say("I think I'm done.")
    say("I'd keep indices on the stack and report the first mismatch.")
    say("That's all from me on this one.")
    cur = state()
    out["mainSection"], out["mainProblem"] = cur["sectionId"], cur["problem"]["id"]
    out["hint"] = (ok(c.post(f"/api/buddy/sessions/{sid}/tech/hint", headers=H))["turn"] or {}).get("contentText")
    write_and_run(run=False)
    # Policy tick at the section deadline: Buddy moves on without being asked.
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewState

    with db_session() as s:
        row = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == sid)).first()
        ts = dict(row.tech_state)
        ts["sectionStartedAt"] -= 40 * 60_000
        row.tech_state = ts
    time.sleep(1.6)
    tick = ok(c.post(f"/api/buddy/sessions/{sid}/tech/tick", json={}, headers=H))
    out["tickTurn"] = (tick["turn"] or {}).get("contentText")
    out["afterTick"] = tick["state"]["current"]["sectionId"]
    say("What does the team work on?")
    say("No more questions, thanks.")
    ok(c.post(f"/api/buddy/sessions/{sid}/complete", headers=H))
    for _ in range(300):
        st = ok(c.get(f"/api/buddy/sessions/{sid}/status", headers=H))
        if st["status"] in ("completed", "failed"):
            break
        time.sleep(0.2)
    out["finalStatus"], out["recommendedAction"] = st["status"], st["recommendedAction"]
    rv = ok(c.get(f"/api/buddy/review/sessions/{sid}/tech", headers=H))
    out["decision"] = rv["decision"] and {k: rv["decision"][k] for k in ("hireLevel", "weightedScore", "rulesApplied", "provenance")}
    out["gradingReport"] = {k: rv["report"][k] for k in ("gradingStatus", "weightedScore", "hireLevel", "rulesApplied")}
    out["hiddenRuns"] = [[r["passed"], r["total"]] for r in rv["runs"] if r["kind"] == "hidden"]
    out["hints"] = [[h["level"], h["trigger"]] for h in rv["hints"]]
    out["timelineVia"] = [(e["payload"] or {}).get("via") for e in rv["timeline"] if e["event"] == "tech.turn"]
    out["reviewDetail"] = c.get(f"/api/buddy/review/sessions/{sid}", headers=H).status_code

print("E2E_RESULT " + json.dumps(out))
