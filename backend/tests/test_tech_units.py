"""Buddy Tech — pure units: sandbox, clarification fast path, intents,
signals, policy engine, aggregator, problem-bank integrity."""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace

import pytest

from buddy.tech import policy
from buddy.tech.bank.coding import CODING_PROBLEMS
from buddy.tech.bank.conversational import BEHAVIORAL_PROBLEMS, DESIGN_PROBLEMS, DISCUSSION_PROBLEMS
from buddy.tech.clarify import detect_intent, find_all_clarifications, heuristic_signals, match_clarification
from buddy.tech.constants import PHASE_APPROACH, PHASE_CLARIFY, PHASE_CODE, PHASE_TEST
from buddy.tech.problem_bank import _expected_from_reference, validate_problem
from buddy.tech.resolver import normalize_tech_config
from buddy.tech.sandbox import Sandbox, TestCase, outputs_match
from buddy.tech.scoring import _is_excerpt, adjust_section, decide_hire_level, weighted_score
from buddy.tech.state import new_section_state, new_state

MIN = 60_000

PAIR = next(p for p in CODING_PROBLEMS if p["id"] == "pair_sum")
SIG = PAIR["signature"]
CASES = [TestCase(0, [[2, 7, 11, 15], 9], [0, 1], True), TestCase(1, [[3, 3], 6], [0, 1], False)]
GOOD_PY = "def pair_sum(nums, target):\n    seen = {}\n    for i, x in enumerate(nums):\n        if target - x in seen:\n            return [seen[target - x], i]\n        seen[x] = i\n"


# ── sandbox ──────────────────────────────────────────────────────────────────
def test_sandbox_grades_python():
    r = Sandbox().run("python", GOOD_PY, SIG, CASES, 6)
    assert (r.passed, r.failed, r.pass_rate, r.error_kind) == (2, 0, 1.0, None)
    # Hidden case details never leave the server.
    hidden = next(c for c in r.results if not c.visible)
    assert hidden.args is None and hidden.expected is None and hidden.actual is None


def test_sandbox_reports_compile_error_with_line():
    r = Sandbox().run("python", "def pair_sum(nums, target)\n    return 1\n", SIG, CASES, 6)
    assert r.error_kind == "compile_error" and "line 1" in r.error


def test_sandbox_timeout_marks_unfinished_cases():
    r = Sandbox().run("python", "def pair_sum(n, t):\n    while True:\n        pass\n", SIG, CASES, 1.5)
    assert r.error_kind == "timeout" and r.passed == 0 and r.failed == 2


def test_sandbox_requires_named_function():
    r = Sandbox().run("python", "def other():\n    return 1\n", SIG, CASES, 6)
    assert r.error_kind == "compile_error" and "pair_sum" in r.error


def test_docker_engine_failure_is_not_a_candidate_failure(monkeypatch):
    runner = Sandbox()
    runner.cfg = replace(runner.cfg, sandbox="docker")

    def failed_docker(cmd, **kwargs):
        assert "--pull=never" in cmd
        return subprocess.CompletedProcess(cmd, 125, b"", b"Docker engine unavailable")

    monkeypatch.setattr(subprocess, "run", failed_docker)
    result = runner.run("python", GOOD_PY, SIG, CASES, 6)
    assert result.error_kind == "sandbox_error"
    assert result.total == result.failed == 0 and result.results == []


@pytest.mark.skipif(shutil.which("sandbox-exec") is None, reason="macOS sandbox only")
def test_sandbox_blocks_network_and_writes():
    code = "def pair_sum(n, t):\n    open('/tmp/../Users/buddy_escape_test.txt', 'w').write('x')\n    return [0, 1]\n"
    r = Sandbox().run("python", code, SIG, CASES[:1], 6)
    assert r.passed == 0 and "Error" in (r.results[0].error or "")


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_sandbox_grades_javascript_and_has_no_require():
    good = "function pairSum(a, t){ const m = new Map(); for (let i = 0; i < a.length; i++){ if (m.has(t - a[i])) return [m.get(t - a[i]), i]; m.set(a[i], i); } }"
    assert Sandbox().run("javascript", good, SIG, CASES, 6).passed == 2
    r = Sandbox().run("javascript", "function pairSum(){ return require('fs') }", SIG, CASES[:1], 6)
    assert "require is not defined" in (r.results[0].error or "")


