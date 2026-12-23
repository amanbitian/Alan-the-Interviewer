"""Live end-of-turn check: the real interview room in Chromium, with a recorded voice
as the microphone, against two Buddy servers on the dual-GPU gateway (127.0.0.1:18090).

  py evaluation/latency/live_endpointing.py            (Python with Playwright)

"before" = BUDDY_ADAPTIVE_ENDPOINTING=false and BUDDY_INSTANT_ACK=false (the original rule),
"after"  = both on (the defaults). Same candidate, same four spoken answers:

  A1 a complete answer
  A2 a 1.3 s thinking pause mid-sentence      (must NOT end the turn)
  A3 a 2.2 s pause, then the candidate goes on (the turn ends; the rest must be merged)
  A4 a complete answer

The microphone is Windows speech (Zira) over a faint hiss, fed through getUserMedia. The
browser voice is replaced by a stand-in that "speaks" at 2.6 words/s, so Buddy's lines and
the filler take the same time in both runs. Times are page clock (performance.now()).
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "live-endpointing"
GATEWAY = "http://127.0.0.1:18090"
CASE = "AT-067"

ANSWERS = [
    ("A1 complete", [
        "In my current role I lead evaluation for search and assistant quality. I own the offline metrics, "
        "the human rating program and the launch reviews for ranking and generation changes."]),
    ("A2 thinking pause 1.3 s", [
        "To separate ranking from generation I would first freeze the retrieved passages and",
        1.3,
        "then compare answers built from oracle context with answers from the live retriever. "
        "That shows how much of the drop comes from retrieval."]),
    ("A3 pause 2.2 s then resumes", [
        "I would track groundedness with an audited sample every week.",
        2.2,
        "And I would add a paired comparison so that small regressions show up before launch."]),
    ("A4 complete", [
        "The biggest risk is a metric that moves for reasons users never notice, so I pair automatic "
        "metrics with a small human audit and study the slices where they disagree."]),
]
SPEECH_TEST = "I am ready to start my interview"

INIT = r"""
(() => {
  const log = (e) => { (window.__log = window.__log || []).push(e); };
  window.__log = [];
  window.__buddyCaptureDebug = (d) => log({ ev: 'gap', t: performance.now(), ...d });
  let ctx = null, dest = null;
  const ensure = () => {
    if (ctx) return;
    ctx = new AudioContext();
    dest = ctx.createMediaStreamDestination();
    const buf = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * 0.004;   // room hiss
    const n = ctx.createBufferSource(); n.buffer = buf; n.loop = true; n.connect(dest); n.start();
  };
  const realGum = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (c) => {
    ensure();
    const tracks = [];
    if (c && c.video) tracks.push(...(await realGum({ video: c.video })).getVideoTracks());
    if (c && c.audio) tracks.push(dest.stream.getAudioTracks()[0].clone());
    return new MediaStream(tracks);
  };
  navigator.mediaDevices.getDisplayMedia = async () => {
    const cv = document.createElement('canvas'); cv.width = 640; cv.height = 360;
    const g = cv.getContext('2d'); g.fillStyle = '#334'; g.fillRect(0, 0, 640, 360);
    const s = cv.captureStream(1);
    const t = s.getVideoTracks()[0];
    const gs = t.getSettings.bind(t);
    t.getSettings = () => ({ ...gs(), displaySurface: 'monitor' });
    return s;
  };
  window.__say = async (b64) => {
    ensure();
    await ctx.resume();
    const bytes = Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0));
    const audio = await ctx.decodeAudioData(bytes.buffer);
    const src = ctx.createBufferSource(); src.buffer = audio; src.connect(dest);
    const t0 = performance.now();
    src.start();
    await new Promise((r) => (src.onended = r));
    return { start: t0, end: performance.now() };
  };
  // Browser voice stand-in: 2.6 words/s, onstart after 60 ms.
  const synth = window.speechSynthesis;
  let current = null;
  synth.speak = (u) => {
    const words = u.text.trim().split(/\s+/).length;
    const t = performance.now();
    log({ ev: 'tts', text: u.text, t });
    const a = setTimeout(() => { u.onstart && u.onstart(new Event('start')); }, 60);
    const b = setTimeout(() => { current = null; log({ ev: 'ttsEnd', text: u.text, t: performance.now() }); u.onend && u.onend(new Event('end')); }, 60 + (words / 2.6) * 1000);
    current = { u, a, b };
  };
  synth.cancel = () => {
    if (!current) return;
    const { u, a, b } = current; current = null;
    clearTimeout(a); clearTimeout(b);
    log({ ev: 'ttsCancel', text: u.text, t: performance.now() });
    u.onerror && u.onerror(new Event('error'));
  };
  synth.resume = () => undefined;
  synth.getVoices = () => [];
  // when each listener starts (one audio graph per capture) and when its recorder stops
  const realSrc = AudioContext.prototype.createMediaStreamSource;
  AudioContext.prototype.createMediaStreamSource = function (st) { log({ ev: 'capStart', t: performance.now() }); return realSrc.call(this, st); };
  const realStop = MediaRecorder.prototype.stop;
  MediaRecorder.prototype.stop = function () { log({ ev: 'recStop', t: performance.now(), state: this.state }); return realStop.call(this); };
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === 'string' ? input : input.url;
    const path = url.split('?')[0];
    let info = null;
    if (init && init.method === 'POST' && /\/(utterance|turns)$/.test(path)) {
      let b = {};
      try { b = JSON.parse(init.body); } catch (e) { /* not JSON */ }
      info = { ack: Boolean(b.clientAcknowledged), sup: b.supersedesAnswerToTurnId || null, answers: b.answersTurnId || null,
               endedAt: b.endedAt || null, wall: Date.now() };
      log({ ev: 'submit', path, t: performance.now(), ...info });
    }
    const r = await realFetch(input, init);
    if (info) {
      const t = performance.now();
      r.clone().json().then((j) => log({ ev: 'reply', t, status: r.status,
        transcript: (j.data && j.data.transcript) || null,
        next: (j.data && j.data.nextTurn && j.data.nextTurn.contentText) || null })).catch(() => log({ ev: 'reply', t, status: r.status }));
    }
    return r;
  };
})();
"""


def synth(text: str, path: Path) -> None:
    txt = path.with_suffix(".txt")
    txt.write_text(text, encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(ROOT / "evaluation" / "synthesize.ps1"), str(txt), str(path)], check=True)


def build_wav(parts, work: Path, name: str) -> tuple[str, list[float]]:
    """Speech segments and pauses (seconds) → one WAV (base64) and each pause's start (s)."""
    frames, params, pauses, at = b"", None, [], 0.0
    for i, part in enumerate(parts):
        if isinstance(part, (int, float)):
            pauses.append(at)
            frames += b"\x00\x00" * int(params.framerate * part)
            at += part
            continue
        seg = work / f"{name}-{i}.wav"
        if not seg.exists():
            synth(part, seg)
        with wave.open(str(seg)) as w:
            params = w.getparams()
            raw = w.readframes(w.getnframes())
        # trim SAPI's trailing silence so "end of audio" is the end of speech
        samples = memoryview(raw).cast("h")
        last = len(samples) - 1
        while last > 0 and abs(samples[last]) < 300:
            last -= 1
        raw = raw[: (last + 1) * 2]
        frames += raw
        at += (last + 1) / params.framerate
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams(params)
        w.writeframes(frames)
    return base64.b64encode(buf.getvalue()).decode(), pauses


