"""Run synthetic interviews from a scenario file against a running Buddy.

  python evaluation/run_live.py --scenarios evaluation/scenarios/regression.jsonl --out data/eval-regression-1

Buddy must already be running (default http://127.0.0.1:18100) on its own test
database, with the model gateway up. Nothing here starts or loads models.

For every scenario it creates the candidate, résumé, challenge and assignment,
opens a session, answers every question with the synthetic candidate
(harness/candidate.py), completes the interview, waits for scoring and saves:

  <out>/scenarios.jsonl        the scenarios that ran
  <out>/sessions.json          scenario id -> session id
  <out>/<id>-results.json      every reply with its round-trip time, checks, the reviewer report
  <out>/<id>-transcript.txt    the reviewer transcript

Then run evaluation/analyze.py on <out>.
Options: --concurrency N (interviews at once, default 3), --only id1,id2,
--spoken-first (first answer as synthesised speech through Whisper; Windows only),
--url, --tag (makes candidate e-mails unique when reusing a database).
"""
from __future__ import annotations

import argparse
import base64
import json
import struct
import subprocess
import sys
import time
import traceback
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "backend"))
from harness.candidate import make_candidate  # noqa: E402
from scenarios import load, resume  # noqa: E402


def now():
    return datetime.now(timezone.utc).isoformat()


def request(client, method, path, headers=None, **kwargs):
    response = client.request(method, path, headers=headers, **kwargs)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:400]}") from error
    payload = response.json()
    if not payload.get("success"):
        raise RuntimeError(f"{method} {path}: {payload}")
    return payload["data"]


def identity(client, **body):
    return {"Authorization": "Bearer " + request(client, "POST", "/api/local/login", json=body)["token"]}


def wait_for(check, condition, seconds):
    deadline = time.monotonic() + seconds
    value = None
    while time.monotonic() < deadline:
        value = check()
        if condition(value):
            return value
        time.sleep(1)
    raise TimeoutError(f"More than {seconds}s waiting: {value}")


def speech(out: Path, text: str, name: str) -> str:
    path, wave = out / f"{name}-spoken-input.txt", out / f"{name}-spoken.wav"
    path.write_text(text, encoding="utf-8")
    child = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "synthesize.ps1"),
                            "-TextFile", str(path), "-WaveFile", str(wave)], capture_output=True, text=True, timeout=35)
    if child.returncode:
        raise RuntimeError(child.stderr[-600:] or child.stdout[-600:])
    return base64.b64encode(wave.read_bytes()).decode()