def test_outputs_match_modes():
    assert outputs_match([1, 0], [0, 1], "unordered")
    assert not outputs_match([1, 0], [0, 1], "exact")
    assert outputs_match((1, 2), [1, 2])
    assert outputs_match(0.1 + 0.2, 0.3, "float")
    assert outputs_match([[2, 1], [3]], [[3], [1, 2]], "unordered_nested")


# ── bank integrity ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("problem", CODING_PROBLEMS + DESIGN_PROBLEMS, ids=lambda p: p["id"])
def test_bank_entries_valid(problem):
    assert validate_problem(problem) == []
    assert len(problem["hint_ladder"]) == 4
    for c in problem.get("clarifications", []):
        assert c.get("keywords"), f"{problem['id']}: clarification without keywords: {c['q']}"


def test_pair_sum_fixtures_each_have_one_distinct_index_pair():
    for index, fixture in enumerate(PAIR["tests"]):
        nums, target = fixture["gen"]() if "gen" in fixture else fixture["args"]
        counts = {}
        valid_pairs = 0
        for num in nums:
            valid_pairs += counts.get(target - num, 0)
            counts[num] = counts.get(num, 0) + 1
        assert valid_pairs == 1, index


@pytest.mark.parametrize("problem", CODING_PROBLEMS, ids=lambda p: p["id"])
def test_reference_solution_passes_its_own_visible_tests(problem):
    tests = [t for t in problem["tests"] if t.get("visible")]
    cases = [TestCase(i, t["args"], _expected_from_reference(problem, t["args"]), True) for i, t in enumerate(tests)]
    r = Sandbox().run("python", problem["reference_solution"]["python"], problem["signature"], cases, 6)
    assert r.passed == len(cases), r.as_dict()


@pytest.mark.parametrize("problem", CODING_PROBLEMS, ids=lambda p: p["id"])
def test_starter_code_names_the_signature_function(problem):
    for lang, code in problem["starter_code"].items():
        assert problem["signature"][lang] in code


def test_behavioral_entries_have_followups():
    for p in BEHAVIORAL_PROBLEMS:
        assert p["follow_ups"] and p["extra"]["competency"]


# ── clarification fast path + intents ────────────────────────────────────────
TABLE = PAIR["clarifications"]


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Can the array be empty?", "Can the array be empty?"),
        ("are there duplicate values in the input?", "Can values repeat?"),
        ("Is the array sorted already?", "Is the array sorted?"),
        ("Can I use the same element twice?", "Can I use the same element twice?"),
        ("What if there's no solution?", "What if there's no answer?"),
    ],
)
def test_clarification_matches(question, expected):
    row = match_clarification(question, TABLE)
    assert row is not None and row["q"] == expected


def test_clarification_unknown_question_not_matched():
    assert match_clarification("What's the weather like today?", TABLE) is None


def test_multiple_clarifications_in_one_breath():
    rows = find_all_clarifications("Can the array be empty? And can values be negative?", TABLE)
    assert {r["q"] for r in rows} == {"Can the array be empty?", "Can numbers be negative?"}


@pytest.mark.parametrize(
    "text, intent",
    [
        ("Can I get a hint?", "hint"),
        ("I'm stuck here", "hint"),
        ("I think I'm done", "done"),
        ("could you repeat the question", "repeat"),
        ("how am I doing?", "progress"),
        ("no more questions, thanks", "no_more"),
        ("is the input sorted?", "question"),
        ("so I loop over the array and keep a map", None),
    ],
)
def test_detect_intent(text, intent):
    assert detect_intent(text) == intent


def test_heuristic_signals_complexity_and_approach():
    s = heuristic_signals("I'd use a hash map and scan the array once, so it's O(n) time and O(n) space.")
    assert "O(n)" in s["statedComplexity"] and s["statedApproach"]
    assert heuristic_signals("Is the array sorted?")["statedApproach"] is None


# ── config ───────────────────────────────────────────────────────────────────
def test_normalize_config_defaults_and_bounds():
    cfg = normalize_tech_config({"target_level": "l9", "format": "nope", "languages": ["cobol"]})
    assert cfg["targetLevel"] == "L4" and cfg["format"] == "coding" and cfg["languages"] == ["python", "javascript"]
    assert cfg["sections"][0]["type"] == "intro" and cfg["sections"][-1]["type"] == "close"
    cfg = normalize_tech_config({"tech_policy": {"hint_penalty": {"direction": 0.5}}})
    assert cfg["policy"]["hintPenalty"][2] == 0.5


