"""Parity: brain/ResponseEvaluator.ts + brain/DynamicFollowup.ts vs their Python
ports, end to end around a canned LLM.

Both sides run the REAL evaluator / follow-up generator (prompt loading, user
message construction, JSON extraction + repair, enum / confidence
normalisation, the domain `ack` adapter, zod/pydantic validation, the unclear
fallback) with only BrainLlmClient and PromptStore faked. Compared: the full
returned object, the exact LLM call (system, user message bytes, model,
maxTokens, reasoningEffort, callType, promptId) and the prompt loads. The
private payload builders are also compared directly on random args.
"""
import json
import random

from buddy.services.buddy.brain.dynamic_followup import DynamicFollowup
from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator
from tests.parity.ts_bridge import normalize, requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import maybe, rand_text
from tests.parity.ts_orchestrator.py_fakes import FakeBrain, FakePromptStore

CLASSES = ["specific", "tooGeneric", "too_generic", "evasive", "unclear", "insufficient", "workflow_fragmented",
           "dateConflict", "livenessComplied", "bogus", "Specific"]

_TS_EVAL = r"""async (m, args, canned, models) => {
  const brain = { calls: [], async call(a) {
    this.calls.push({callType: a.callType, model: a.model ?? null, system: a.system, user: a.user, maxTokens: a.maxTokens,
      reasoningEffort: a.reasoningEffort ?? null, temperature: a.temperature ?? null, promptId: a.promptId ?? null});
    if (canned === null) throw new Error('no canned output');
    return {text: canned, usage: {inputTokens: 11, outputTokens: 7, cacheReadInputTokens: 3, cacheCreationInputTokens: 0},
      latencyMs: 42, model: a.model ?? 'default-model', isFallback: false, fallbackOf: null};
  }};
  const store = { loads: [], async getSystemPromptWithModel(key, tc) { this.loads.push({key, trackChallengeId: tc});
    return {content: `SYSTEM PROMPT FOR ${key}`, modelName: key in models ? models[key] : null, promptId: `pid-${key}`, version: '1'}; } };
  const ev = new m.ResponseEvaluator(brain, store);
  let out; try { out = await ev.evaluateFast(args); } catch (e) { out = {__error__: e.constructor.name}; }
  return {out, calls: brain.calls, loads: store.loads};
}"""

_TS_DYN = r"""async (m, args, canned, models) => {
  const brain = { calls: [], async call(a) {
    this.calls.push({callType: a.callType, model: a.model ?? null, system: a.system, user: a.user, maxTokens: a.maxTokens,
      reasoningEffort: a.reasoningEffort ?? null, temperature: a.temperature ?? null, promptId: a.promptId ?? null});
    return {text: canned, usage: {inputTokens: 11, outputTokens: 7, cacheReadInputTokens: 3, cacheCreationInputTokens: 0},
      latencyMs: 42, model: a.model ?? 'default-model', isFallback: false, fallbackOf: null};
  }};
  const store = { loads: [], async getSystemPromptWithModel(key, tc) { this.loads.push({key, trackChallengeId: tc});
    return {content: `SYSTEM PROMPT FOR ${key}`, modelName: key in models ? models[key] : null, promptId: `pid-${key}`, version: '1'}; } };
  const d = new m.DynamicFollowup(brain, store);
  let out; try { out = await d.generate(args); } catch (e) { out = {__error__: e.constructor.name, failures: e.failures ?? null}; }
  return {out, calls: brain.calls, loads: store.loads};
}"""


