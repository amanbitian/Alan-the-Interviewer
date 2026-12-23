"""Parity (gold standard): the ORIGINAL TypeScript BrainOrchestrator vs the
Python port, driven through identical scripted interviews.

TS side: tests/parity/ts_orchestrator/driver.ts runs the real BrainOrchestrator
+ ResponseEvaluator + DynamicFollowup (+ planners, tone gate, JSON repair, zod)
with in-memory fakes of its four repositories and a canned LLM.
Python side: py_driver.py runs the real Python port on a throwaway SQLite DB
(state/turns/plan genuinely persisted and reloaded between turns).

For every step both sides' full outputs are compared: the advance/start result
(question text, stage, branch fired, dynamic flag, classification, evaluation,
isWait, interviewComplete), the persisted state row (every brain column), the
candidate turn's classification fields, the eval row, the exact LLM calls
(system prompt, user-message bytes, model, maxTokens, reasoningEffort,
callType, promptId) and the prompt loads. On top of the TS comparison each
scenario asserts the outcome derived by reading the TS code path, so a
scenario that silently stops exercising its branch fails loudly.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.parity.ts_bridge import requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch

BACKEND = Path(__file__).resolve().parents[2]

# ── canned LLM outputs ────────────────────────────────────────────────────────


def m4(cls="specific", nf=False, hint=None, ack="Got it — that's clear.", nqc="yes", rin=None, wait=False,
       conf=0.9, reasoning=None, tools=None, **extra) -> str:
    o = {"nextQuestionCategory": nqc, "responseIfNo": rin, "isWait": wait, "classification": cls,
         "confidence": conf, "needsFollowup": nf, "followupHint": hint}
    if ack is not None:
        o["ack"] = ack
    if reasoning is not None:
        o["reasoning"] = reasoning
    if tools is not None:
        o["toolStatuses"] = tools
    o.update(extra)
    return json.dumps(o)


def M(*a, **k):
    return {"m4_evaluator_fast": m4(*a, **k)}


def MD(*a, **k):
    return {"m4_domain": m4(*a, **k)}


def adv(answer, llm=None):
    return {"op": "advance", "answer": answer, "llm": llm or {}}


START = {"op": "start"}

# ── plans ─────────────────────────────────────────────────────────────────────


_DEFAULT_Q = object()


def stage(sid, stype="substantive", q=_DEFAULT_Q, claim=None, depth=None, branches=None, **kw):
    s = {"stageId": sid, "stageLabel": sid.title(), "stageType": stype,
         "primaryQuestion": q if q is not _DEFAULT_Q else f"Tell me about {sid}?", "targetClaim": claim,
         "branches": branches or {}}
    if depth is not None:
        s["depthBudget"] = depth
    s.update(kw)
    return s


def legacy_plan(opening_message=None, closing_message="Thanks so much, Alex — that's everything from me."):
    p = {
        "candidateName": "Alex Kumar",
        "role": "Backend Engineer",
        "stages": [
            stage("opening", "openingClosing", "Could you confirm the city you're currently based in?", depth=0),
            stage("employment0", q="Almost done — one more question. Walk me through your role at Razorpay.",
                  claim="Led payments platform at Razorpay", depth=4, branches={
                      "ifTooGeneric": {"question": "Great answer! What did you personally own there?",
                                       "branches": {"ifEvasive": "Can you name one decision you made?",
                                                    "ifTooGeneric": "Which metric moved because of you?"}},
                      "ifEvasive": "Walk me through one concrete example.",
                      "ifMetricUnverified": "How was that {{metric}} measured?",
                      "ifScopeMismatch": "Which part was yours [this is a long placeholder]?",
                  }, evidenceObjective="Ownership of payments", minimumSufficientEvidence="One concrete decision"),
            stage("employmentSkim0", q="Briefly, what did you do at Infosys?", claim="Engineer at Infosys", depth=1,
                  skippable=True),
            stage("chronology", q="Can you walk me through your timeline?", claim=None, depth=2,
                  branches={"ifDateConflict": "Which of those came first?"}),
            stage("closing", "openingClosing", "Anything you'd like to add before we wrap up?", depth=0),
        ],
    }
    if opening_message is not None:
        p["openingMessage"] = opening_message
    if closing_message is not None:
        p["closingMessage"] = closing_message
    return p


def v10_plan():
    return {
        "candidateName": "Priya",
        "role": "Data Engineer",
        "promptShape": "v10",
        "stages": [
            stage("opening", "openingClosing", "Hi Priya, welcome! Which city are you based in right now?", depth=0),
            stage("employment0", q="Tell me about the pipelines you built at Swiggy.", claim="Built Swiggy pipelines",
                  depth=2, branches={"ifTooGeneric": "Which pipeline exactly?"}),
            stage("projectFocus", q="Pick one project you are proud of.", claim="Project ownership", depth=1),
            stage("candidateAddendum", q="Is there anything I didn't ask that you want to add?", claim=None, depth=0),
            stage("closing", "openingClosing", None, depth=0),
        ],
        "closingMessage": "Thank you Priya, we'll be in touch.",
    }


def domain_plan():
    return {
        "candidateName": "Sam",
        "role": "Finance Ops Analyst",
        "promptShape": "domain",
        "sessionMeta": {"domain": "Finance", "application": "Oracle EBS", "applications": ["Oracle EBS", "SAP"]},
        "stages": [
            stage("background_intro", q="Hey Sam — thanks for joining today. To start, tell me about your background.",
                  claim="Finance ops background", depth=0),
            stage("application_experience", q="How have you used Oracle EBS day to day?", claim="Oracle EBS hands-on",
                  depth=1, toolSlots=[{"jobTool": "Oracle EBS"}],
                  primaryQuestionSpecific="How have you used Oracle EBS day to day?",
                  primaryQuestionGeneric="How have you used ${actualTool} day to day?",
                  branches={"ifInsufficient": "Can you give one Oracle EBS screen you used?"}),
            stage("practical_workflow", q="Walk me through a month-end close in Oracle EBS.", claim="Workflow",
                  depth=3, toolSlots=[{"jobTool": "Oracle EBS"}],
                  branches={"ifInsufficient": {"question": "What was the first step in Oracle EBS?",
                                               "branches": {"ifInsufficient": "And after that?"}}}),
            stage("final_approach", q="How would you approach a new tool?", claim=None, depth=0),
        ],
        "closingMessage": "Thanks Sam — that's all from me.",
    }


def full_state(**over):
    """A complete state row (every column set, as the DB would hold it)."""
    st = {"stageIdx": 0, "stageState": "primary", "pendingBranch": None, "followupPerStage": {}, "globalFollowupCount": 0,
          "deniedTargets": [], "concerns": [], "processLog": [], "classificationChain": {}, "persistentDeflectionLogged": [],
          "openingMismatchHandled": 0, "mode": "waitingForAnswer", "activeQuestionText": None,
          "pendingNextQuestionText": None, "previousQuestionAnswered": 0, "consecutiveMetaCount": 0,
          "consecutivePauseCount": 0, "consecutiveOffTopicCount": 0, "consecutiveProtectedTopicCount": 0,
          "closingMetaTurns": 0, "forceCloseAfterNextAnswer": 0, "recallAwareAckUsed": 0,
          "priorCandidateMentions": [], "coveredTopics": [], "toolState": None, "ackState": None}
    st.update(over)
    return st


def sc(name, plan, steps, deep=True, preload=True, **kw):
    d = {"name": name, "sessionId": f"sess-{name}", "trackChallengeId": 77, "deepMode": deep, "preload": preload,
         "plan": plan, "steps": steps, "models": {"m4_evaluator_fast": "m4-model"}}
    d.update(kw)
    return d


DYN = {"dynamic_followup": '"What exactly did you change in the settlement flow?"'}

# ── scenarios (+ the outcome read off the TS code path) ──────────────────────

SCENARIOS = [
    # 1. Happy path through every branch kind on the legacy deep plan.
    sc("happy", legacy_plan(), [
        START,
        adv("I'm based in Pune.", M()),                                    # opening (openingClosing) → advance
        adv("I worked on payments.", M("tooGeneric", True)),               # depth0 → L1 ifTooGeneric (nested)
        adv("I'd rather not say.", M("evasive", True)),                     # depth1 + pendingBranch → L2 ifTooGeneric/ifEvasive
        adv("We shipped it.", {**M("tooGeneric", True, hint="ask about ownership"), **DYN}),  # depth2 → dynamic
        adv("I rewrote the ledger reconciliation and cut latency by 40% for 12M MAU on Kafka.", M()),  # advance
        adv("At Infosys I built Spring Boot services.", M()),
        adv("2018 to 2021 at Infosys then Razorpay.", M("dateConflict", True)),  # L1 ifDateConflict
        adv("Infosys first.", M()),
        adv("No, nothing to add.", M()),                                   # closing → end → closingMessage
        # The normal end-of-plan path never moves stageIdx past closing, so a
        # stray extra turn re-evaluates closing and speaks the sign-off again.
        adv("Hello?", M()),
    ]),
    # 2. Same interview without preloads: DB fallbacks for plan/state, tail and stage questions.
    sc("happy_nopreload", legacy_plan(opening_message="Hi Alex, thanks for joining."), [
        START,
        adv("Pune.", M()),
        adv("Payments.", M("tooGeneric", True)),
        adv("Hmm.", {**M("ownershipUnclear", True), **DYN}),              # depth1: nested L1 has no ifOwnershipUnclear → dynamic
        adv("We did stuff.", {**M("tooGeneric", True), **DYN}),
    ], preload=False),
    # 3. Placeholder branches fall through to the dynamic generator.
    sc("placeholders", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("It improved a lot.", {**M("metricUnverified", True), **DYN}),  # {{metric}} → dynamic
        adv("Some part.", {**M("scopeMismatch", True), **DYN}),            # depth1, pendingBranch 'dynamic' → dynamic
    ]),
    # 4. META holds on a substantive stage: 2 holds, 3rd skips the stage (no ack, stage_skip log).
    sc("meta_ladder", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("Can you repeat that?", M(nqc="no", rin="Sure — I asked about your role at Razorpay.",
                                     reasoning="Candidate asked to repeat.")),
        adv("Why do you ask about my personal life?", M(nqc="no", rin="We keep this to your work history.",
                                                         reasoning="Protected personal topic raised.")),
        adv("Is that a religious question?", M(nqc="no", rin="", wait=True, reasoning="religious, off-topic")),
        adv("OK I led the payments team.", M()),
    ]),
    # 5. Silence ladder: opening re-ask once then advance; substantive 2 holds then skip.
    sc("silence", legacy_plan(), [
        START,
        adv("", {}),                 # opening silence → SILENCE_CITY_REASK
        adv("   ", {}),              # second → opening_silence_cap, advance (no M4)
        adv("", {}),                 # employment0 silence → hold #1
        adv("\ufeff", {}),           # JS trims U+FEFF → silence hold #2
        adv("", {}),                 # 3rd → ladder skip → employmentSkim0
        adv("x", M()),
    ]),
    # 6. Opening city loop guard: one M4 meta hold, then force advance + opening_city_unclear.
    sc("opening_city", legacy_plan(), [
        START,
        adv("yeah sure", M(nqc="no", rin="Could you share the city you're based in?")),
        adv("sure", M(nqc="no", rin="Which city?")),
        adv("Payments at Razorpay.", M()),
    ]),
    # 7. Answer + wait: queue next question, wait reply, silence hold, resume.
    sc("answer_wait", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("I owned settlements end to end — give me a sec though.", M(wait=True, ack="Of course, take your time.")),
        adv("", {}),                                   # silence while away → answer_plus_wait_silence_hold
        adv("OK I'm back.", {}),                       # resume → queued question, no M4
        adv("At Infosys I did QA.", M()),
    ]),
    # 8. Answer + wait on the closing stage → sign-off queued, then resumed as closingMessage.
    sc("closing_wait", legacy_plan(), [
        START,
        adv("Pune", M()), adv("Payments.", M()), adv("Infosys.", M()), adv("2019.", M()),
        adv("Nothing more, one sec.", M(wait=True, ack="")),          # closing answer+wait (empty ack → default reply)
        adv("back", {}),                                               # resume → closingMessage, interviewComplete
        adv("still there?", {}),                                       # plan exhausted → complete(null)
    ]),
    # 9. Closing META cap: two holds latch forceClose; the next META force-closes.
    sc("closing_meta", legacy_plan(closing_message=None), [
        START,
        adv("Pune", M()), adv("Payments.", M()), adv("Infosys.", M()), adv("2019.", M()),
        adv("What happens next?", M(nqc="no", rin="Our team reviews and follows up. Anything else?")),
        adv("How long will it take?", M(nqc="no", rin="Usually a few days. Anything else?")),
        adv("And salary?", M(nqc="no", rin="That comes later.")),     # → closingMessageForced (default closing)
        adv("Bye!", M()),                                              # stageIdx past the end → complete(null), no M4
    ]),
    # 10. Opening identity mismatch (BC-032): synthesised evaluation → dynamic follow-up + concern.
    sc("opening_mismatch", legacy_plan(), [
        START,
        adv("I'm based in Mumbai these days.", {**M(), **DYN}),
        adv("I moved from Bangalore last year.", M()),
    ], deviceMetadata={"candidate_location": "Bangalore, India", "candidate_name": "Alex Kumar"}),
    # 11. Global follow-up cap: past 11+6 → jump to closing.
    sc("global_cap", legacy_plan(), [
        START,
        adv("Payments.", M("tooGeneric", True)),
    ], initialState=full_state(stageIdx=1, globalFollowupCount=18)),
    # 12. Skim drop-out: a tight turn budget skips the skippable stage (and marks it covered).
    sc("skim_dropout", legacy_plan(), [
        START,
        adv("Payments, I owned settlements.", M("tooGeneric", True)),  # gfc 11 ≥ cap 11 → advance despite needsFollowup
    ], initialState=full_state(stageIdx=1, globalFollowupCount=11)),
    # 13. Legacy (deepMode off): one follow-up per stage, then advance; no deflection logging.
    sc("legacy_mode", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("Payments.", M("tooGeneric", True)),         # depth0 → L1
        adv("Stuff.", M("tooGeneric", True)),            # depth1 ≥ cap 1 → advance
        adv("Infosys.", {**M("evasive", True), **DYN}),  # skim stage has no branches → dynamic
    ], deep=False),
    # 14. Persistent deflection: 3 evasive/tooGeneric in one stage → concern (once).
    sc("deflection", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("Can't say.", M("evasive", True)),
        adv("Nope.", {**M("evasive", True), **DYN}),
        adv("Pass.", {**M("tooGeneric", True), **DYN}),
        adv("Still no.", {**M("evasive", True), **DYN}),
    ]),
    # 15. Unparseable / schema-invalid M4 → unclear fallback (needsFollowup) → dynamic; repaired JSON path.
    sc("bad_m4", legacy_plan(), [
        START,
        adv("Pune", {"m4_evaluator_fast": "not json"}),
        # Trailing comma → repair path (repaired=1) → tooGeneric → L1 branch.
        adv("Payments.", {"m4_evaluator_fast": '{"classification": "tooGeneric", "confidence": 0.8, '
                                               '"needsFollowup": true, "followupHint": null, "ack": "So",}'}),
        # Truncated JSON the repairer cannot fix → unclear fallback → no ifUnclear branch → dynamic.
        adv("Uh.", {**{"m4_evaluator_fast": '{"classification": "too_generic", "confidence": 85, "ack": "So"'}, **DYN}),
    ]),
    # 16. Recall-aware ack latch + v13 shapes over a longer run.
    sc("recall_ack", legacy_plan(), [
        START,
        adv("Pune, and I love Kafka.", M(ack="You mentioned Kafka earlier — that connects.")),
        adv("I built the Kafka consumers.", M(ack="You mentioned Kafka — that ties back nicely.")),
        adv("Infosys QA.", M(ack="Right — QA, got it.")),
        adv("2019-2021.", M(ack="Hmm — that adds up.")),
    ]),
    # 17. M1 v10 plan: no greeting prefix, candidateAddendum forced skip, silent closing skipped.
    sc("v10", v10_plan(), [
        START,
        adv("Bengaluru.", M()),
        adv("Airflow DAGs.", M("tooGeneric", True)),
        adv("The orders DAG.", M()),
        adv("The fraud model.", M()),
        adv("No.", M()),                                  # candidateAddendum → closing empty → closingMessage
    ]),
    # 18. Domain plan: m4_domain, tool ruled out → generic variant + sanitizer, nested domain branches.
    sc("domain", domain_plan(), [
        START,
        adv("I've done finance ops for 6 years.",
            MD(ack="Six years — solid.", tools=[{"questionTool": None, "state": "unknown", "confirmedTools": ["NetSuite"]}])),
        adv("I haven't used Oracle EBS, mostly NetSuite.",
            MD("insufficient", True, ack="Got it —", tools=[{"questionTool": "Oracle EBS", "state": "ruled_out",
                                                          "bestReplacement": "NetSuite"}])),
        adv("In NetSuite I ran reconciliations.", MD()),
        adv("Not sure.", MD("insufficient", True, ack="")),
        adv("Still unsure.", MD("insufficient", True)),
        adv("Hmm.", {**MD("insufficient", True), "dynamic_followup": "What was the first screen you opened in Oracle EBS?"}),
        # Domain acks are prepended verbatim (no v13 validator) → recall latch.
        adv("Learn by doing.", MD(ack="You mentioned NetSuite earlier — that connects.")),
    ], models={"m4_domain": "dom-model"}),
    # 19. Domain answer+wait with a ruleout on the same turn (queued text swept).
    sc("domain_wait", domain_plan(), [
        START,
        adv("Background in AP.", MD(wait=True, tools=[{"questionTool": "Oracle EBS", "state": "ruled_out"}])),
        adv("back", {}),
    ]),
    # 19b. Reconnect on a domain plan: start() re-poses stage 0 through the sanitizer.
    sc("domain_reconnect", {**domain_plan(), "stages": [
        stage("background_intro", q="To start, how long have you used Oracle EBS?", claim=None, depth=0,
              toolSlots=[{"jobTool": "Oracle EBS"}], primaryQuestionGeneric="To start, how long have you used ${actualTool}?"),
        *domain_plan()["stages"][1:]]}, [
        START,
        adv("Five years.", MD()),
    ], initialState=full_state(toolState={"ruledOut": {"oracleebs": {"jobTool": "Oracle EBS", "replacement": "SAP",
                                                                     "stageId": "x"}}, "confirmedTools": ["SAP"]})),
    # 19c. Closing silence: no evaluation, no hold → normal end with the default closing (no closingMessage).
    sc("closing_silence", legacy_plan(closing_message=None), [
        START, adv("Pune", M()), adv("Payments.", M()), adv("Infosys.", M()), adv("2019.", M()),
        adv("", {}),
    ]),
    # 19d. META hold with no responseIfNo (re-ask the asked question) + pause counter, then a real answer resets.
    sc("meta_fallback", legacy_plan(), [
        START, adv("Pune", M()),
        adv("hold on please", M(nqc="no", rin=None, wait=True, reasoning="Candidate asked to pause.")),
        adv("Sorry, can you repeat?", M(nqc="no", rin="   ", reasoning="sensitive identity")),
        adv("I owned the ledger service.", M()),
    ]),
    # 19e. Stage depth cap: chronology (budget 2): L1, then dynamic (string L1 → no L2), then cap → advance.
    sc("stage_cap", legacy_plan(), [
        START, adv("Pune", M()), adv("Payments.", M()), adv("Infosys.", M()),
        adv("2018 Razorpay, 2019 Infosys.", M("dateConflict", True)),
        adv("Not sure.", {**M("dateConflict", True), **DYN}),
        adv("Still not sure.", M("dateConflict", True)),
    ]),
    # 19f. Global cap on an M1 v10 plan: closing has no question → no jump.
    sc("v10_global_cap", v10_plan(), [
        START, adv("Airflow.", M("tooGeneric", True)),
    ], initialState=full_state(stageIdx=1, globalFollowupCount=18)),
    # 20. Missing / invalid plan → PlanUnavailableError on start and advance.
    sc("no_plan", None, [START, adv("hi", M())], noPlan=True),
    sc("invalid_plan", {"candidateName": "X", "stages": "nope"}, [START, adv("hi", M())]),
    # 21. Dynamic generator returns nothing usable → BrainUnavailableError propagates.
    sc("dyn_empty", legacy_plan(), [
        START,
        adv("Pune", M()),
        adv("Stuff.", {**M("ownershipUnclear", True, ack=None), "dynamic_followup": '""'}),
    ]),
]

KNOWN_ERRORS = ("PlanUnavailableError", "BrainUnavailableError")


def _norm_error(rec: dict) -> dict:
    if "error" in rec:
        cls = rec["error"].split(":", 1)[0]
        rec["error"] = cls if cls in KNOWN_ERRORS else "Error"
    return rec


def _run_python(scenarios: list) -> list:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp}/brain.db", "PYTHONPATH": str(BACKEND)}
        proc = subprocess.run(
            [sys.executable, "-c", "from tests.parity.ts_orchestrator.py_driver import main; main()", str(out)],
            input=json.dumps(scenarios), capture_output=True, text=True, cwd=BACKEND, env=env,
        )
        assert proc.returncode == 0, proc.stderr[-4000:]
        return json.loads(out.read_text())


@pytest.fixture(scope="module")
def runs():
    ts = ts_eval_batch("(m, s) => m.runScenario(s)", [[s] for s in SCENARIOS])
    py = _run_python(SCENARIOS)
    return {s["name"]: ([_norm_error(r) for r in t], [_norm_error(r) for r in p]) for s, t, p in zip(SCENARIOS, ts, py)}


def _diff(a, b, path=""):
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return f"{path}: {a!r} != {b!r}"
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f"{path}.{k}: missing on {'py' if k not in a else 'ts'} ({a.get(k, b.get(k))!r})"
            d = _diff(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: len {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = _diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if a == b else f"{path}: py={a!r} ts={b!r}"


@requires_ts
@pytest.mark.parametrize("name", [s["name"] for s in SCENARIOS])
def test_scenario_matches_typescript(runs, name):
    ts, py = runs[name]
    assert len(ts) == len(py)
    for i, (t, p) in enumerate(zip(ts, py)):
        d = _diff(p, t, f"step{i}")
        assert d is None, d


def _steps(runs, name):
    return runs[name][0]  # TS transcript (Python is asserted equal above)


def _r(step):
    return step["result"]


@requires_ts
def test_expected_outcomes_from_ts_code_path(runs):
    """Branch-coverage guards: the outcome each scenario was written to reach."""
    h = _steps(runs, "happy")
    assert [_r(s).get("branchFired") for s in h[1:]] == [
        None, "ifTooGeneric", "ifTooGeneric/ifEvasive", "dynamic", None, None, "ifDateConflict", None,
        "closingMessage", "closingMessage"]
    assert h[4]["result"]["dynamic"] is True and h[4]["llmCalls"][-1]["callType"] == "dynamic_followup"
    assert h[9]["result"]["interviewComplete"] is True and h[10]["result"]["interviewComplete"] is True
    # The ack is prepended BEFORE stripLegacyProgressArtifacts runs, so a
    # leading "Almost done — one more question." survives behind it (TS quirk).
    assert "Almost done — one more question." in h[1]["result"]["nextQuestion"]
    # "Great answer!" in the authored L1 branch is removed by the tone gate.
    assert "Great answer" not in h[2]["result"]["nextQuestion"]
    assert h[1]["state"]["coveredTopics"] == ["opening"]

    assert [_r(s)["branchFired"] for s in _steps(runs, "placeholders")[2:]] == ["dynamic", "dynamic"]

    ml = _steps(runs, "meta_ladder")
    assert [_r(s)["branchFired"] for s in ml[2:5]] == ["meta", "meta", None]
    assert ml[3]["state"]["consecutiveProtectedTopicCount"] == 1 and ml[3]["state"]["consecutiveOffTopicCount"] == 1
    assert ml[4]["result"]["nextStageId"] == "employmentSkim0"
    assert ml[4]["state"]["processLog"][-1]["reason"] == "consecutive_meta_count_>=3"

    si = _steps(runs, "silence")
    assert [_r(s)["branchFired"] for s in si[1:6]] == ["silence_hold", None, "silence_hold", "silence_hold", None]
    assert si[1]["result"]["nextQuestion"].startswith("Sorry, I didn't catch that")
    assert si[5]["result"]["nextStageId"] == "employmentSkim0"

    oc = _steps(runs, "opening_city")
    assert [_r(s)["branchFired"] for s in oc[1:3]] == ["meta", None]
    assert oc[2]["state"]["processLog"][-1]["phase"] == "opening_city_unclear"

    aw = _steps(runs, "answer_wait")
    assert [_r(s)["branchFired"] for s in aw[2:5]] == ["answer_plus_wait_hold", "answer_plus_wait_silence_hold",
                                                      "answer_plus_wait_resume"]
    assert aw[4]["llmCalls"] == [] and aw[4]["result"]["nextQuestion"] == aw[2]["state"]["pendingNextQuestionText"]

    cw = _steps(runs, "closing_wait")
    assert _r(cw[5])["branchFired"] == "answer_plus_wait_hold"
    assert _r(cw[6])["branchFired"] == "closingMessage" and _r(cw[6])["interviewComplete"] is True
    assert _r(cw[7])["nextQuestion"] is None and _r(cw[7])["branchFired"] is None

    cm = _steps(runs, "closing_meta")
    assert [_r(s)["branchFired"] for s in cm[5:8]] == ["meta", "meta", "closingMessageForced"]
    assert _r(cm[8])["nextQuestion"] is None and cm[8]["llmCalls"] == []
    assert cm[6]["state"]["forceCloseAfterNextAnswer"] == 1

    om = _steps(runs, "opening_mismatch")
    assert _r(om[1])["branchFired"] == "dynamic" and om[1]["state"]["openingMismatchHandled"] == 1
    assert om[1]["state"]["concerns"][0]["classification"] == "inconsistent"

    assert _r(_steps(runs, "global_cap")[1])["nextStageId"] == "closing"
    sk = _steps(runs, "skim_dropout")[1]
    assert _r(sk)["nextStageId"] == "chronology" and sk["state"]["processLog"][-1]["reason"] == "turnBudget"

    lm = _steps(runs, "legacy_mode")
    assert [_r(s)["branchFired"] for s in lm[2:5]] == ["ifTooGeneric", None, "dynamic"]

    df = _steps(runs, "deflection")
    assert any(c["classification"] == "persistentDeflection" for c in df[4]["state"]["concerns"])
    assert sum(c["classification"] == "persistentDeflection" for c in df[5]["state"]["concerns"]) == 1

    bm = _steps(runs, "bad_m4")
    assert bm[1]["evalRow"]["classification"] == "unclear"
    assert bm[2]["evalRow"]["repaired"] == 1 and _r(bm[2])["branchFired"] == "ifTooGeneric"
    assert bm[3]["evalRow"]["classification"] == "unclear" and _r(bm[3])["branchFired"] == "dynamic"

    assert _steps(runs, "recall_ack")[-1]["state"]["recallAwareAckUsed"] in (0, 1)

    v = _steps(runs, "v10")
    assert not v[0]["result"]["firstQuestion"].startswith("Hey Priya, hope")
    assert _r(v[-1])["branchFired"] == "closingMessage"
    assert v[-1]["state"]["processLog"][-1]["reason"] == "emptyPrimaryQuestion"

    d = _steps(runs, "domain")
    assert all(c["callType"] == "m4_domain" for s in d[1:] for c in s["llmCalls"] if c["callType"].startswith("m4"))
    assert "NetSuite" in _r(d[2])["nextQuestion"] or "Oracle EBS" not in _r(d[2])["nextQuestion"]
    assert d[2]["state"]["toolState"]["ruledOut"]

    dw = _steps(runs, "domain_wait")
    assert _r(dw[1])["branchFired"] == "answer_plus_wait_hold" and _r(dw[2])["branchFired"] == "answer_plus_wait_resume"

    assert d[-1]["state"]["recallAwareAckUsed"] == 1

    dr = _steps(runs, "domain_reconnect")
    assert "SAP" in dr[0]["result"]["firstQuestion"] and "Oracle EBS" not in dr[0]["result"]["firstQuestion"]

    cs = _steps(runs, "closing_silence")
    assert cs[5]["llmCalls"] == [] and _r(cs[5])["branchFired"] == "closingMessage"
    assert _r(cs[5])["nextQuestion"].startswith("Thanks so much, Alex.")

    mf = _steps(runs, "meta_fallback")
    assert _r(mf[2])["branchFired"] == "meta" and _r(mf[2])["isWait"] is True
    assert _r(mf[2])["nextQuestion"] == mf[1]["result"]["nextQuestion"]  # re-asks the question as heard
    assert mf[2]["state"]["consecutivePauseCount"] == 1 and mf[3]["state"]["consecutiveMetaCount"] == 2
    assert mf[3]["state"]["consecutiveProtectedTopicCount"] == 1 and mf[4]["state"]["consecutiveMetaCount"] == 0

    sc_ = _steps(runs, "stage_cap")
    assert [_r(s)["branchFired"] for s in sc_[4:7]] == ["ifDateConflict", "dynamic", None]
    assert _r(sc_[6])["nextStageId"] == "closing"

    assert _r(_steps(runs, "v10_global_cap")[1])["nextStageId"] != "closing"
    assert _r(_steps(runs, "skim_dropout")[1])["branchFired"] is None

    assert [s.get("error") for s in _steps(runs, "no_plan")] == ["PlanUnavailableError", "PlanUnavailableError"]
    assert [s.get("error") for s in _steps(runs, "invalid_plan")] == ["PlanUnavailableError", "PlanUnavailableError"]
    assert _steps(runs, "dyn_empty")[2].get("error") == "BrainUnavailableError"