# ── policy engine ────────────────────────────────────────────────────────────
def _ctx(phase, minutes_in=0.0, *, section_minutes=30, buddy_ago=5.0, phase_ago=None):
    now = 10_000_000_000
    st = new_state(now - int(minutes_in * MIN))
    st["sectionStartedAt"] = now - int(minutes_in * MIN)
    st["phase"] = phase
    st["phaseStartedAt"] = now - int((phase_ago if phase_ago is not None else minutes_in) * MIN)
    st["lastAlanAt"] = now - int(buddy_ago * MIN)
    sec = {"sectionId": "coding_1", "type": "coding", "minutes": section_minutes}
    plan = {"durationMinutes": 45}
    return now, st, sec, plan


def _tick(phase, ss=None, activity=None, **kw):
    now, st, sec, plan = _ctx(phase, **kw)
    act = {"codeChars": 200, "phaseStartedAt": st["phaseStartedAt"], "lastTypingAt": now, "lastSpeechAt": now, **(activity or {})}
    return policy.tick(plan=plan, state=st, section=sec, sec_state=ss or new_section_state("p"), activity=act, now=now, allow_hints=True)


def test_tick_quiet_while_progressing():
    ss = new_section_state("p")
    ss["approachStated"] = "hash map"
    now = 10_000_000_000
    assert _tick(PHASE_CODE, ss, {"lastMeaningfulChangeAt": now - MIN}, minutes_in=5, phase_ago=2) is None


def test_tick_offers_hint_when_stuck():
    ss = new_section_state("p")
    ss["approachStated"] = "x"
    d = _tick(PHASE_CODE, ss, {"lastMeaningfulChangeAt": 10_000_000_000 - 6 * MIN, "lastTypingAt": 10_000_000_000}, minutes_in=8, phase_ago=6)
    assert d == {"action": "give_hint", "level": 1, "trigger": "policy"}


def test_tick_never_hints_twice_within_gap():
    ss = new_section_state("p")
    ss["hints"] = [{"level": 1, "at": 10_000_000_000 - MIN, "trigger": "policy"}]
    d = _tick(PHASE_CODE, ss, {"lastMeaningfulChangeAt": 10_000_000_000 - 9 * MIN}, minutes_in=12, phase_ago=9)
    assert d is None or d["action"] != "give_hint"


def test_tick_hard_stop_at_deadline():
    assert _tick(PHASE_CODE, minutes_in=31)["action"] == "move_on"


def test_tick_ten_minute_warning_once():
    ss = new_section_state("p")
    ss["approachStated"] = "x"
    d = _tick(PHASE_CODE, ss, {"lastMeaningfulChangeAt": 10_000_000_000}, minutes_in=21)
    assert d["action"] == "time_check" and d["mark"] == "ten"
    ss["timeChecks"].append("ten")
    d = _tick(PHASE_CODE, ss, {"lastMeaningfulChangeAt": 10_000_000_000}, minutes_in=21)
    assert d is None or d.get("mark") != "ten"


def test_tick_idle_check_in_quiet_phase():
    ss = new_section_state("p")
    ss["approachStated"] = "x"
    now = 10_000_000_000
    d = _tick(PHASE_TEST, ss, {"lastMeaningfulChangeAt": now - MIN, "lastTypingAt": now - 4 * MIN, "lastSpeechAt": now - 4 * MIN}, minutes_in=5, phase_ago=1)
    assert d["action"] == "idle_check"


def test_tick_visible_pass_moves_to_test_silently():
    d = _tick(PHASE_CODE, activity={"lastRun": {"passed": 3, "total": 3, "failed": 0}}, minutes_in=5)
    assert d == {"action": "silent_phase", "phase": PHASE_TEST}


def test_tick_code_during_planning_asks_approach_once():
    now = 10_000_000_000
    d = _tick(PHASE_CLARIFY, activity={"lastMeaningfulChangeAt": now}, minutes_in=2)
    assert d["action"] == "ask_approach" and d["phase"] == PHASE_APPROACH
    ss = new_section_state("p")
    ss["asked"].append("approach")
    assert _tick(PHASE_APPROACH, ss, {"lastMeaningfulChangeAt": now}, minutes_in=3) == {"action": "silent_phase", "phase": PHASE_CODE}


