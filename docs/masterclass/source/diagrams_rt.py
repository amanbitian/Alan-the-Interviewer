"""Diagrams for the technical engine, sandbox, verdicts, speech, voice, résumé and production chapters."""
from __future__ import annotations

import math

from figures import fig
from lib.svg import D, sequence, table_grid, timeline


@fig("tech_turn", "TechBrain: one candidate utterance in a coding section",
     "Deterministic fast paths answer most coding-interview utterances without a model: clarifications from the problem's "
     "approved table, intents (hint, done, repeat, progress, no more). Only free-form answers go to M4-tech, whose proposed "
     "action must be in the policy's allowed list and whose wording is checked for praise and solution leaks.",
     "tech/brain.py _on_candidate, _on_coding, _validate_m4; tech/clarify.py; tech/policy.py allowed_actions")
def _tt():
    d = D(780, 400)
    u = d.box(300, 10, 180, 40, "candidate utterance", "browser", size=11)
    i = d.box(270, 75, 240, 44, "cheap intent detection", "note", sub="hint · done · repeat · progress · no_more", size=10)
    c = d.box(20, 160, 220, 54, "clarification table match", "ok", sub="human-approved answer, ms", size=10)
    p = d.box(280, 160, 220, 54, "policy: allowed_actions", "service", sub="by section type and phase", size=10)
    tmp = d.box(540, 160, 220, 54, "template reply", "ok", sub="e.g. progress: Alan never evaluates", size=10)
    m = d.box(280, 245, 220, 54, "M4-tech (live model)", "model", sub="JSON schema: action, utterance, signals", size=10)
    v = d.box(280, 325, 220, 54, "_validate_m4", "warn", sub="action ∈ allowed · no praise · no leak\nfallback on failure", size=9.5)
    d.arrow(u.s, i.n)
    d.arrow(i.at("s", 0.1), c.n, "question"); d.arrow(i.s, p.n, "free-form"); d.arrow(i.at("s", 0.9), tmp.n, "intent")
    d.arrow(p.s, m.n); d.arrow(m.s, v.n)
    d.arrow(v.e, (640, 352), "speak + persist tech_state", via=[(640, 352)], at=(640, 330))
    d.box(560, 245, 200, 54, "tick() every ~5 s", "store", sub="hint · time check · idle · move on", size=10)
    return d.svg()


@fig("hint_ladder", "Hint ladder: when a hint is due and what it costs",
     "Levels 1–4 (nudge, direction, concrete, reveal). A level is due when 'stuck minutes' reach its threshold, at least 2 "
     "minutes after the previous hint; level 3 also fires with ≤ 10 minutes left, level 4 only with ≤ 6 minutes left and "
     "nothing working. The penalty is subtracted from problem solving; a reveal caps it at 2.0.",
     "tech/constants.py HINT_STUCK_MINUTES, DEFAULT_HINT_PENALTY, HINT_*_TIME_LEFT_MIN; tech/policy.py hint_due")
def _hl():
    rows = [["level", "name", "stuck ≥ (min)", "extra trigger", "penalty"],
            ["1", "nudge", "4.0", "—", "0.00"],
            ["2", "direction", "3.0", "—", "−0.25"],
            ["3", "concrete", "3.0", "or ≤ 10 min left and stuck ≥ 1.5", "−0.75"],
            ["4", "reveal", "2.0", "only ≤ 6 min left, nothing working", "−1.50, cap 2.0"]]
    return table_grid(rows, [60, 110, 110, 300, 140], row_h=30,
                      highlight={(1, 4): "ok", (2, 4): "note", (3, 4): "warn", (4, 4): "risk"}, size=10.5)


@fig("problem_rank", "Choosing a coding problem: a lexicographic sort key",
     "choose_from_pool sorts the approved pool by a tuple; Python compares tuples element by element, so an earlier element "
     "always dominates later ones. Pinned problems bypass the sort. The SHA-1 of seed:id gives a stable, per-interview "
     "pseudo-random tie-break.",
     "tech/problem_bank.py choose_from_pool rank()")