def api(client, method, path, headers=None, **kw):
    r = client.request(method, path, headers=headers, **kw)
    r.raise_for_status()
    body = r.json()
    if not body.get("success"):
        raise RuntimeError(f"{method} {path}: {body}")
    return body["data"]


def start_buddy(port: int, label: str, extra: dict) -> tuple[subprocess.Popen, Path]:
    work = OUT / label
    work.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": GATEWAY,
           "BUDDY_AMD_PROJECT": f"buddy-live-endpointing-{label}", "BUDDY_AUTH_DISABLED": "true",
           "BUDDY_DATABASE_URL": f"sqlite:///{(work / 'alan.db').as_posix()}", "BUDDY_DATA_DIR": str(work / "media"),
           "BUDDY_DISABLE_SWEEPER": "true", "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning",
           "BUDDY_AMD_SUPPRESS_THINKING": "true", "BUDDY_REALITY_DEFENDER_API_KEY": "", "HF_HUB_OFFLINE": "1",
           "BUDDY_BIND_HOST": "127.0.0.1", "BUDDY_FIDELITY_MODE": "improved", "PYTHONUTF8": "1",
           "PYTHONPATH": str(ROOT / "backend"), **extra}
    proc = subprocess.Popen([str(ROOT / ".venv-win" / "Scripts" / "python.exe"), "-m", "uvicorn", "buddy.main:app",
                             "--host", "127.0.0.1", "--port", str(port), "--no-access-log"], cwd=ROOT / "backend",
                            env=env, stdout=open(work / "buddy.log", "a", encoding="utf-8"), stderr=subprocess.STDOUT)
    for _ in range(150):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/local/health", timeout=5, trust_env=False).status_code == 200:
                return proc, work
        except httpx.HTTPError:
            pass
        time.sleep(2)
    proc.terminate()
    raise RuntimeError(f"Buddy on {port} did not start; see {work / 'buddy.log'}")