def test_tick_points_to_repeated_failure():
    ss = new_section_state("p")
    ss["approachStated"] = "x"
    now = 10_000_000_000
    d = _tick(PHASE_CODE, ss, {"lastRun": {"passed": 1, "failed": 2, "total": 3, "at": now - 3 * MIN, "failingKey": "0:[0,0]"}, "failingRunStreak": 2, "lastMeaningfulChangeAt": now - MIN}, minutes_in=10, phase_ago=5)
    assert d == {"action": "point_to_failure", "failingKey": "0:[0,0]"}


def test_allowed_actions_quiet_phase_includes_silence():
    acts = policy.allowed_actions("coding", PHASE_CODE, new_section_state(), addressed=False)
    assert "stay_silent" in acts and "probe" not in acts


# ── aggregator ───────────────────────────────────────────────────────────────
BASE = {"problem_solving": 4, "coding": 4, "verification": 4, "complexity": 4, "communication": 4}


def _adjust(**kw):
    args = dict(hidden_pass_rate=1.0, large_failed=False, hints=[], hint_penalty={1: 0, 2: 0.25, 3: 0.75, 4: 1.5},
                visible_runs=2, complexity_stated=True, test_prompted_before_run=False, edge_cases_raised=1)
    args.update(kw)
    return adjust_section("coding", dict(BASE), **args)


def test_hidden_test_caps():
    assert _adjust(hidden_pass_rate=0.4)[0]["coding"] == 2.0
    assert _adjust(hidden_pass_rate=0.8)[0]["coding"] == 3.0
    assert _adjust(hidden_pass_rate=0.0)[0]["coding"] == 1.0


def test_hint_penalties_and_reveal_cap():
    final, rules = _adjust(hints=[{"level": 2}, {"level": 3}])
    assert final["problem_solving"] == 3.0 and any(r["rule"] == "hint_penalty" for r in rules)
    final, _ = _adjust(hints=[{"level": 1}, {"level": 2}, {"level": 3}, {"level": 4}])
    assert final["problem_solving"] <= 2.0


def test_efficiency_untested_and_no_complexity_caps():
    assert _adjust(large_failed=True)[0]["problem_solving"] == 2.5
    assert _adjust(visible_runs=0, edge_cases_raised=0)[0]["verification"] == 2.0
    assert _adjust(complexity_stated=False)[0]["complexity"] == 2.0


def test_bar_table_and_core_floor():
    strong = [{"sectionId": "coding_1", "type": "coding", "minutes": 30, "final": {d: 4.5 for d in BASE}}]
    assert decide_hire_level("L4", strong, [], [])["hireLevel"] == "strong_hire"
    mid = [{"sectionId": "coding_1", "type": "coding", "minutes": 30, "final": {**{d: 4.5 for d in BASE}, "coding": 2.5}}]
    d = decide_hire_level("L4", mid, [], [])
    assert d["hireLevel"] == "lean_hire" and any(r["rule"] in ("core_dimension_below_bar", "coding_below_bar") for r in d["rules"])
    same = [{"sectionId": "coding_1", "type": "coding", "minutes": 30, "final": {d: 3.4 for d in BASE}}]
    assert decide_hire_level("L3", same, [], [])["hireLevel"] == "hire"
    assert decide_hire_level("L5", same, [], [])["hireLevel"] == "lean_no_hire"


def test_integrity_red_flag_forces_no_hire():
    strong = [{"sectionId": "coding_1", "type": "coding", "minutes": 30, "final": {d: 5 for d in BASE}}]
    d = decide_hire_level("L4", strong, ["copied_solution"], ["copied_solution"])
    assert d["hireLevel"] == "no_hire"


def test_warmup_weighs_less_than_main_problem():
    warm = {"sectionId": "warmup_1", "type": "warmup", "minutes": 8, "final": {d: 5 for d in BASE}}
    main = {"sectionId": "coding_1", "type": "coding", "minutes": 27, "final": {d: 3 for d in BASE}}
    assert decide_hire_level("L4", [warm, main], [], [])["weightedScore"] < 3.3


def test_ratings_evidence_requires_excerpt_from_its_source():
    source = "I record the baseline. Next, I run the same check on a holdout."
    assert _is_excerpt("record the baseline… same check on a holdout", source)
    assert not _is_excerpt("I run the check on the training split", source)
    assert not _is_excerpt("holdout…baseline", source)
    assert not _is_excerpt("...", source)


