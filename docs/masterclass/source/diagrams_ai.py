"""Diagrams for the language-model, serving, model-stage and evaluation chapters."""
from __future__ import annotations

from figures import fig
from lib.svg import D, sequence, table_grid, timeline


@fig("transformer_block", "A decoder-only transformer, one block expanded",
     "Tokens become vectors, pass through N identical blocks, and the last vector predicts the next token. Inside a block: "
     "masked multi-head self-attention reads earlier positions; a feed-forward network transforms each position; residual "
     "connections (+) and normalisation keep training stable. Qwen3-8B, the live model, has 36 such blocks (public model card).",
     "Supporting theory (Vaswani et al. 2017; Qwen3 model card). Not Alan code.")
def _tf():
    d = D(780, 400)
    d.box(20, 340, 160, 44, "token ids", "default", sub="e.g. 151,936-word vocab", size=10)
    emb = d.box(20, 260, 160, 50, "embedding + position", "browser", sub="RoPE rotates Q and K", size=10)
    d.arrow((100, 340), emb.s)
    d.region(220, 20, 330, 365, "block ×N  (N = 36 for Qwen3-8B)", "model")
    n1 = d.box(250, 300, 270, 36, "RMSNorm", "default", size=10)
    at = d.box(250, 230, 270, 54, "masked multi-head self-attention", "model", sub="GQA: 32 query heads share 8 KV heads", size=10.5)
    p1 = d.box(370, 196, 30, 26, "+", "dark", size=13)
    n2 = d.box(250, 150, 270, 32, "RMSNorm", "default", size=10)
    ff = d.box(250, 86, 270, 50, "feed-forward (SwiGLU)", "model", sub="per position, most of the parameters", size=10.5)
    p2 = d.box(370, 50, 30, 26, "+", "dark", size=13)
    d.arrow(emb.e, (250, 318), via=[(215, 285), (215, 318)])
    d.arrow(n1.n, at.s); d.arrow(at.n, p1.s); d.arrow(p1.n, n2.s); d.arrow(n2.n, ff.s); d.arrow(ff.n, p2.s)
    d.arrow((535, 318), (400, 209), "residual", via=[(535, 209)], color="#64748b", dashed=True)
    d.arrow((535, 166), (400, 63), "residual", via=[(535, 63)], color="#64748b", dashed=True)
    out = d.box(590, 120, 170, 60, "final norm + LM head", "browser", sub="logits over the vocabulary", size=10)
    sm = d.box(590, 230, 170, 60, "softmax → sample", "note", sub="temperature 0 + seed in\nimproved mode", size=10)
    d.arrow(p2.e, out.w_, via=[(560, 63), (560, 150)])
    d.arrow(out.s, sm.n)
    d.arrow(sm.s, (675, 362), "next token appended", via=[(675, 362)])
    return d.svg()


@fig("attention_matrix", "Causal self-attention: who may look at whom",
     "Rows are query positions, columns key positions. A cell holds the attention weight softmax(q·k/√d) (illustrative "
     "values). The upper triangle is masked to −∞ so a token never sees the future; each row sums to 1. Cost grows with the "
     "square of the sequence length during prefill.",
     "Illustrative numbers; supporting theory")
def _att():
    toks = ["How", "would", "you", "check", "it"]
    rows = [[""] + toks]
    w = [[1.0], [0.3, 0.7], [0.1, 0.4, 0.5], [0.05, 0.15, 0.3, 0.5], [0.05, 0.1, 0.15, 0.4, 0.3]]
    hl = {}
    for i, t in enumerate(toks):
        r = [t]
        for j in range(5):
            if j <= i:
                r.append(f"{w[i][j]:.2f}")
                if w[i][j] >= 0.4:
                    hl[(i + 1, j + 1)] = "browser"
            else:
                r.append("−∞")
                hl[(i + 1, j + 1)] = "ext"
        rows.append(r)
    return table_grid(rows, [90] + [80] * 5, row_h=30, highlight=hl)


