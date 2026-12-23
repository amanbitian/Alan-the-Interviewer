"""Parity: BrainOrchestrator's private decision / context helpers, called
directly on both sides with fixed-seed random inputs (TS privates are only
private at compile time; the bundle exposes them on the prototype).

Covered: decideNext (every return kind, caps, placeholders, nested L2),
nextStageIdx (+ shouldSkipStage / logStageSkip / markTopicCovered side
effects), remainingDepth, peekNextPrimaryQuestion, buildConversationTail
(preloaded path), conversationTailEntries, detectOpeningLocationMismatch
(+ tokenSet / sessionLocation / sessionCandidateName).
"""
import copy
import random
from types import SimpleNamespace

from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator
from tests.parity.ts_bridge import normalize, requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import WS, rand_text

CLASSES = ["specific", "tooGeneric", "evasive", "dateConflict", "metricUnverified", "ownershipUnclear", "unclear",
           "insufficient", "workflowFragmented", "scopeMismatch", "", "bogus"]
KEYS = ["ifTooGeneric", "ifEvasive", "ifDateConflict", "ifMetricUnverified", "ifOwnershipUnclear", "ifInsufficient",
        "ifScopeMismatch"]
STAGE_IDS = ["opening", "employment0", "employmentSkim0", "employmentSkim1", "chronology", "projectFocus",
             "candidateAddendum", "closing", "practical_workflow"]


def _q(rng):
    return rng.choice([
        "What did you own?", "How was {{metric}} measured?", "Which part [this is long enough]?", "Short [x]?",
        "Emoji [\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600]?", "Emoji [\U0001F600\U0001F600\U0001F600\U0001F600]?",
        "", "  ", rand_text(rng, 8),
    ])


def _stage(rng, sid):
    branches = {}
    for k in rng.sample(KEYS, rng.randint(0, 4)):
        if rng.random() < 0.4:
            branches[k] = {"question": _q(rng), "branches": {kk: _q(rng) for kk in rng.sample(KEYS, rng.randint(0, 3))}}
        else:
            branches[k] = _q(rng)
    st = {"stageId": sid, "stageLabel": sid, "stageType": rng.choice(["substantive", "substantive", "openingClosing"]),
          "primaryQuestion": rng.choice(["Tell me more?", "", "   ", "\ufeff", rand_text(rng, 6)]),
          "targetClaim": rng.choice([None, "", "  ", "Led X", rand_text(rng, 4)]), "branches": branches}
    if rng.random() < 0.8:
        st["depthBudget"] = rng.choice([0, 1, 2, 3, 4])
    if rng.random() < 0.4:
        st["skippable"] = rng.random() < 0.6
    return st


def _plan(rng):
    n = rng.randint(1, 8)
    p = {"candidateName": "A", "role": "R", "stages": [_stage(rng, rng.choice(STAGE_IDS)) for _ in range(n)]}
    shape = rng.random()
    if shape < 0.25:
        p["promptShape"] = "v10"
    elif shape < 0.45:
        p["promptShape"] = "domain"
        p["sessionMeta"] = {"domain": "F", "application": "App"}
    return p


def _bare_py():
    return BrainOrchestrator.__new__(BrainOrchestrator)


def _py_state(d):
    return SimpleNamespace(
        followup_per_stage=d["followupPerStage"], global_followup_count=d["globalFollowupCount"],
        pending_branch=d["pendingBranch"], stage_idx=d["stageIdx"], process_log=d["processLog"],
        covered_topics=d["coveredTopics"],
    )


def _scrub(log):
    return [{k: ("<ts>" if k == "ts" else v) for k, v in e.items()} for e in (log or [])]


def _rand_state(rng, plan):
    ids = [s["stageId"] for s in plan["stages"]]
    return {
        "followupPerStage": {sid: rng.randint(0, 5) for sid in rng.sample(ids, rng.randint(0, len(ids)))},
        "globalFollowupCount": rng.randint(0, 20),
        "pendingBranch": rng.choice([None, "dynamic"] + KEYS),
        "stageIdx": rng.randint(0, len(plan["stages"])),
        "processLog": rng.choice([None, [], [{"phase": "x"}]]),
        "coveredTopics": rng.choice([None, [], ["Led X"]]),
    }


@requires_ts
def test_decide_next_and_depth():
    rng = random.Random(501)
    cases = []
    for _ in range(800):
        plan = _plan(rng)
        st = _rand_state(rng, plan)
        stage = rng.choice(plan["stages"])
        ev = None if rng.random() < 0.15 else {
            "classification": rng.choice(CLASSES), "needsFollowup": rng.random() < 0.75, "nextQuestionCategory": "yes"}
        cases.append([plan, st, stage, ev, rng.random() < 0.7, rng.random() < 0.15])
    ts = ts_eval_batch(
        "(m, p, st, sg, ev, deep, ov) => { const o = Object.create(m.BrainOrchestrator.prototype);"
        " return [o.decideNext(p, st, sg, ev, deep, ov), o.remainingDepth(st, sg, deep)]; }",
        cases,
    )
    o = _bare_py()
    for c, t in zip(cases, ts):
        plan, st, stage, ev, deep, ov = copy.deepcopy(c)
        got = [o._decide_next(plan, _py_state(st), stage, ev, deep, ov), o._remaining_depth(_py_state(st), stage, deep)]
        assert normalize(got) == t, c