def _canned_m4(rng: random.Random, domain: bool) -> str:
    r = rng.random()
    if r < 0.05:
        return rng.choice(["", "not json at all", "{", "[1,2,3]", "null", "```json\n{\"classification\": \"specific\"\n```"])
    obj: dict = {}
    snake = rng.random() < 0.15
    if rng.random() < 0.6:
        # Schema-valid core (the common case), then perturbed below.
        obj = {
            "nextQuestionCategory": rng.choice(["yes", "yes", "no"]),
            "responseIfNo": maybe(rng, rand_text(rng, 8), 0.5),
            "isWait": rng.random() < 0.15,
            "classification": rng.choice(CLASSES[:9]),
            "confidence": rng.choice([0.8, 0.85, 85, 0, 1, 0.625, 0.125, 0.3]),
            "needsFollowup": rng.random() < 0.6,
            "followupHint": maybe(rng, rand_text(rng, 6)),
        }
        if rng.random() < 0.8:
            obj["ack"] = rng.choice(["", "  ", "Got it — nice.", "So that works.", "Right — and", rand_text(rng, 5)])
        if rng.random() < 0.6:
            obj["chosenShape"] = rng.choice(["connector", "skip"])
            obj["ackReasoning"] = rand_text(rng, 5)
        if rng.random() < 0.6:
            obj["reasoning"] = rng.choice(["The candidate raised a personal topic.", rand_text(rng, 10)])
        if domain and rng.random() < 0.7:
            obj["toolStatuses"] = [{"questionTool": "SAP", "state": "ruled_out", "bestReplacement": "NetSuite"}]
        return json.dumps(obj, ensure_ascii=rng.random() < 0.5)
    def k(name: str) -> str:
        if not snake:
            return name
        return "".join("_" + c.lower() if c.isupper() else c for c in name)
    if rng.random() < 0.9:
        obj[k("nextQuestionCategory")] = rng.choice(["yes", "no", "YES", "maybe"])
    if rng.random() < 0.7:
        obj[k("responseIfNo")] = maybe(rng, rand_text(rng, 8))
    if rng.random() < 0.7:
        obj[k("isWait")] = rng.choice([True, False, "true", None])
    if rng.random() < 0.95:
        obj["classification"] = rng.choice(CLASSES)
    if rng.random() < 0.95:
        obj["confidence"] = rng.choice([0.8, 0.85, 85, 0, 1, 1.5, "0.7", -0.1, 100, 0.625, None])
    if rng.random() < 0.95:
        obj[k("needsFollowup")] = rng.choice([True, False, "yes"])
    if rng.random() < 0.9:
        obj[k("followupHint")] = maybe(rng, rand_text(rng, 6))
    if rng.random() < 0.5:
        obj["acknowledgement"] = maybe(rng, rand_text(rng, 4))
    if rng.random() < 0.7:
        obj["ack"] = rng.choice(["", "  ", "Got it — nice.", "So that works.", 5, None, rand_text(rng, 5)])
    if rng.random() < 0.5:
        obj["chosenShape"] = rng.choice(["connector", "skip", 3])
    if rng.random() < 0.5:
        obj["ackReasoning"] = rng.choice(["because", None, ["x"]])
    if rng.random() < 0.6:
        obj["reasoning"] = maybe(rng, rand_text(rng, 10))
    if domain and rng.random() < 0.7:
        obj["toolStatuses"] = [
            {"questionTool": rng.choice(["Oracle EBS", None, "SAP"]), "state": rng.choice(["ruled_out", "hands_on_confirmed", "unknown", "weird"]),
             "actualTool": maybe(rng, "NetSuite"), "bestReplacement": maybe(rng, "QuickBooks"), "confirmedTools": ["Excel"]}
            for _ in range(rng.randint(0, 2))
        ]
    if domain and rng.random() < 0.2:
        obj["toolStatus"] = {"questionTool": "SAP", "state": "ruled_out"}
    text = json.dumps(obj, ensure_ascii=rng.random() < 0.5)
    w = rng.random()
    if w < 0.15:
        text = "```json\n" + text + "\n```"
    elif w < 0.25:
        text = "Here you go: " + text + " hope that helps"
    elif w < 0.3:
        text = text[: max(1, len(text) - rng.randint(1, 10))]  # truncated → repair path
    return text