@fig("kv_cache", "The KV cache: compute keys and values once, reuse every step",
     "Prefill computes K and V for all prompt tokens in one parallel pass and stores them per layer. Each decode step adds "
     "one column and attends over the whole cache, so a step costs O(n) instead of recomputing O(n²). Memory per token is "
     "2 × layers × KV heads × head size × bytes.",
     "Supporting theory; dimensions from the Qwen3-8B model card")
def _kv():
    d = D(780, 260)
    d.text(390, 16, "one layer's cache (×36 layers); columns = token positions", 10.5, color="#475569")
    for r, name in enumerate(["K", "V"]):
        y = 40 + r * 80
        d.text(30, y + 28, name, 14, weight="700")
        for i in range(14):
            kind = "browser" if i < 9 else ("note" if i < 13 else "muted")
            lab = "p" if i < 9 else ("d" if i < 13 else "…")
            d.box(50 + i * 48, y, 44, 56, lab, kind, size=11, rx=3)
    d.text(260, 200, "prefill: 9 prompt tokens in one pass", 10.5, color="#1e3a8a")
    d.text(560, 200, "decode: +1 column per generated token", 10.5, color="#a16207")
    d.box(150, 220, 480, 34, "8 KV heads × 128 dims × 2 (K,V) × 2 bytes × 36 layers = 144 KiB per token (fp16)", "default", size=10)
    return d.svg()


@fig("prefill_decode", "Prefill is compute-bound, decode is memory-bandwidth-bound",
     "Timeline of one live judgement (illustrative proportions). Prefill processes the whole prompt in parallel and is "
     "limited by arithmetic; a cached prefix (warm-up) skips most of it. Decode emits one token per step and each step "
     "re-reads all weights from VRAM, so tokens/s ≈ bandwidth ÷ model bytes.",
     "Illustrative timing; mechanism from supporting theory; warm-up from evaluator_warm_up.py")
def _pd():
    return timeline(["cold prompt", "warm prefix cache", "with speculative decoding"], [
        (0, 0, 0.9, "prefill 2,000 tok", "browser"), (0, 0.9, 2.4, "decode ~130 tok", "note"),
        (1, 0, 0.15, "pre", "browser"), (1, 0.15, 1.65, "decode ~130 tok", "note"),
        (2, 0, 0.15, "pre", "browser"), (2, 0.15, 0.8, "decode (draft+verify)", "ok")],
        2.6, unit="seconds (illustrative)", ticks=0.2, label_w=190)


@fig("spec_decode", "Speculative decoding: guess cheaply, verify in one pass",
     "A cheap drafter proposes k tokens (Alan's 8B lane: n-gram matches from the prompt and output, `ngram-mod`; the 27B: "
     "the model's own multi-token-prediction head, `draft-mtp`). The large model scores all k in one forward pass and keeps "
     "the longest prefix it agrees with, plus one token of its own. Output is identical to normal greedy decoding.",
     "llama.cpp --spec-type options recorded in log.md Round 6e; mechanism from Leviathan et al. 2023")
def _spec():
    d = D(780, 250)
    d.text(110, 20, "draft k = 4", 11, weight="700")
    toks = [("the", "ok"), ("source", "ok"), ("table", "ok"), ("first", "risk")]
    for i, (t, k) in enumerate(toks):
        d.box(30 + i * 90, 40, 80, 40, t, "note", size=11)
    v = d.box(30, 120, 350, 44, "target model: one forward pass over 4 drafted positions", "model", size=10.5)
    for i, (t, k) in enumerate(toks):
        d.box(30 + i * 90, 190, 80, 40, ("✓ " if k == "ok" else "✗ ") + t, k, size=11)
        d.arrow((70 + i * 90, 80), (70 + i * 90, 120), color="#94a3b8")
        d.arrow((70 + i * 90, 164), (70 + i * 90, 190), color="#94a3b8")
    d.box(400, 190, 90, 40, "+ 'by'", "accent", size=11)
    d.region(520, 30, 250, 200, "result of this step", "ok")
    d.text(645, 75, "3 accepted + 1 corrected", 11.5, weight="700")
    d.text(645, 105, "= 4 tokens for 1 large pass", 11)
    d.text(645, 145, "measured (log.md 6e):", 10.5, color="#14532d")
    d.text(645, 168, "8B 87 → 200 tok/s", 10.5, color="#14532d")
    d.text(645, 190, "27B 32 → 68 tok/s", 10.5, color="#14532d")
    return d.svg()