def _pr():
    d = D(780, 210)
    keys = [("topic tier", "chosen topic?"), ("topic order", "earlier-listed first"), ("role tier", "role problem near level"),
            ("|difficulty − target|", "closest first"), ("family order", "primary family"), ("specificity", "role listed first"),
            ("level listed", "problem lists level"), ("section topics", "match section"), ("−relevance", "JD×2 + résumé"),
            ("exposure", "least used"), ("sha1(seed:id)", "tie-break")]
    x = 8
    for i, (k, s) in enumerate(keys):
        w = 66
        d.box(x, 40, w, 78, f"{i + 1}", "dark" if i < 4 else "default", size=14)
        d.text(x + w / 2, 135, k, 8.6, weight="600")
        d.text(x + w / 2, 152, s, 8, color="#64748b")
        x += w + 4
    d.text(390, 20, "sorted(pool, key = (k1, k2, …, k11)) — earlier keys dominate", 11, weight="700")
    d.text(390, 190, "dark = keys that most often decide the choice in practice (topics, role, difficulty)", 9.5, color="#475569")
    return d.svg()


@fig("sandbox_layers", "Defence in depth around candidate code",
     "The Docker runner stacks independent limits: no network, a read-only root with a 16 MB tmpfs, 256 MB memory, one CPU, "
     "64 processes, no privilege escalation, and a wall-clock timeout after which the container is force-removed. The local "
     "runner adds rlimits and, on macOS only, sandbox-exec; outside macOS it is refused unless ALAN_TECH_ALLOW_UNJAILED.",
     "tech/sandbox.py _execute, _limits, _unjailed")
def _sb():
    d = D(780, 300)
    layers = [("host: Alan process (never runs candidate code itself)", "api", 0),
              ("docker run --rm --pull=never  (image: python:3.12-alpine / node:20-alpine)", "ext", 1),
              ("--network none  ·  --security-opt no-new-privileges", "risk", 2),
              ("--read-only  ·  --tmpfs /tmp:size=16m  ·  code dir mounted read-only", "warn", 3),
              ("--memory 256m  ·  --cpus 1  ·  --pids-limit 64", "note", 4),
              ("harness: one JSON line per test case; never sees expected outputs", "ok", 5)]
    for t, k, i in layers:
        pad = i * 28
        d.box(20 + pad, 10 + i * 46, 740 - 2 * pad, 38, t, k, size=10 if i > 2 else 10.5)
    return d.svg()


@fig("harness_flow", "Visible runs, hidden tests and grading",
     "The harness calls the candidate's function once per case and prints a JSON line per case, so a timeout still reports "
     "every case that finished. Comparison with expected outputs happens outside the container. Visible tests run "
     "synchronously on Run; hidden and large tests run after the interview in the scoring job against the pinned tests version.",
     "tech/sandbox.py run, _grade, outputs_match; tech/workspace.py run_visible; tech/scoring.py")
def _hf():
    return sequence([("Editor", "browser"), ("Workspace", "service"), ("Sandbox", "risk"), ("Container", "ext"), ("Scoring job", "model")], [
        (0, 1, "Run (code, language)"),
        (1, 1, "size ≤ 60,000 B · 1.5 s gap", "self"),
        (1, 2, "visible tests (pinned version)"),
        (2, 3, "harness + code, timeout 6 s"),
        (3, 2, "JSON line per case (stdout)", "dash"),
        (2, 2, "compare: exact / unordered", "self"),
        (2, 1, "passed/total, first failure", "dash"),
        (1, 0, "results (no expected values leaked)", "dash"),
        ("note", 1, 4, "after the interview"),
        (4, 2, "hidden + hidden_large, 12 s each"),
        (2, 4, "pass rate → caps on 'coding'", "dash"),
    ], width=780)


@fig("m5_tiers", "General-track verdict: tiers combined by maximum severity",
     "Tier 1 is pure code (identity, liveness, turn count, browser events); Tier 2 is the lightweight scorer (location "
     "signals, opening/closing turns, completion; its UNCERTAIN is a location-only finding); Tier 3 applies the rule table "
     "to the scorer's per-claim output. An INCOMPLETE at Tier 1 or 2 skips the rest. The final verdict is the most severe tier "
     "verdict (INCOMPLETE > FAKE > UNCERTAIN > REAL); ERROR and SKIPPED never win; if nothing else remains the result is REAL "
     "(documented fail-open).",
     "services/alan/brain/scoring/m5_tiered_rules.py VERDICT_SEVERITY, max_severity, combine_tiers, pre_llm_aggregate, aggregate")