def _args(rng: random.Random, domain: bool) -> dict:
    a: dict = {
        "sessionId": "sess-1",
        "question": rand_text(rng, 12),
        "answer": rand_text(rng, 25),
        "trackChallengeId": rng.choice([None, 7]),
        "stageId": rng.choice(["employment0", "opening", "closing", "practical_workflow"]),
        "depthRemaining": rng.choice([0, 1, 2, 3]),
        "consecutiveMetaCount": rng.randint(0, 3),
        "consecutiveProtectedTopicCount": rng.randint(0, 3),
        "targetClaim": maybe(rng, rand_text(rng, 6)),
        "evidenceObjective": maybe(rng, rand_text(rng, 6)),
        "minimumSufficientEvidence": maybe(rng, rand_text(rng, 6)),
        "scopeIn": maybe(rng, rand_text(rng, 4)),
        "scopeOut": maybe(rng, rand_text(rng, 4)),
    }
    for key in ("targetClaim", "evidenceObjective", "minimumSufficientEvidence", "scopeIn", "scopeOut", "depthRemaining",
                "consecutiveMetaCount", "consecutiveProtectedTopicCount", "stageId"):
        if rng.random() < 0.1:
            a.pop(key, None)
    if domain:
        a["domain"] = {"domain": "Finance", "application": "Oracle EBS", "applications": rng.choice([["Oracle EBS"], ["Oracle EBS", "SAP"]]),
                       "hiringPolicy": {"x": 1}}
        a["compactContext"] = rng.choice(["", "  ", "Candidate: A\nRole: B\n\nRecent turns:\nBuddy: hi"])
        if rng.random() < 0.8:
            a["ackDirectives"] = {"preferredAckShape": "connector", "availableConnectors": ["Got it —", "Right —", "So,"],
                                  "preferredShortNodPhrase": "Right."}
        if rng.random() < 0.8:
            a["toolSlots"] = [{"jobTool": rng.choice(["Oracle EBS", "SAP"]), **({"role": "primary"} if rng.random() < 0.5 else {})}
                              for _ in range(rng.randint(0, 2))]
        if rng.random() < 0.8:
            a["ruledOutTools"] = rng.sample(["SAP", "Oracle Financials", "Tableau"], rng.randint(0, 3))
    else:
        a["domain"] = None if rng.random() < 0.8 else a.get("domain")
        if rng.random() < 0.9:
            a["ackPlan"] = {
                "preferredAckShape": rng.choice(["connector", "skip", "short_nod", "bridge", "direct"]),
                "availableConnectors": rng.sample(["Got it —", "So", "Right —", "Hmm —", "OK —"], rng.randint(0, 5)),
                "preferredShortNodPhrase": rng.choice([None, "Right."]),
                "preferredOpeningVariant": rng.choice([None, "Understood — thanks for that."]),
                "heuristicState": "substantive",
            }
        if rng.random() < 0.9:
            a["nextPrimaryQuestion"] = rng.choice(["", rand_text(rng, 10)])
        if rng.random() < 0.9:
            a["conversationTail"] = [{"role": rng.choice(["Buddy", "Candidate"]), "text": rand_text(rng, 8)} for _ in range(rng.randint(0, 4))]
    return a


@requires_ts
def test_evaluate_fast_end_to_end():
    rng = random.Random(401)
    cases = []
    for i in range(500):
        domain = rng.random() < 0.35
        models = rng.choice([{}, {"m4_evaluator_fast": "gpt-x"}, {"m4_domain": "claude-y"}])
        cases.append([_args(rng, domain), _canned_m4(rng, domain), models])
    ts = ts_eval_batch(_TS_EVAL, cases)
    bad = []
    for (args, canned, models), t in zip(cases, ts):
        brain, store = FakeBrain(), FakePromptStore(models)
        brain.queue = {"m4_evaluator_fast": [canned], "m4_domain": [canned]}
        try:
            out = ResponseEvaluator(brain, store).evaluate_fast(json.loads(json.dumps(args)))
        except Exception as e:  # pragma: no cover - mirrors the TS capture
            out = {"__error__": type(e).__name__}
        got = normalize({"out": out, "calls": brain.calls, "loads": store.loads})
        if got != t:
            bad.append((args, canned, got, t))
    assert not bad, bad[:2]