@fig("llm_call_path", "One BrainLlmClient.call, step by step",
     "Every model call in Alan goes through this path. The live tier (M4, follow-ups, hints, tone checks) gets the fast "
     "model, the fast server and a small context; everything else is background. In the AMD profile background calls queue "
     "in Alan by priority because the background lane serves one request at a time.",
     "services/alan/brain/brain_llm_client.py call, _call_once, _call_acquired, _call_with_retry")
def _path():
    d = D(780, 470)
    steps = [
        (20, "resolve model", "prompt row model → fallback\nALAN_LLM_FAST_MODEL / ALAN_LLM_MODEL", "default"),
        (85, "timeout + retries per call type", "CALL_TIMEOUTS_MS × multiplier (local ×4)\nhot path ≤ 15 s → 1 retry", "default"),
        (150, "circuit breaker open?", "key: local (default) · local:live / local:background\n(AMD) · local:resume → BrainCircuitOpenError", "risk"),
        (215, "admission", "live: live semaphore + mark live in flight\nbackground: wait for live priority window,\nthen background semaphore", "note"),
        (295, "build request", "JSON schema → response_format / format\nthink off · num_ctx fitted · keep_alive", "model"),
        (360, "HTTP POST with retry", "retry 5xx / 429 / network: 200·2ⁿ ms + jitter", "api"),
        (420, "record", "alan_llm_calls trace (bounded writer thread)\nmetrics · breaker reset or failure count", "store"),
    ]
    prev = None
    for y, t, s, k in steps:
        b = d.box(170, y, 440, 52 if y != 215 else 66, t, k, sub=s, size=10.5)
        if prev:
            d.arrow(prev.s, b.n)
        prev = b
    d.box(640, 210, 130, 80, "AMD profile", "model", sub="background calls queue\nin Alan: other calls,\nthen observer/summary,\nthen résumé jobs", size=9.5)
    d.arrow((640, 250), (610, 250), color="#7c3aed")
    d.box(10, 150, 140, 52, "fallback leg", "ext", sub="hosted provider if a\nkey is configured", size=9.5)
    d.arrow((170, 176), (150, 176), color="#64748b", dashed=True)
    return d.svg()


@fig("breaker_states", "Circuit breaker per lane",
     "After ALAN_LLM_CB_THRESHOLD (5) consecutive failures a breaker opens (one key for local calls in the default "
     "profile, one per lane in the AMD profile, a separate key for résumé calls) and calls fail fast with "
     "BrainCircuitOpenError. After ALAN_LLM_CB_WINDOW_MS (30 s) the next is_circuit_open() check half-opens it: the counter "
     "resets and the next call is a probe. One success keeps it closed.",
     "brain_llm_client.py is_circuit_open, _record_failure; config.py defaults")