def fixture_png():
    def chunk(kind, value):
        return struct.pack("!I", len(value)) + kind + value + struct.pack("!I", zlib.crc32(kind + value))
    rows = b"".join(b"\x00" + b"\x88\xcc\xdd" * 32 for _ in range(32))
    return base64.b64encode(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
                            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")).decode()


def prepare(client, admin, case, tag):
    # Dataset scenarios carry their own résumé text and parsed roles.
    text = case.get("resumeText") or resume(case)
    experiences = case.get("experiences") or [
        {"company": case["company"], "title": case["role"], "description": case["claim"], "starts_at": "2023-01"}]
    person = request(client, "POST", "/api/local/candidates", admin, json={
        "email": f"{case['id'].lower()}-{tag}@example.test", "fullName": case["name"], "yearsOfExperience": case["years"],
        "country": "India", "parsedResumeData": {"experience_years": case["years"], "experiences": experiences}})
    user_id = person["userId"]
    request(client, "POST", f"/api/local/candidates/{user_id}/resume", admin,
            files={"file": ("resume.txt", text.encode(), "text/plain")})
    challenge = request(client, "POST", "/api/local/challenges", admin, json={
        "challengeName": f"Eval {case['id']}", "jobTitle": case["role"], "jobDescription": case["jd"],
        "challengeDuration": 35, "alanConfiguration": case["config"]})
    assignment = request(client, "POST", "/api/local/assignments", admin,
                         json={"challengeId": challenge["challengeId"], "userId": user_id})
    return {"id": case["id"], "userId": user_id, "trackChallengeId": assignment["trackChallengeId"]}


WEAK_CODE = 'def is_balanced(s):\n    return s.count("(") == s.count(")")\n'
GOOD_PY = '''def is_balanced(s):
    stack = []
    match = {')': '(', ']': '[', '}': '{'}
    for x in s:
        if x in '([{':
            stack.append(x)
        elif not stack or stack.pop() != match[x]:
            return False
    return not stack
'''


def coding_flow(api, say, results, reply, person):
    state = lambda: api("GET", "/tech/state")["current"]  # noqa: E731
    for _ in range(150):  # deep dive + any question-bank discussion before coding
        current = state()
        if current["type"] == "coding":
            break
        reply = say(person.answer((reply.get("nextTurn") or {}).get("contentText") or ""))
    else:
        raise RuntimeError("Did not reach coding")
    section = current["sectionId"]
    if person.persona in ("vague", "weak", "partial"):
        say("I will just loop through it and check the brackets.")
        results["checks"]["weakRun"] = api("POST", "/tech/run", json={"sectionId": section, "language": "python", "code": WEAK_CODE})
        reply = say("I'm done, I think it works.")
    else:
        say("Can the input be an empty string?")
        say("I will use a stack of unmatched openings. A closer must match the latest opening. I reject a mismatched or "
            "empty stack and require the stack to be empty at the end. This is O(n) time and O(n) space.")
        for snippet in (GOOD_PY[:35], GOOD_PY[:110], GOOD_PY):
            api("POST", "/tech/snapshot", json={"sectionId": section, "language": "python", "code": snippet, "keystrokes": len(snippet)})
        time.sleep(1.75)
        results["checks"]["pythonRun"] = api("POST", "/tech/run", json={"sectionId": section, "language": "python", "code": GOOD_PY})
        reply = say("I'm done. I verified the empty, properly nested and interleaved cases. Time and extra space are both O(n).")
    for _ in range(12):
        if state()["type"] == "candidate_questions":
            say("What does the team work on?")
            return say("No more questions, thanks.")
        if (reply.get("nextTurn") or {}).get("awaiting") == "interview_complete":
            return reply
        question = ((reply.get("nextTurn") or {}).get("contentText") or "").lower()
        if "stream" in question:
            reply = say("I would process the stream in chunks and carry the unmatched opening stack across chunks. For one bracket type a counter is enough.")
        elif "position" in question or "index" in question:
            reply = say("I would store each opening character with its index; an unmatched closer reports its own index, leftovers report the earliest one.")
        else:
            reply = say(person.answer(question) if person.persona != "strong" else "That's all from me on this problem.")
    raise RuntimeError("Coding interview did not reach candidate questions")


def run_one(url, out, case, prepared, spoken_first):
    cid = case["id"]
    results = {"scenario": case, "measurements": [], "checks": {}, "errors": []}
    path = out / f"{cid}-results.json"
    person = None
    with httpx.Client(base_url=url, trust_env=False, timeout=120) as c:
        candidate = identity(c, userId=prepared["userId"], admin=False)
        admin = identity(c, userId=1, admin=True)
        try:
            created = time.time()
            session = request(c, "POST", "/api/buddy/sessions", candidate,
                              json={"trackChallengeId": prepared["trackChallengeId"], "consentSigned": True})
            sid = results["sessionId"] = session["sessionId"]
            base, reviewer = f"/api/buddy/sessions/{sid}", f"/api/buddy/review/sessions/{sid}"
            api = lambda method, endpoint, **kw: request(c, method, base + endpoint, candidate, **kw)  # noqa: E731

            def say(answer, wave=None):
                t = time.perf_counter()
                reply = api("POST", "/utterance", json={"audio": wave, "mimeType": "audio/wav"}) if wave else \
                    api("POST", "/turns", json={"transcriptText": answer})
                nt = reply.get("nextTurn") or {}
                results["measurements"].append({"kind": "audio" if wave else "text", "ms": round((time.perf_counter() - t) * 1000),
                                                "reply": nt.get("contentText"), "awaiting": nt.get("awaiting"),
                                                "candidateText": answer, "serverTranscript": reply.get("transcript")})
                return reply

            api("POST", "/consent", json={"recordingConsent": True})
            api("POST", "/device-check", json={"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True})
            api("POST", "/network_telemetry", json={"timestamp": now(), "uploadSpeed": 60, "downloadSpeed": 140, "ping": 13, "packetLoss": 0})
            if case["track"] == "technical_interview":
                for name, endpoint, body in (
                        ("liveness", "/liveness", {"challengeType": "face_presence", "clientResult": {"detected": True, "confidence": 0.95, "framing": "ok", "inFrame": True}}),
                        ("faceSnapshot", "/face_snapshot", {"image": fixture_png(), "mimeType": "image/png", "capturedAt": now()})):
                    try:
                        results["checks"][name] = api("POST", endpoint, json=body)
                    except Exception as error:  # noqa: BLE001
                        results["checks"][name] = {"error": str(error)}
            status = wait_for(lambda: api("GET", "/status"), lambda s: s["planReady"] or s["planFailed"], 2400)
            results["planReadySeconds"] = round(time.time() - created, 2)
            results["interviewType"] = status["interviewType"]
            if not status["planReady"]:
                raise RuntimeError(f"Plan failed: {status}")
            for attempt in range(4):  # "temporarily unavailable, try again" (e.g. a cold code runner): try again
                try:
                    opening = api("POST", "/start")["turn"]
                    break
                except RuntimeError as err:
                    if "503" not in str(err) or attempt == 3:
                        raise
                    results.setdefault("startRetries", []).append(str(err)[:200])
                    time.sleep(15)
            results["opening"] = opening.get("contentText")
            person = make_candidate(case)
            intro = case.get("intro") or person.answer(results["opening"] or "")
            wave = speech(out, intro, cid) if spoken_first else None
            reply = say(intro, wave)
            if case["track"] == "technical_interview":
                reply = coding_flow(api, say, results, reply, person)
            else:
                for _ in range(45):
                    turn = reply.get("nextTurn") or {}
                    if reply.get("completeAvailable") or turn.get("awaiting") == "interview_complete":
                        break
                    question = turn.get("contentText") or ""
                    reply = say(person.answer(question) if question else "I'm ready to continue. Please repeat the last question.")
                else:
                    results["errors"].append("The interview did not close on its own after 45 answers.")
            results["closedByBuddy"] = bool(reply.get("completeAvailable") or (reply.get("nextTurn") or {}).get("awaiting") == "interview_complete")
            post = time.time()
            api("POST", "/complete")
            final = wait_for(lambda: api("GET", "/status"), lambda s: s["status"] in ("completed", "failed"), 1800)
            results["finalStatus"], results["recommendedAction"] = final["status"], final.get("recommendedAction")
            results["scoringSeconds"] = round(time.time() - post, 2)
            report = wait_for(lambda: request(c, "GET", reviewer + "/report", admin),
                              lambda r: (r.get("report") or {}).get("narrativeStatus") != "generating", 900)
            results["report"] = report.get("report")
            if case["track"] == "technical_interview":
                results["tech"] = request(c, "GET", reviewer + "/tech", admin)
            try:
                results["timing"] = request(c, "GET", f"/api/local/sessions/{sid}/audio_timing", admin)
            except Exception as error:  # noqa: BLE001
                results["timing"] = {"error": str(error)}
            turns = request(c, "GET", reviewer + "/transcript", admin)["turns"]
            lines = [f"{case['role']} | {case['persona']} | {case['name']} | session {sid}", ""]
            for t in turns:
                text = t["questionText"] if t["role"] == "interviewer" else t["answerText"]
                if text:
                    lines += [f"{t['sequenceNum']:02d}  {'Buddy' if t['role'] == 'interviewer' else case['name']}", text, ""]
            (out / f"{cid}-transcript.txt").write_text("\n".join(lines), encoding="utf-8")
        except Exception as error:  # noqa: BLE001
            results["errors"].append(f"{type(error).__name__}: {error}")
            print(cid, traceback.format_exc(), flush=True)
        finally:
            if person is not None and getattr(person, "trace", None) is not None:
                results["candidateTrace"] = person.trace  # which dataset answer was given to which question
            path.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
            print(cid, results.get("finalStatus"), results.get("recommendedAction"), results["errors"], flush=True)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:18100")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--tag", default=datetime.now().strftime("%Y%m%d%H%M%S"))
    ap.add_argument("--spoken-first", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = load(args.scenarios)
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    (out / "scenarios.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    with httpx.Client(base_url=args.url, trust_env=False, timeout=60) as c:
        admin = identity(c, userId=1, admin=True)
        prepared = {case["id"]: prepare(c, admin, case, args.tag) for case in cases}
    sessions = {}
    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        for case, res in zip(cases, pool.map(lambda case: run_one(args.url, out, case, prepared[case["id"]], args.spoken_first), cases)):
            sessions[case["id"]] = res.get("sessionId")
    (out / "sessions.json").write_text(json.dumps(sessions, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