@requires_ts
def test_private_payload_builders():
    rng = random.Random(402)
    gen_cases = [[_args(rng, False)] for _ in range(300)] + [[{}], [{"ackPlan": None, "question": None}]]
    dom_cases = [[_args(rng, True)] for _ in range(300)]
    ts_g = ts_eval_batch("(m, a) => new m.ResponseEvaluator({}, {}).generalPayload(a)", gen_cases)
    ts_d = ts_eval_batch("(m, a) => new m.ResponseEvaluator({}, {}).domainContextBlock(a, a.domain)", dom_cases)
    ev = ResponseEvaluator(FakeBrain(), FakePromptStore())
    from buddy.services.buddy.brain._js_compat import js_stringify

    for c, t in zip(gen_cases, ts_g):
        # Compare as the JSON the prompt receives (undefined members dropped).
        assert json.loads(js_stringify(ev._general_payload(c[0]))) == t, c
    for c, t in zip(dom_cases, ts_d):
        assert ev._domain_context_block(c[0], c[0]["domain"]) == t, c


@requires_ts
def test_to_legacy_classification():
    labels = CLASSES + ["scopeMismatch", "ownershipUnclear", "metricUnverified", "knowledgeThin", "departureVague",
                        "verificationSubjective", "gapOrOverlap", "inconsistent", "livenessRefused", "livenessSuspicious",
                        "", None]
    ts = ts_eval_batch("(m, c) => m.ResponseEvaluator.toLegacyClassification(c)", [[c] for c in labels])
    for c, t in zip(labels, ts):
        assert ResponseEvaluator.to_legacy_classification(c) == t, c


@requires_ts
def test_dynamic_followup_generate():
    rng = random.Random(403)
    outs = ['"Quoted?"', "'single'", '""', "''", "'", '"', "  \ufeff\"x\"\ufeff ", "\x85hmm\x85", "", "   ",
            '"a"b"', "plain question?", "\"'nested'\""]
    cases = []
    for _ in range(300):
        a = {
            "sessionId": "s1",
            "conversationTail": rand_text(rng, 20),
            "classification": rng.choice(["tooGeneric", "unclear"]),
            "claimJson": '{"stageId":"employment0","targetClaim":null}',
            "trackChallengeId": rng.choice([None, 9]),
        }
        if rng.random() < 0.6:
            a["followupHint"] = maybe(rng, rand_text(rng, 5))
        if rng.random() < 0.5:
            a["classificationChain"] = ["tooGeneric", "evasive"][: rng.randint(0, 2)]
        if rng.random() < 0.5:
            a["stageQuestionsSoFar"] = [rand_text(rng, 6) for _ in range(rng.randint(0, 3))]
        cases.append([a, rng.choice(outs + [rand_text(rng, 10)]), rng.choice([{}, {"dynamic_followup": "haiku"}, {"dynamic_followup": ""}])])
    ts = ts_eval_batch(_TS_DYN, cases)
    for (args, canned, models), t in zip(cases, ts):
        brain, store = FakeBrain(), FakePromptStore(models)
        brain.queue = {"dynamic_followup": [canned]}
        try:
            out = DynamicFollowup(brain, store).generate(dict(args))
        except Exception as e:
            out = {"__error__": type(e).__name__, "failures": [
                {k: getattr(f, k, None) for k in ("model", "provider", "status", "errorName", "message")}
                for f in getattr(e, "failures", None) or []
            ] if getattr(e, "failures", None) is not None else None}
        got = normalize({"out": out, "calls": brain.calls, "loads": store.loads})
        assert got == t, (args, canned, got, t)