def _cb():
    d = D(780, 230)
    c = d.box(40, 80, 170, 70, "CLOSED", "ok", sub="calls pass\ncount failures", size=13)
    o = d.box(560, 80, 170, 70, "OPEN", "risk", sub="fail fast\n(no HTTP)", size=13)
    h = d.box(300, 160, 170, 60, "HALF-OPEN", "warn", sub="counter reset; next call probes", size=12)
    d.arrow(c.at("e", 0.3), o.at("w", 0.3), "5th consecutive failure", at=(385, 85))
    d.arrow(o.at("s", 0.3), h.e, "30 s elapsed", via=[(611, 190)], at=(560, 205))
    d.arrow(h.w_, c.at("s", 0.6), "probe succeeds", via=[(142, 190)], at=(215, 205))
    d.arrow(h.n, o.at("w", 0.75), "failures again", via=[(385, 133)], at=(470, 128), color="#b91c1c")
    d.arrow(c.at("n", 0.3), c.at("n", 0.8), "success → counter 0", via=[(91, 40), (176, 40)], at=(133, 30))
    return d.svg()


@fig("dual_gpu", "Dual-GPU deployment: one model per card, one lane per tier",
     "The gateway exposes each preloaded llama-server as a lane. Alan maps call types to lanes; it never loads or unloads "
     "models. Thinking is suppressed per request in this profile. The voice server also uses the R9700 via ROCm PyTorch, "
     "which shares that card with background inference. VRAM sizes are vendor specifications, not measured here.",
     "amd_runtime.validate_deployment; docs/amd-dual-gpu.md; log.md (models, ports, voice server)")
def _dual():
    d = D(780, 330)
    alan = d.box(20, 120, 150, 90, "Alan", "api", sub="BrainLlmClient\nFAST_TIER_CALL_TYPES\n→ live lane", size=11)
    gw = d.box(240, 120, 150, 90, "Dual GPU gateway", "model", sub=":18090 (log.md)\n/v1/<lane>/…\nOpenAI-compatible", size=10.5)
    g1 = d.region(450, 15, 320, 135, "GPU 0: Radeon RX 9070 XT (16 GB, vendor spec)", "browser")
    d.box(470, 45, 280, 90, "llama-server — live lane '9070xt'", "browser", sub="Qwen3-8B Q4_K_M · ctx ≥ 8,192\nspec: ngram-mod\nM4, follow-ups, hints, tone", size=10)
    d.region(450, 170, 320, 150, "GPU 1: Radeon AI PRO R9700 (32 GB, vendor spec)", "model")
    d.box(470, 198, 280, 70, "llama-server — background lane 'r9700'", "model", sub="Qwen3.8-27B Q4_K_M · ctx ≥ 16,384\nspec: draft-mtp · plans, M5, rescoring", size=10)
    d.box(470, 276, 280, 36, "voice server (Chatterbox, ROCm PyTorch)", "warn", size=10)
    d.arrow(alan.e, gw.w_, "HTTP (loopback)")
    d.arrow(gw.at("e", 0.3), (470, 90), "interviewer")
    d.arrow(gw.at("e", 0.7), (470, 233), "scorer")
    d.box(20, 240, 370, 70, "startup check (validate_deployment)", "note",
          sub="state ready · mode parallel_models · each lane alive and dedicated\ntwo distinct devices · context_window ≥ configured", size=10)
    return d.svg()


@fig("prio_gate", "Live-priority gate on a single GPU (default profile)",
     "With one GPU, a background call waits while a live call is in flight or ran within the last 60 s "
     "(ALAN_LLM_LIVE_PRIORITY_WINDOW_S), polling every 0.25 s, but at most 900 s. An inference already running cannot be "
     "pre-empted. In the AMD dual-GPU profile the gate is skipped because the lanes are physically separate.",
     "brain_llm_client._wait_for_live_priority, LIVE_GATE_POLL_S; config defaults")
def _gate():
    return timeline(["live calls (M4)", "background call (M5)", "GPU"], [
        (0, 2, 4, "judge", "browser"), (0, 30, 32, "judge", "browser"),
        (1, 10, 92, "waiting: live ran < 60 s ago", "note"), (1, 92, 130, "runs", "model"),
        (2, 2, 4, "M4", "browser"), (2, 30, 32, "M4", "browser"), (2, 92, 130, "M5 scoring", "model")],
        135, unit="seconds (illustrative)", ticks=15, marks=[(92, "60 s after last live call")])