@requires_ts
def test_next_stage_idx_and_peek():
    rng = random.Random(502)
    cases = []
    for _ in range(600):
        plan = _plan(rng)
        st = _rand_state(rng, plan)
        st["stageIdx"] = rng.randint(0, len(plan["stages"]) - 1)
        cases.append([plan, st, rng.random() < 0.7])
    ts = ts_eval_batch(
        "(m, p, st, deep) => { const o = Object.create(m.BrainOrchestrator.prototype);"
        " const idx = o.nextStageIdx(p, st, deep); const peek = o.peekNextPrimaryQuestion(p, st.stageIdx);"
        " return [idx, (st.processLog || []).map(e => ('ts' in e ? {...e, ts: '<ts>'} : e)), st.coveredTopics ?? null, peek]; }",
        cases,
    )
    o = _bare_py()
    for c, t in zip(cases, ts):
        plan, st, deep = copy.deepcopy(c)
        ps = _py_state(st)
        idx = o._next_stage_idx(plan, ps, deep)
        got = [idx, _scrub(ps.process_log), ps.covered_topics, o._peek_next_primary_question(plan, ps.stage_idx)]
        assert normalize(got) == t, c


@requires_ts
def test_conversation_tails():
    rng = random.Random(503)
    cases = []
    for _ in range(400):
        turns = [{"id": f"t{i}", "role": rng.choice(["interviewer", "candidate"]),
                  "contentText": rng.choice([None, "", "  ", "\ufeff", "a: b", rand_text(rng, 8)])}
                 for i in range(rng.randint(0, 8))]
        cand = None if rng.random() < 0.2 else {"id": rng.choice(["t1", "new"]), "role": "candidate",
                                                 "contentText": rand_text(rng, 6)}
        excl = [rng.choice(["t0", "t1", "t2", None, ""]) for _ in range(2)]
        cases.append([turns, cand, excl, rng.choice([1, 4, 6])])
    ts = ts_eval_batch(
        "async (m, turns, cand, excl, lim) => { const o = Object.create(m.BrainOrchestrator.prototype);"
        " return [await o.buildConversationTail('s', lim, turns, cand ?? undefined), o.conversationTailEntries(turns, excl, lim)]; }",
        cases,
    )
    o = _bare_py()

    def ns(t):
        return None if t is None else SimpleNamespace(id=t["id"], role=t["role"], content_text=t["contentText"])

    for c, t in zip(cases, ts):
        turns, cand, excl, lim = c
        py_turns = [ns(x) for x in turns]
        got = [o._build_conversation_tail("s", lim, py_turns, ns(cand)),
               o._conversation_tail_entries(py_turns, excl, lim)]
        assert normalize(got) == t, c


@requires_ts
def test_detect_opening_location_mismatch():
    rng = random.Random(504)
    locs = [None, "", "Bangalore, India", "São Paulo", "New York City", "Zürich", "the home office", "Pune",
            "BENGALURU", "Bogotá, Colombia", 5, "  ", "Mumbai\u00a0Maharashtra"]
    names = [None, "", "Alex Kumar", "Mumbai Smith", "José Ñúñez", "Ann Lee", "Pune\x1cRaj", "Ö"]
    answers = ["I'm in Mumbai", "Yes I'm here", "Currently in Bangalore", "I live in São Paulo now",
               "Zürich", "Bogotá", "I am in New Delhi India", "Hello Alex", "In Mumbai Smith's house",
               "I'm at Home Office", "Based in Pune right now", "ÉCOLE Paris", "in\u00a0Paris\u00a0France"]
    cases = []
    for _ in range(600):
        md = None if rng.random() < 0.1 else {}
        if md is not None:
            r = rng.random()
            if r < 0.6:
                md["candidate_location"] = rng.choice(locs)
            elif r < 0.8:
                md["resume_location"] = rng.choice(locs)
            if rng.random() < 0.6:
                md["candidate_name"] = rng.choice(names)
        ans = rng.choice(answers) if rng.random() < 0.6 else rand_text(rng, 10)
        cases.append([ans, md])
    ts = ts_eval_batch(
        "(m, a, md) => Object.create(m.BrainOrchestrator.prototype).detectOpeningLocationMismatch(a, {deviceMetadata: md})",
        cases,
    )
    o = _bare_py()
    for c, t in zip(cases, ts):
        got = o._detect_opening_location_mismatch(c[0], SimpleNamespace(device_metadata=copy.deepcopy(c[1])))
        assert got == t, c
