"""Diagrams for the security, reliability, observability and testing chapters."""
from __future__ import annotations

from figures import fig
from lib.svg import D, sequence


@fig("trust_boundaries", "Trust boundaries and what crosses them",
     "Red dashed lines are trust boundaries. Everything from a browser is untrusted (audio, text, code, files); everything a "
     "model returns is untrusted text; candidate code is untrusted and executable. Alan validates or contains each crossing. "
     "Loopback binding is the outer boundary of the default deployment.",
     "security.py, api/auth.py, main.py size limit, tech/sandbox.py, brain_llm_client.py résumé loopback rule")
def _tb():
    d = D(780, 380)
    d.region(10, 10, 210, 360, "Untrusted: browsers", "risk")
    d.box(25, 45, 180, 50, "candidate", "browser", sub="audio, answers, code, files", size=10)
    d.box(25, 115, 180, 50, "admin / reviewer", "browser", sub="config, prompts, voice", size=10)
    d.box(25, 185, 180, 50, "anyone on the network", "risk", sub="blocked by loopback bind", size=10)
    d.region(250, 10, 300, 360, "Trusted core: Alan process", "api")
    d.box(265, 40, 270, 50, "edge checks", "warn", sub="size limit · CORS (localhost) · JWT · admin dep", size=10)
    d.box(265, 105, 270, 50, "DTO validation + owner checks", "warn", sub="pydantic caps · own-record rule (Round 7)", size=10)
    d.box(265, 170, 270, 50, "model output handling", "warn", sub="schemas · parts decided in code · quotes verified", size=10)
    d.box(265, 235, 270, 50, "signed media / audio URLs", "warn", sub="HMAC-SHA256 + expiry, no token in URL", size=10)
    d.box(265, 300, 270, 50, "secrets at startup", "warn", sub="refuse default/short JWT_SECRET with auth on", size=10)
    d.region(580, 10, 190, 360, "Contained / external", "ext")
    d.box(595, 45, 160, 60, "Docker sandbox", "risk", sub="untrusted code\nno network", size=10)
    d.box(595, 125, 160, 60, "model gateway", "model", sub="loopback; output\nis untrusted text", size=10)
    d.box(595, 205, 160, 60, "voice server", "model", sub="loopback", size=10)
    d.box(595, 285, 160, 60, "hosted APIs (opt.)", "ext", sub="only with keys;\nnot for résumés", size=10)
    for y in (70, 140, 210):
        d.arrow((205, y), (265, y if y < 200 else 130), color="#b91c1c", dashed=True)
    for y in (75, 155, 235, 315):
        d.arrow((535, y if y < 300 else 325), (595, y), color="#64748b")
    return d.svg()


@fig("signed_url", "Signed, expiring media links",
     "Media and audio URLs carry an expiry time and an HMAC-SHA256 signature over the path and expiry, computed with a key "
     "derived from ALAN_MEDIA_SECRET (else from JWT_SECRET). The media route recomputes the signature and compares it in "
     "constant time. No login token appears in the URL, so a leaked URL expires and grants nothing else.",
     "security.py sign_media_path, media_signature, verify_media_signature; api/media.py")
def _su():
    return sequence([("Reviewer UI", "browser"), ("Alan API", "api"), ("security.py", "risk"), ("Media files", "store")], [
        (0, 1, "GET report (JWT in header)"),
        (1, 2, "sign_media_path(path, ttl)"),
        (2, 1, "?exp=…&sig=HMAC(key, path|exp)", "dash"),
        (1, 0, "report with signed URLs", "dash"),
        (0, 1, "GET /api/alan/media/<path>?exp&sig (no JWT)"),
        (1, 2, "verify: exp > now and compare_digest"),
        (1, 3, "read file"),
        (1, 0, "200 audio/jpeg … or 403", "dash"),
    ], width=780)


@fig("recovery_map", "Failure and recovery map",
     "Each failure (left) and the mechanism that contains it (right). Solid: automatic recovery; dashed: graceful degradation "
     "(the interview or page keeps working with less). Items are from the code and the log rounds that introduced them.",
     "queues.py, locks.py, brain_llm_client.py, amd_runtime.py, answer_continuation.py, voice_clone.py, resume/workspace.py")