@fig("model_pipeline", "Where each model stage runs in an interview's life",
     "M0 extracts claims, a rule engine checks the timeline, M1 writes the plan (or a question bank replaces it). M4 judges "
     "each answer live. After the interview, evidence extraction, M5 scoring (and the fraud stack on the general track), "
     "re-scoring of bank answers, routing, the report and the summary run as durable jobs.",
     "claim_extraction_service.py, chronology_engine_service.py, plan_generator.py, response_evaluator.py, post_session_pipeline_service.py")
def _mp():
    d = D(780, 330)
    d.region(10, 10, 240, 310, "before (claim-extraction job)", "service")
    d.region(270, 10, 220, 310, "during (HTTP, live lane)", "browser")
    d.region(510, 10, 260, 310, "after (post-session job, background lane)", "model")
    a = d.box(25, 40, 210, 50, "M0 claim extractor", "model", sub="résumé → atomic claims", size=10.5)
    b = d.box(25, 105, 210, 50, "chronology engine", "default", sub="gaps · overlaps (rules, no LLM)", size=10.5)
    c = d.box(25, 170, 210, 60, "M1 plan", "model", sub="domain / general / tech planner\nor question bank (no LLM)", size=10.5)
    pc = d.box(25, 245, 210, 50, "plan cache + coverage", "store", sub="hash of inputs · must-cover stages", size=10)
    d.arrow(a.s, b.n); d.arrow(b.s, c.n); d.arrow(c.s, pc.n)
    m4 = d.box(285, 60, 190, 70, "M4 evaluator", "model", sub="m4_domain / m4_evaluator_fast\n8 answer parts (dims)", size=10.5)
    g = d.box(285, 150, 190, 60, "code decides", "default", sub="label · follow-up · 1–5 score\nconversation guard", size=10.5)
    f = d.box(285, 230, 190, 50, "dynamic follow-up", "model", sub="one ask, typed by missing part", size=10)
    d.arrow(m4.s, g.n); d.arrow(g.s, f.n)
    e = d.box(525, 40, 230, 44, "evidence extractor", "model", size=10.5)
    m5 = d.box(525, 95, 230, 56, "M5 scorer (+ CX)", "model", sub="tiered rules · domain rubric · tech rubric", size=10)
    rs = d.box(525, 162, 230, 44, "answer re-scorer (bank)", "model", sub="0.4·live + 0.6·background", size=10)
    rt = d.box(525, 217, 230, 44, "routing + report", "default", size=10.5)
    sm = d.box(525, 272, 230, 40, "interview summary", "model", size=10.5)
    for x, y in ((e, m5), (m5, rs), (rs, rt), (rt, sm)):
        d.arrow(x.s, y.n)
    d.arrow(pc.e, (285, 95), "plan", via=[(260, 270), (260, 95)], at=(260, 180))
    d.arrow(f.e, (525, 62), "transcript", via=[(500, 255), (500, 62)], at=(500, 170))
    return d.svg()


@fig("dims_to_score", "From eight answer parts to a 1–5 score (code, not model)",
     "answer_assessment.answer_score: refusals, irrelevance and wrong reasoning end at 1; flawed at 2; otherwise completeness "
     "sets a base (2/3/4), verification lifts a complete answer to 5, and caps for vague, partly relevant or contradictory "
     "answers apply last. Length never enters.",
     "services/alan/brain/answer_assessment.py answer_score")