def _tiers():
    d = D(780, 300)
    t1 = d.box(20, 30, 200, 70, "Tier 1 (code)", "service", sub="identity · liveness\nturn count ≥ 6 · browser", size=10.5)
    t2 = d.box(20, 115, 200, 60, "Tier 2 (lightweight model)", "model", sub="location signals · completion", size=10)
    t3 = d.box(20, 190, 200, 80, "Tier 3 (rules over M5)", "model", sub="first match wins\nFAKE rules before UNCERTAIN\nEV1 · HL1V · HL1C …", size=10)
    mx = d.box(300, 120, 170, 60, "max severity", "dark", sub="ERROR/SKIPPED never win", size=11)
    for t in (t1, t2, t3):
        d.arrow(t.e, mx.w_)
    sev = [("INCOMPLETE", "warn", 4), ("FAKE", "risk", 3), ("UNCERTAIN", "note", 2), ("REAL", "ok", 1)]
    for i, (n, k, r) in enumerate(sev):
        d.box(530, 20 + i * 62, 120, 46, n, k, sub=f"severity {r}", size=10.5)
    routes = ["incomplete flow", "fraud ops review", "recruiter review", "proceed"]
    for i, r in enumerate(routes):
        d.box(665, 26 + i * 62, 105, 34, r, "ext", size=9)
        d.arrow((650, 43 + i * 62), (665, 43 + i * 62), color="#94a3b8")
    d.arrow(mx.e, (530, 150))
    d.arrow(t1.at("e", 0.2), t3.at("e", 0.2), "INCOMPLETE → skip later tiers", via=[(255, 44), (255, 206)], color="#b45309", dashed=True, at=(258, 250))
    return d.svg()


@fig("fraud_stack", "Fraud stack (M5 v4) on the general track",
     "Each layer is enabled by its prompt row or key. Location runs by default; the image checks need a vision model "
     "(ALAN_LLM_VISION_MODEL); voice analysis needs a Reality Defender key and ffmpeg. A fraud verdict from an image or "
     "voice check makes the session FAKE; a location problem holds a REAL at UNCERTAIN. In this repository the vision, face "
     "and voice paths were verified with fakes only (README).",
     "services/alan/fraud_stack_pipeline.py; brain/tier4/*; brain/scoring/location_v2.py; README.md fraud stack section")
def _fs():
    d = D(780, 290)
    v = d.box(300, 120, 180, 60, "tiered verdict", "dark", size=12)
    layers = [(20, 20, "location v2", "said country vs device/timezone\n(on by default)", "ok"),
              (20, 120, "face verification", "SCRFD + AdaFace ONNX, cosine\nvs profile photo (vision)", "warn"),
              (20, 220, "background (curtain)", "vision model on frames", "warn"),
              (560, 20, "screen recording", "vision on screen snapshots\n(first 2 min, every 10 s)", "warn"),
              (560, 120, "voice analysis", "Reality Defender + ffmpeg\n(off without key)", "risk"),
              (560, 220, "reviewer scorecard", "verdict locked in code,\nmodel snapped back", "browser")]
    for x, y, t, s, k in layers:
        b = d.box(x, y, 200, 56, t, k, sub=s, size=10)
        d.arrow(b.toward(v.cx, v.cy), v.toward(b.cx, b.cy), color="#64748b")
    return d.svg()


@fig("review_flow", "From finished interview to reviewer decision",
     "The post-session job runs the pipeline; on any failure the session is marked FAILED with an audit entry. The reviewer "
     "sees the locked recommendation, per-claim evidence, transcript, media through signed links, the technical tab (code "
     "replay, runs, hints) and records a disposition. A rescore can be requested; dispositions are an append-only history.",
     "post_session_pipeline_service.py; reviewer_service.py; api/alan_review.py; frontend admin/AlanReviewer/*")
def _rf():
    d = D(780, 260)
    steps = [("evidence\nextraction", "model"), ("M5 / domain /\ntech scoring", "model"), ("routing\nengine", "service"),
             ("report\nassembler", "service"), ("interview\nsummary", "model")]
    x = 10
    prev = None
    for t, k in steps:
        b = d.box(x, 30, 120, 56, t, k, size=10.5)
        if prev:
            d.arrow(prev.e, b.w_)
        prev = b
        x += 134
    d.box(690, 30, 80, 56, "status\ncompleted", "ok", size=10)
    d.arrow(prev.e, (690, 58))
    rv = d.box(160, 150, 460, 70, "Reviewer UI (SessionDetail)", "browser",
               sub="report · scorecard · claims & evidence · transcript · recording · tech tab · cost", size=10.5)
    d.arrow((730, 86), rv.e, via=[(730, 185)])
    disp = d.box(20, 160, 110, 50, "disposition", "warn", sub="approve · reject …", size=9.5)
    d.arrow(rv.w_, disp.e)
    d.box(650, 150, 120, 40, "rescore", "ext", size=10)
    return d.svg()