def prepare(url: str, tag: str) -> dict:
    scen = {json.loads(l)["id"]: json.loads(l) for l in
            (ROOT / "evaluation" / "dataset" / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l}
    case = scen[CASE]
    with httpx.Client(base_url=url, trust_env=False, timeout=180) as c:
        admin = {"Authorization": "Bearer " + api(c, "POST", "/api/local/login", json={"userId": 1, "admin": True})["token"]}
        experiences = case.get("experiences") or [{"company": case["company"], "title": case["role"],
                                                   "description": case["claim"], "starts_at": "2023-01"}]
        person = api(c, "POST", "/api/local/candidates", admin, json={
            "email": f"live-endpointing-{tag}@example.test", "fullName": case["name"],
            "yearsOfExperience": case["years"], "country": "India",
            "parsedResumeData": {"experience_years": case["years"], "experiences": experiences}})
        uid = person["userId"]
        api(c, "POST", f"/api/local/candidates/{uid}/resume", admin,
            files={"file": ("resume.txt", (case.get("resumeText") or case["claim"]).encode(), "text/plain")})
        ch = api(c, "POST", "/api/local/challenges", admin, json={
            "challengeName": f"Live endpointing {tag}", "jobTitle": case["role"], "jobDescription": case["jd"],
            "challengeDuration": 35, "alanConfiguration": case["config"]})
        asg = api(c, "POST", "/api/local/assignments", admin, json={"challengeId": ch["challengeId"], "userId": uid})
        cand = api(c, "POST", "/api/local/login", json={"userId": uid, "admin": False})
    return {"trackChallengeId": asg["trackChallengeId"], "auth": {"token": cand["token"], "userId": uid, "admin": False}}


def run_room(url: str, prep: dict, voice: dict, label: str) -> dict:
    events_out = OUT / label / f"events-{int(time.time())}.json"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"])
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.add_init_script(INIT)
        page.add_init_script(f"localStorage.setItem('alan.auth.candidate', {json.dumps(json.dumps(prep['auth']))});")
        page.goto(f"{url}/interview/{prep['trackChallengeId']}")
        page.get_by_text("I understand this interview").click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_text("I consent to audio and video recording").click()
        page.get_by_text("I consent to face snapshots").click()
        page.get_by_role("button", name="Agree and continue").click()
        page.get_by_role("button", name="I heard it").click()
        page.get_by_role("button", name="Share screen").click()
        for attempt in range(3):
            page.get_by_role("button", name="Start" if attempt == 0 else "Try again", exact=True).click()
            page.wait_for_timeout(300)
            page.evaluate("b => __say(b)", voice["test"][0])
            try:
                page.get_by_text("Heard:").wait_for(timeout=60000)
                break
            except Exception:  # noqa: BLE001
                continue
        page.get_by_role("button", name="Continue", exact=True).click()
        start_btn = page.get_by_role("button", name="Start interview")
        start_btn.wait_for(timeout=600000)
        page.wait_for_function("() => { const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('Start interview')); return b && !b.disabled; }", timeout=600000)
        start_btn.click()

        def wait_question(after: float) -> dict:
            """Buddy's next spoken line (not a filler) has finished."""
            # A long line is spoken in chunks: wait for the last one, then 0.7 s of quiet.
            ev = page.wait_for_function(
                """(after) => {
                     const L = window.__log || [], F = ['Okay.','Mm-hm.','Right.'];
                     const ends = L.filter(e => e.ev==='ttsEnd' && e.t > after && !F.includes(e.text.trim()));
                     if (!ends.length) return null;
                     const last = ends[ends.length - 1];
                     // the next chunk starts in the same millisecond: use log order, not time
                     if (L.slice(L.indexOf(last) + 1).some(e => e.ev==='tts')) return null;
                     return performance.now() - last.t > 700 ? last : null;
                   }""", arg=after, timeout=300000, polling=100)
            return ev.json_value()

        results = []
        q = wait_question(0)
        for (name, _parts) in ANSWERS:
            page.wait_for_timeout(900)          # a natural beat before answering
            b64, pauses = voice[name]
            said = page.evaluate("b => __say(b)", b64)
            # wait for the reply to this answer (and any merged continuation) to be spoken
            q = wait_question(said["end"])
            results.append({"answer": name, "audioStart": said["start"], "audioEnd": said["end"],
                            "pauseStarts": [said["start"] + s * 1000 for s in pauses], "questionEnd": q["t"]})
        log = page.evaluate("() => window.__log")
        browser.close()
    events_out.write_text(json.dumps({"results": results, "log": log}, indent=1), encoding="utf-8")
    return {"results": results, "log": log}


def _wall(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000


def analyse(run: dict) -> list[dict]:
    rows, log = [], run["log"]
    fillers = {"Okay.", "Mm-hm.", "Right."}
    for r in run["results"]:
        window = [e for e in log if r["audioStart"] < e["t"] <= r["questionEnd"] + 1]
        submits = [e for e in window if e["ev"] == "submit"]
        replies = [e for e in window if e["ev"] == "reply"]
        tts = [e for e in window if e["ev"] == "tts"]
        first = submits[0] if submits else None
        # the speech that the first submit ended: the last speech end before it
        ends = [p for p in r["pauseStarts"] if first and p < first["t"]]
        speech_end = ends[-1] if ends and first and first["t"] < r["audioEnd"] else r["audioEnd"]
        cut_mid = bool(first and first["t"] < r["audioEnd"])
        question = next((e for e in tts if e["text"].strip() not in fillers and e["t"] > (first or {"t": 0})["t"]), None)
        filler = next((e for e in tts if e["text"].strip() in fillers), None)
        sound = min([e["t"] for e in tts if e["t"] > speech_end] or [float("nan")])
        rows.append({
            "answer": r["answer"],
            "endedMidAnswer": cut_mid,
            "submits": len(submits),
            "continuationMerged": any(s["sup"] for s in submits),
            "clientAcknowledged": any(s["ack"] for s in submits),
            "waitAfterSpeechMs": round(first["t"] - speech_end) if first else None,
            "firstSoundMs": round(sound - speech_end) if sound == sound else None,
            "filler": filler["text"] if filler else None,
            "questionMs": round(question["t"] - speech_end) if question else None,
            "questionAfterAnswerEndMs": round(question["t"] - r["audioEnd"]) if question else None,
            "serverMs": [round(rp["t"] - s["t"]) for s, rp in zip(submits, replies)],
            "transcripts": [rp.get("transcript") for rp in replies],
            "nextQuestion": (question or {}).get("text", "")[:90],
            # the capture's own view at each silence over 1 s: [wait rule, wait ms, voiced ms]
            "gaps": [[g["kind"], g["quietMs"], g["voicedMs"]] for g in window if g["ev"] == "gap"],
            # where the room's voice detector put the end of speech, against the real end (ms)
            "detectorEndVsSpeechEndMs": (round(first["t"] - (first["wall"] - _wall(first["endedAt"])) - speech_end)
                                         if first and first.get("endedAt") else None),
        })
    return rows


def main() -> None:
    global ANSWERS
    OUT.mkdir(parents=True, exist_ok=True)
    httpx.get(GATEWAY + "/api/health", timeout=5, trust_env=False).raise_for_status()
    work = OUT / "voice"
    work.mkdir(exist_ok=True)
    voice = {"test": build_wav([SPEECH_TEST], work, "test")}
    for i, (name, parts) in enumerate(ANSWERS):
        voice[name] = build_wav(parts, work, f"a{i + 1}")
    summary = {}
    args = sys.argv[1:]
    if "--pause-repeat" in args:        # the borderline case only: A2 five times
        args.remove("--pause-repeat")
        ANSWERS = [ANSWERS[1]] * 5
    if "--pairs" in args:               # A2 right after A1 (where the cuts were seen), four times
        args.remove("--pairs")
        ANSWERS = [ANSWERS[0], ANSWERS[1]] * 4
    only = args or ["before", "after"]
    for label, port, extra in [("before", 18111, {"BUDDY_ADAPTIVE_ENDPOINTING": "false", "BUDDY_INSTANT_ACK": "false"}),
                               ("after", 18110, {})]:
        if label not in only:
            continue
        proc, _ = start_buddy(port, label, extra)
        try:
            url = f"http://127.0.0.1:{port}"
            prep = prepare(url, f"{label}-{int(time.time())}")
            rows = analyse(run_room(url, prep, voice, label))
            summary[label] = rows
            for row in rows:
                print(label, json.dumps(row), flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
    (OUT / f"summary-{'-'.join(only)}-{len(ANSWERS)}.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