def _dims():
    d = D(780, 360)
    q1 = d.box(270, 10, 240, 40, "intent meta / question?", "note", size=10.5)
    d.box(560, 10, 180, 40, "no score (not graded)", "ext", size=10)
    d.arrow(q1.e, (560, 30), "yes")
    q2 = d.box(250, 70, 280, 40, "refusal / don't know / relevance = no?", "note", size=10.5)
    d.box(580, 70, 60, 40, "1", "risk", size=14)
    d.arrow(q1.s, q2.n, "no"); d.arrow(q2.e, (580, 90), "yes")
    q3 = d.box(270, 130, 240, 40, "correctness wrong / flawed?", "note", size=10.5)
    d.box(580, 130, 120, 40, "wrong 1 · flawed 2", "risk", size=11)
    d.arrow(q2.s, q3.n, "no"); d.arrow(q3.e, (580, 150), "yes")
    base = d.box(220, 190, 340, 46, "base = {missing 2, partial 3, complete 4}", "browser", sub="complete + verification yes → 5", size=10.5)
    d.arrow(q3.s, base.n, "no")
    caps = d.box(160, 260, 460, 60, "caps: specificity none → ≤2 · general → ≤3 · relevance partly → ≤3", "warn",
                 sub="contradiction with résumé or earlier answer → ≤2", size=10.5)
    d.arrow(base.s, caps.n)
    d.text(390, 345, "final = min(base, applicable caps)", 11, weight="700")
    return d.svg()


@fig("plan_cache_key", "Plan cache key: hash exactly the inputs that determine the plan",
     "A plan is a pure function of claims, timeline issues, job description, domain configuration, planner prompts and the "
     "loaded model (with repeatable decoding). Any change in any input changes the SHA-256 key, so a stale plan cannot be "
     "served; entries also expire after 168 h.",
     "services/alan/brain/plan_cache.py cache_key, model_identity")
def _pck():
    d = D(780, 230)
    ins = ["planner inputs: claims, timeline, JD, config", "planner prompt texts (each SHA-256)", "model identity (AMD: models per lane)",
           "repeatable flag + seed", "format version 'plan-cache-1'"]
    for i, t in enumerate(ins):
        d.box(20, 10 + i * 36, 260, 30, t, "default", size=10)
        d.arrow((280, 25 + i * 36), (340, 115), color="#94a3b8")
    h = d.box(340, 85, 150, 60, "canonical JSON", "note", sub="sorted keys", size=11)
    k = d.box(530, 85, 110, 60, "SHA-256", "dark", size=12)
    d.arrow(h.e, k.w_)
    st = d.box(670, 70, 100, 90, "data/plan-cache/<key>", "store", sub="TTL 168 h\ncap entries", size=9.5)
    d.arrow(k.e, st.w_)
    return d.svg()


@fig("conf_matrix", "Confusion matrix of question-bank verdicts at the 3.3 bar",
     "Derived from the measured outcome counts of run 2 rescored offline (69 candidates): predicted pass = automatic + "
     "borderline. Precision for 'pass' = 33/44 = 0.75, recall = 33/34 = 0.97, accuracy = 57/69 = 0.83. Borderline passes "
     "are reviewed by a recruiter, so most false passes are caught by a human.",
     "Derived from log.md Round 6d counts (19/15, 25/18, 25/1) — MEASURED counts, arithmetic in caption")
def _cm():
    rows = [["", "labelled pass", "labelled fail", "total"],
            ["Alan: pass", "33 (TP)", "11 (FP)", "44"],
            ["Alan: fail", "1 (FN)", "24 (TN)", "25"],
            ["total", "34", "35", "69"]]
    return table_grid(rows, [150, 150, 150, 110], row_h=34,
                      highlight={(1, 1): "ok", (2, 2): "ok", (1, 2): "warn", (2, 1): "risk"}, size=11)


@fig("brain_turn", "One advance of the general/domain brain (improved mode)",
     "Order of the checks BrainOrchestrator._advance applies to one candidate answer. Each named exit is a timing mark in "
     "the code (brain.advance.<name>), so logs show which path a turn took. Cheap deterministic checks run before and after "
     "the one live model call.",
     "services/alan/brain/brain_orchestrator.py _advance (mark names), conversation_guard.py")