def test_configured_faq_returns_only_a_matching_stored_answer():
    from buddy.tech.brain import _configured_faq_answer

    faq = ["Q: What does the team work on? A: The team owns payments reliability."]
    assert _configured_faq_answer("What does the team work on?", faq) == "The team owns payments reliability."
    assert _configured_faq_answer("Where does the team work?", faq) is None


def test_unattempted_section_is_not_scored():
    from buddy.tech.scoring import _attempted

    sec = {"type": "behavioral", "sectionId": "behavioral_1"}
    assert not _attempted("s", sec, [{"role": "interviewer", "text": "Tell me about a project"}, {"role": "candidate", "text": "ok"}])
    assert _attempted("s", sec, [{"role": "candidate", "text": "I led the migration of our payments service to a new queue last year"}])


@pytest.mark.parametrize("problem", DISCUSSION_PROBLEMS, ids=lambda p: p["id"])
def test_discussion_topics_valid(problem):
    assert validate_problem(problem) == []
    assert problem["kind"] == "discussion" and problem["follow_ups"]
    # every level gets at least one follow-up after the escalation filter
    assert any(f["escalation"] == 1 for f in problem["follow_ups"])


def test_tech_screen_preset():
    cfg = normalize_tech_config({"format": "tech_screen"})
    assert [s["type"] for s in cfg["sections"]] == ["intro", "experience_deep_dive", "tech_discussion", "candidate_questions", "close"]
    assert policy.allowed_actions("tech_discussion", "discuss", new_section_state(), addressed=True)[0] == "answer_clarification"


# ── latency + key points ─────────────────────────────────────────────────────
from buddy.tech.bank.conversational import KEY_POINTS  # noqa: E402
from buddy.tech.clarify import covered_points, edge_case_mention  # noqa: E402


def test_key_point_coverage_by_keywords():
    points = KEY_POINTS["disc_api_design"]
    got = covered_points("We used idempotency keys so retries are safe, and v2 kept backward compatibility.", points)
    assert set(got) == {"idempotency", "versioning"}
    assert covered_points("", points) == []


def test_edge_case_mentions_recorded_without_llm():
    assert "empty" in edge_case_mention("okay and if the array is empty I just return nothing")
    assert edge_case_mention("now I loop over the list") is None


@pytest.mark.parametrize(
    "stype, phase, wanted",
    [
        ("coding", "code", ["addressedAlan", "doneWithSection"]),
        ("coding", "approach", ["statedApproach", "statedComplexity", "approachOptimal", "raisedEdgeCase"]),
        ("tech_discussion", "discuss", ["doneWithSection"]),
        ("behavioral", "discuss", []),
        ("candidate_questions", "discuss", []),
    ],
)
def test_signals_wanted_per_phase(stype, phase, wanted):
    assert policy.signals_wanted(stype, phase) == wanted


def test_m4_schema_is_minimal_and_utterance_first():
    from buddy.tech.brain import _m4_schema

    s = _m4_schema(["probe", "follow_up", "acknowledge"], [], ["idempotency"])
    assert list(s["properties"])[:2] == ["utterance", "action"]
    assert "signals" not in s["properties"] and s["properties"]["probePoint"]["enum"] == ["idempotency"]
    s = _m4_schema(["stay_silent", "acknowledge"], ["addressedAlan", "doneWithSection"], [])
    assert set(s["properties"]["signals"]["properties"]) == {"addressedAlan", "doneWithSection"}


def test_uncovered_skips_covered_probed_and_upcoming_followups():
    from buddy.tech.brain import TechBrain

    points = KEY_POINTS["disc_api_design"]
    ss = {"coveredPoints": ["contract"], "probedPoints": ["auth"]}
    upcoming = [{"spoken": "What happens if a client sends the same create request twice?"}]
    left = [p["id"] for p in TechBrain._uncovered(ss, points, upcoming)]
    assert left == ["versioning", "errors_paging"]


def test_every_design_and_discussion_topic_has_key_points():
    for p in DESIGN_PROBLEMS + DISCUSSION_PROBLEMS:
        pts = p["extra"]["keyPoints"]
        assert len(pts) >= 4 and all(x["keywords"] and x["probe"].endswith("?") for x in pts)