def _rm():
    d = D(780, 420)
    rows = [("process crash mid-job", "orphan reset + stranded-session re-enqueue", False),
            ("second process on same port", "background starts only when serving", False),
            ("model server errors", "retry + circuit breaker per lane", False),
            ("GPU gateway down at start", "start anyway; Health shows unavailable", True),
            ("premature end of answer", "answer continuation rollback", False),
            ("duplicate answer submit", "answersTurnId + lease lock", False),
            ("voice server down", "204 → browser voice", True),
            ("TTS fails mid-stream", "abort; never store a cut clip", False),
            ("résumé model unavailable", "partial report, redo next time", True),
            ("malformed evidence item", "drop item (report survives)", True),
            ("stale in-progress session", "24 h sweeper → abandoned", False)]
    for i, (f, r, degr) in enumerate(rows):
        y = 10 + i * 37
        d.box(10, y, 300, 30, f, "risk", size=10)
        d.box(430, y, 340, 30, r, "warn" if degr else "ok", size=10)
        d.arrow((310, y + 15), (430, y + 15), dashed=degr, color="#64748b")
    return d.svg()


@fig("test_pyramid", "The test suite by kind (test functions defined)",
     "Counts are test function definitions found by the inventory script (parametrised tests expand to more cases: the suite "
     "reports 1,633 passed and 379 skipped). Parity tests compare the Python port with the original TypeScript on generated "
     "inputs and are skipped when that repository is absent. Evaluation harnesses sit outside pytest.",
     "docs/masterclass/source/generated/inventory.json; log.md Round 13 (pass counts)")
def _tp():
    d = D(780, 300)
    d.raw('<polygon points="390,20 560,140 220,140" fill="#ede9fe" stroke="#7c3aed"/>')
    d.text(390, 100, "end-to-end / scenario: 38 tests in 8 files", 10.5, weight="600")
    d.raw('<polygon points="220,145 560,145 640,205 140,205" fill="#e0f2fe" stroke="#0369a1"/>')
    d.text(390, 175, "parity vs TypeScript: 216 tests in 44 files (skipped without the TS repo)", 10.5, weight="600")
    d.raw('<polygon points="140,210 640,210 740,280 40,280" fill="#dcfce7" stroke="#15803d"/>')
    d.text(390, 245, "unit and component: 1,068 tests in 56 files", 11, weight="600")
    d.box(600, 20, 170, 100, "outside pytest", "note", sub="evaluation/: live runs,\ngrader replay, latency,\nload, résumé bench", size=10)
    return d.svg()


@fig("observability", "Signals Alan emits and where to read them",
     "Logs, metrics, traces and audits each answer different questions. Correlation is by session id: there is no distributed "
     "trace id, so following one turn across the API, a job and a model call means joining on session id and time.",
     "metrics.py (Prometheus text, prefix ve_alan_), llm_call_log_service.py, audit_log_service.py, local_turn_timing_service.py, monitoring service")
def _ob():
    d = D(780, 300)
    src = [("timing marks per turn", "logs (brain.advance.*)"), ("model calls", "alan_llm_calls (latency, queue, error)"),
           ("counters / histograms", "/metrics (Prometheus text)"), ("state changes", "alan_audit_log"),
           ("audio timing per reply", "alan_local_turn_timings"), ("cross-session view", "admin monitoring page")]
    for i, (a, b) in enumerate(src):
        y = 15 + i * 46
        d.box(20, y, 230, 36, a, "default", size=10)
        d.box(300, y, 300, 36, b, "store", size=10)
        d.arrow((250, y + 18), (300, y + 18))
    d.box(630, 110, 140, 80, "operator / reviewer", "browser", sub="Health page,\nmonitoring,\nsession detail", size=10)
    for i in range(6):
        d.arrow((600, 33 + i * 46), (630, 150), color="#cbd5e1")
    return d.svg()