def _bt():
    d = D(780, 520)
    steps = [
        ("load plan + state (+ history once per turn)", "default", "loadPlanAndStateParallel"),
        ("meta request? repeat / wait / pause", "note", "answerPlusWait… · metaLadderSkip"),
        ("candidate asked a question?", "note", "candidateQuestionReply (FAQ / JD) · not graded"),
        ("repeated earlier answer? (shingles ≥ 0.6)", "note", "repeatedAnswerRedirect → Advance on 2nd"),
        ("M4 evaluator (live model): label + 8 parts", "model", "one call, 15 s budget"),
        ("assessment in code: label, focus, 1–5 score", "service", "assessment"),
        ("off target / don't know?", "note", "offTargetAnswer (one re-ask) · dontKnowAdvance"),
        ("decide next: advance · planned branch · dynamic", "service", "_decide_next (budgets, caps)"),
        ("follow-up de-dup + one ask + stay on case", "note", "duplicateFollowup · unusableDynamicFollowup"),
        ("acknowledgement kept?", "note", "ackDroppedWeakAnswer · Parrot · ClientAcknowledged"),
        ("clean_spoken_line + tone gate → persist", "ok", "turn row + state + evaluation"),
    ]
    y = 8
    prev = None
    for t, k, sub in steps:
        b = d.box(110, y, 420, 40, t, k, sub=sub, size=10)
        if prev:
            d.arrow(prev.s, b.n)
        prev = b
        y += 46
    for i, label in ((1, "reply / re-ask"), (2, "answer it"), (3, "name it once"), (6, "move on")):
        yy = 8 + i * 46 + 20
        d.arrow((530, yy), (600, yy), color="#64748b")
        d.box(600, yy - 14, 160, 28, label, "ext", size=9.5)
    d.text(55, 250, "per answer", 11, weight="700", color="#475569")
    return d.svg()


@fig("followup_tree", "Choosing the follow-up: planned branch or dynamic question",
     "_decide_next. A follow-up happens only if the evaluation asks for one and both the stage cap and the global cap allow "
     "it. At depth 0 a planned level-1 branch keyed by the answer's classification is preferred; deep mode can use a nested "
     "level-2 branch; otherwise the live follow-up writer composes one question focused on the missing part.",
     "services/alan/brain/brain_orchestrator.py _decide_next; interview_tuning.py depth caps")
def _ft():
    d = D(780, 330)
    a = d.box(280, 10, 220, 40, "needsFollowup?", "note", size=11)
    adv = d.box(600, 10, 150, 40, "advance", "ok", size=11)
    b = d.box(260, 75, 260, 44, "stage depth < cap and\nglobal count < global cap?", "note", size=10)
    c = d.box(280, 150, 220, 40, "depth == 0?", "note", size=11)
    l1 = d.box(40, 220, 220, 50, "planned level-1 branch\nfor the classification", "browser", size=10)
    l2 = d.box(280, 220, 220, 50, "deep mode, depth 1:\nnested level-2 branch", "browser", size=10)
    dy = d.box(540, 220, 220, 50, "dynamic follow-up writer", "model", sub="focus = missing part", size=10.5)
    d.arrow(a.e, adv.w_, "no"); d.arrow(a.s, b.n, "yes"); d.arrow(b.e, (675, 50), "no", via=[(675, 97)])
    d.arrow(b.s, c.n, "yes"); d.arrow(c.at("s", 0.2), l1.n, "yes"); d.arrow(c.s, l2.n, "no")
    d.arrow(l1.e, dy.at("w", 0.85), "no branch / placeholder", via=[(270, 262), (520, 262)], at=(400, 300))
    d.arrow(l2.e, dy.w_, "missing")
    d.text(390, 318, "light depth: ≤ 1 follow-up per stage, ≤ 6 in total · deep: ≤ 18 in total", 10, color="#475569")
    return d.svg()