def test_validator_strips_praise_rejects_echo_and_code():
    from buddy.tech.brain import TechBrain, _strip_praise

    assert _strip_praise("That's an interesting approach. How do you keep the contract clear?") == "How do you keep the contract clear?"
    out = TechBrain._validate_m4({"action": "defer_unknown", "utterance": "Is it multi-threaded?"}, ["defer_unknown"], {}, 10, "Is it multi-threaded?")
    assert out["utterance"] == ""
    out = TechBrain._validate_m4({"action": "probe", "utterance": "Try this: def f(x): return x"}, ["probe"], {}, 10, "")
    assert out["utterance"] == ""


def test_leading_probes_are_detected():
    from buddy.tech.brain import _LEADING_RE

    assert _LEADING_RE.search("Have you considered reading the query plan first?")
    assert not _LEADING_RE.search("How would you see what the database is actually doing with that query?")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("That sounds like a practical approach. How do you cover edge cases?", "How do you cover edge cases?"),
        ("That's a reasonable answer. What would change at ten times the load?", "What would change at ten times the load?"),
        ("Okay. How do you handle retries?", "Okay. How do you handle retries?"),
        ("Got it. Which metrics would you look at?", "Got it. Which metrics would you look at?"),
    ],
)
def test_assessment_sentences_are_dropped(text, expected):
    from buddy.tech.brain import _strip_praise

    assert _strip_praise(text) == expected


# ── tailoring ────────────────────────────────────────────────────────────────
from buddy.tech.profile import CandidateContext, complexity_rank, deep_dive_problem, meets_optimal, relevance  # noqa: E402

DEMO_EXPERIENCES = [
    {"company": "Razorpay", "title": "Senior Software Engineer, Payments Core", "ends_at": None,
     "description": "Tech lead for the settlements service (Go, PostgreSQL, Kafka). Designed an idempotent ledger-posting API. Introduced OpenTelemetry tracing."},
    {"company": "Delhivery", "title": "Software Engineer II", "ends_at": {"year": 2021},
     "description": "Built the shipment-tracking event pipeline in Python."},
]


def test_relevance_prefers_topics_the_job_mentions():
    by_id = {p["id"]: p for p in DISCUSSION_PROBLEMS}
    jd = "backend role: design rest apis with idempotency, postgres query tuning and on-call incident response"
    assert relevance(by_id["disc_api_design"], jd) > relevance(by_id["disc_testing"], jd)
    assert relevance(by_id["disc_databases"], jd) >= 1 and relevance(by_id["disc_debugging"], jd) >= 1
    assert relevance(by_id["disc_api_design"], "") == 0


def test_deep_dive_uses_the_most_relevant_role_and_a_concrete_claim():
    ctx = CandidateContext(name="Priya", experiences=DEMO_EXPERIENCES, job_description="Go and Kafka payments platform")
    p = deep_dive_problem(ctx, "experience_deep_dive_1")
    assert "Senior Software Engineer at Razorpay" in p["statement"]
    assert p["followUps"][0]["spoken"].startswith("You mention you designed an idempotent ledger-posting API")
    assert len(p["extra"]["keyPoints"]) == 5


def test_deep_dive_without_a_resume_uses_a_generic_opening():
    p = deep_dive_problem(CandidateContext(), "experience_deep_dive_1")
    assert "proudest of" in p["statement"] and p["followUps"]


@pytest.mark.parametrize(
    "text, rank",
    [("O(n) time and O(n) space", 2), ("n log n because of the sort", 3), ("O(n^2)", 4), ("each op is O of one", 0), ("quadratic", 4), ("no idea", None)],
)
def test_complexity_rank(text, rank):
    assert complexity_rank(text) == rank


def test_meets_optimal():
    assert meets_optimal("O(n^2) time", "O(n)") is False
    assert meets_optimal("linear time", "O(n)") is True
    assert meets_optimal("hmm", "O(n)") is None


def test_tech_screen_opens_with_a_deep_dive():
    cfg = normalize_tech_config({"format": "tech_screen"})
    assert [s["type"] for s in cfg["sections"]] == ["intro", "experience_deep_dive", "tech_discussion", "candidate_questions", "close"]


def test_job_description_drives_topic_choice():
    by_id = {p["id"]: p for p in DISCUSSION_PROBLEMS}
    jd = "own services in production: on-call, incident response, tracing and alerting; tune slow queries and indexes"
    ranked = sorted(by_id, key=lambda pid: -relevance(by_id[pid], jd, jd))
    assert ranked[:2] == ["disc_debugging", "disc_databases"]
    assert relevance(by_id["disc_testing"], jd, jd) == 0
