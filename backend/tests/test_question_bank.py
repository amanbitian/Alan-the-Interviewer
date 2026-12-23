"""Recruiter question bank (improved mode): plan built from the configured
questions without an LLM call, and a verdict from the answer scores."""
from __future__ import annotations

import pytest

from buddy.services.buddy.brain import question_bank as qb
from buddy.services.buddy.brain.types.plan import is_valid_stage_id


def _mode(monkeypatch, mode):
    from buddy import config

    monkeypatch.setenv("BUDDY_FIDELITY_MODE", mode)
    config.get_properties.cache_clear()


@pytest.fixture
def improved(monkeypatch):
    _mode(monkeypatch, "improved")
    yield
    from buddy import config

    config.get_properties.cache_clear()


def test_bank_stage_ids_are_valid():
    assert is_valid_stage_id("bank0") and is_valid_stage_id("bank19")
    assert not is_valid_stage_id("bankX") and not is_valid_stage_id("bank")


def test_question_bank_cleans_and_dedupes(improved):
    cfg = {"question_bank": [{"id": "Q1", "question": "  How would  you test it? ", "competency": "Testing"},
                             "How would you test it?", "", 7, "Second question?"]}
    bank = qb.question_bank(cfg)
    assert [b["question"] for b in bank] == ["How would you test it?", "Second question?"]
    assert bank[0]["id"] == "Q1" and bank[1]["id"] == "Q05"


def test_question_bank_off_outside_improved(monkeypatch):
    _mode(monkeypatch, "production")
    assert qb.question_bank({"question_bank": ["A question?"]}) == []
    from buddy import config

    config.get_properties.cache_clear()


def test_build_bank_plan_shape(improved):
    bank = qb.question_bank({"question_bank": ["First case?", "Second case?"]})
    plan = qb.build_bank_plan(bank, domain="Applied data science", tools=["Python", "SQL"], first_name="Ana")
    ids = [s["stageId"] for s in plan["stages"]]
    assert ids == ["background_intro", "bank0", "bank1", "candidate_questions"]
    assert plan["stages"][1]["primaryQuestion"] == "First case?"
    assert qb.is_bank_plan(plan)
    assert plan["stages"][0]["primaryQuestion"].startswith("Hi Ana, thanks for joining.")


def test_bank_plan_passes_the_plan_schema(improved):
    from buddy.services.buddy.brain.m1_domain_normalizer import normalize_domain_plan
    from buddy.services.buddy.brain.plan_generator import _safe_parse_plan

    bank = qb.question_bank({"question_bank": ["First case?", "Second case?"]})
    raw = qb.build_bank_plan(bank, domain="Applied data science", tools=["Python"], first_name="Ana")
    plan = normalize_domain_plan(raw, {"candidateName": "Ana Rao", "domain": "Applied data science", "application": "Python"})
    ok, validated, issues = _safe_parse_plan(plan)
    assert ok, issues
    assert qb.is_bank_plan(validated)
    assert [s["stageId"] for s in validated["stages"]][1:3] == ["bank0", "bank1"]


def test_question_score_is_anchored_on_the_answer_to_the_question():
    plan = {"stages": [{"stageId": "background_intro"}, {"stageId": "bank0"}, {"stageId": "bank1"},
                       {"stageId": "bank2"}, {"stageId": "bank3"}]}
    per = qb.stage_scores(plan, [("background_intro", 5), ("bank0", 2), ("bank0", 5), ("bank1", None),
                                 ("bank2", 4), ("bank2", 1), ("bank3", 1, True), ("bank3", 5, True)])
    # a probe lifts by one at most; nothing scored -> None; a thin follow-up never lowers;
    # the same question asked again (after an off-target answer) can set the score
    assert [p["score"] for p in per] == [3.0, None, 4.0, 5.0]
    assert qb.question_score([None, (3, False)]) == 3.0


def test_bank_decision_threshold_and_unanswered():
    assert qb.bank_decision([{"score": 4.0}, {"score": 3.0}])["decision"] == "pass"
    d = qb.bank_decision([{"score": 4.0}, {"score": None}])
    assert d["decision"] == "fail" and d["score"] == 2.5 and "1 not reached" in d["reason"]
    assert qb.bank_decision([])["decision"] == "fail"
    near = qb.bank_decision([{"score": 4.0}, {"score": 3.0}, {"score": 4.0}, {"score": 3.0}, {"score": 3.0}, {"score": 4.0}])
    assert near["decision"] == "pass" and near["borderline"] and "a recruiter confirms" in near["reason"]
    clear = qb.bank_decision([{"score": 4.0}, {"score": 4.0}])
    assert clear["decision"] == "pass" and not clear["borderline"]


def test_bank_format_line():
    line = qb.bank_format_line(15, "Applied data science")
    assert "15 questions on applied data science" in line


# ── improved-mode optimisations for bank interviews ─────────────────────────


def test_ack_that_reads_the_answer_back_is_caught():
    from buddy.services.buddy.brain.conversation_guard import ack_parrots

    answer = "Bayes gives 0.02×0.90/(0.02×0.90+0.98×0.05)=0.018/0.067≈26.9%."
    assert ack_parrots("Right — Bayes gives 0.02×0.90/(0.02×0.90+0.98×0.05)=0.018/0.067≈26.9%.", answer)
    assert not ack_parrots("Got it — that's the base-rate effect.", answer)
    assert ack_parrots("Right — " + " ".join(["word"] * 20), "unrelated answer text here today")


def test_good_bank_answer_moves_on_and_weak_one_is_probed_on_method(improved):
    from buddy.services.buddy.brain.answer_assessment import assess

    good = {"relevance": "yes", "specificity": "concrete", "completeness": "complete", "evidence": "hypothetical",
            "intent": "answer", "contradiction": "none", "correctness": "sound", "verification": "no"}
    ev, _ = assess({"classification": "specific", "needsFollowup": True, "nextQuestionCategory": "yes"}, good,
                   domain=True, stage_id="bank3", question="What fraction of alerts is truly positive?")
    assert ev["answerScore"] == 4 and ev["needsFollowup"] is False and ev["classification"] == "specific"
    weak = {**good, "completeness": "partial", "specificity": "general"}
    ev, _ = assess({"classification": "insufficient", "needsFollowup": True, "nextQuestionCategory": "yes"}, weak,
                   domain=True, stage_id="bank3", question="Design a validation plan.")
    assert ev["answerScore"] == 3 and ev.get("followupFocus") not in ("evidence_hypothetical", "evidence_team")


def test_nothing_more_to_add_is_a_dont_know(improved):
    from buddy.services.buddy.brain.conversation_guard import is_dont_know

    assert is_dont_know("That's the approach I'd take; I don't have more detail to add on that one.")
    assert not is_dont_know("I don't have a specific number, but latency fell by roughly 30% after the cache change.")


def test_final_bank_score_weights_the_background_judge_and_is_not_rounded():
    from buddy.services.buddy.brain.answer_rescorer import combine, parse_parts as parse, rescore_score

    # 0.2 x live + 0.8 x background; a 4 live and a 3 background is 3.2, not 4
    assert combine(4, 3) == 3.2 and combine(3, 4) == 3.8 and combine(4, 4) == 4 and combine(2, 5) == 4.4
    assert combine(None, 3) == 3 and combine(3, None) == 3
    dims = parse('{"relevance":"yes","correctness":"sound","completeness":"partial","verification":"yes",'
                 '"specificity":"general"}')
    assert dims and rescore_score({**dims, "intent": "answer"}) == 4
    assert parse('{"relevance":"maybe"}') is None


def _checklist(*met, correctness="sound", verification="no", usable="yes"):
    import json

    return json.dumps({"needs": [f"need {i}" for i in range(1, len(met) + 1)],
                       "points": {str(i): m for i, m in enumerate(met, 1)},
                       "correctness": correctness, "verification": verification, "usable": usable})


def test_checklist_score_follows_the_rubric():
    from buddy.services.buddy.brain.answer_rescorer import checklist_score, parse_checklist

    def score(*met, live=None, **parts):
        return checklist_score(parse_checklist(_checklist(*met, **parts)), live)

    assert score("yes", "yes", "yes", "yes", verification="yes") == 5
    assert score("yes", "yes", "no", "no") == 3.25
    assert score("yes", "yes", "partly", "no", verification="yes") > score("yes", "yes", "partly", "no")
    assert score("partly", "no", "no", "no") == 2  # names a topic
    assert score("yes", "yes", "yes", "no", correctness="flawed", verification="yes") == 2  # a real error caps it
    assert score("yes", "yes", "yes", "yes", correctness="wrong") == 1
    assert score("no", "no", "no", "no", correctness="unclear", usable="no") == 1
    # What only the live conversation can tell.
    assert score("yes", "yes", "yes", "yes", live={"intent": "dont_know"}) == 1
    assert score("yes", "yes", "yes", "yes", live={"contradiction": "resume"}) == 2


def test_checklist_reply_must_be_complete():
    from buddy.services.buddy.brain.answer_rescorer import parse_checklist

    assert parse_checklist(_checklist("yes", "no", "partly", "no"))["checklist"][2] == {"need": "need 3", "met": "partly"}
    assert parse_checklist("no json") is None
    assert parse_checklist(_checklist("yes", "maybe", "no", "no")) is None
    assert parse_checklist(_checklist("yes", "no")) is None
    assert parse_checklist(_checklist("yes", "no", "no", "no", correctness="fine")) is None
    assert parse_checklist('{"needs":["a","b","c"],"points":{"1":"yes","2":"yes"},"correctness":"sound",'
                           '"verification":"no","usable":"yes"}') is None  # one need was never marked


def test_background_score_is_the_mean_and_survives_one_failed_grading():
    from types import SimpleNamespace as NS

    from buddy.services.buddy.brain import answer_rescorer as ar

    parts = ('{"relevance":"yes","correctness":"sound","completeness":"partial","verification":"no",'
             '"specificity":"general"}')
    replies = {ar.PARTS_SYSTEM: parts, ar.CHECKLIST_SYSTEM: _checklist("yes", "yes", "yes", "no", verification="yes")}

    class Brain:
        def call(self, args):
            reply = replies[args.system]
            if isinstance(reply, Exception):
                raise reply
            return NS(text=reply, latencyMs=1)

    def run():
        return ar.rescore(Brain(), question="How would you reconcile the counts?", answer="Match them by employee ID.")

    assert run()["score"] == 3.81 and len(run()["checklist"]) == 4  # (3 + 4.62) / 2
    replies[ar.PARTS_SYSTEM] = TimeoutError()
    assert run()["score"] == 4.62
    replies[ar.PARTS_SYSTEM], replies[ar.CHECKLIST_SYSTEM] = parts, "cut off"
    assert run()["score"] == 3 and run()["checklist"] is None
    replies[ar.PARTS_SYSTEM] = TimeoutError()
    assert run() is None  # the live score stands


def test_report_says_what_the_first_answer_left_out():
    from buddy.services.buddy.domain_scoring_pipeline import _missed

    checklist = [{"need": "Match by ID", "met": "yes"}, {"need": "Align the dates", "met": "partly"},
                 {"need": "Tie back to totals", "met": "no"}]
    probe = {"direct": False, "checklist": [{"need": "other", "met": "no"}]}
    assert _missed({"answers": [{"direct": True, "checklist": checklist}, probe]}) == [
        "Not covered in the first answer: Tie back to totals"]
    assert _missed({"answers": [probe]}) == [] and _missed({"answers": [{"direct": True, "checklist": None}]}) == []


def test_bank_answers_marks_reasks_and_probes(improved):
    from types import SimpleNamespace as NS

    from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline

    plan = {"stages": [{"stageId": "bank0", "primaryQuestion": "How would you reconcile HRIS and payroll counts?"}]}
    turns = [NS(id="t1", sequence_num=1, role="interviewer", content_text="How would you reconcile HRIS and payroll counts?",
                classification_payload=None),
             NS(id="t2", sequence_num=2, role="candidate", content_text="I'd match by employee ID and cutoff date.",
                classification_payload={"assessment": {"answerScore": 3}}),
             NS(id="t3", sequence_num=3, role="interviewer", content_text="Got it. What check would show it is right?",
                classification_payload=None),
             NS(id="t4", sequence_num=4, role="candidate", content_text="Tie the bridge items back to payroll totals.",
                classification_payload={"assessment": {"answerScore": 5}}),
             NS(id="t5", sequence_num=5, role="interviewer",
                content_text="Let me ask again: how would you reconcile HRIS and payroll counts?", classification_payload=None),
             NS(id="t6", sequence_num=6, role="candidate", content_text="Same as before.",
                classification_payload={"assessment": {"answerScore": 1, "dontKnow": True}})]
    evals = [NS(turn_id="t2", stage_id="bank0", branch_fired=None), NS(turn_id="t4", stage_id="bank0", branch_fired="dynamic"),
             NS(turn_id="t6", stage_id="bank0", branch_fired=None)]
    answers = DomainScoringPipeline()._bank_answers(plan, turns, evals)
    assert [a["direct"] for a in answers] == [True, False, True]
    assert [a["nonAnswer"] for a in answers] == [False, False, True]
    assert qb.stage_scores(plan, [(a["stageId"], a["score"], a["direct"]) for a in answers])[0]["score"] == 4.0


def test_case_followups_stay_on_the_case(improved):
    from buddy.services.buddy.brain.conversation_guard import followup_directive, stay_on_case

    assert stay_on_case("How did you check that SELECT DISTINCT fixed the grain issue in a real project?") == \
        "How would you check that SELECT DISTINCT fixed the grain issue?"
    assert stay_on_case("What specific steps did you take to assess power in your past work?") == \
        "What specific steps would you take to assess power?"
    assert stay_on_case("Can you share an example of a time you evaluated a vendor tradeoff?") == ""
    assert stay_on_case("What would break if the clocks drift by 50 ms?") == "What would break if the clocks drift by 50 ms?"
    assert "Never ask about their past work" in followup_directive("hint", "correctness", "bank4")
    assert "own past work" in followup_directive("hint", "correctness", "practical_workflow")


def test_deep_dive_role_is_spoken_naturally(improved):
    from buddy.tech.profile import _spoken_role

    assert _spoken_role("Staff Software Engineer", "Fictional Current Employer") == "you're a Staff Software Engineer"
    assert _spoken_role("Backend developer owning endpoints", "Acme") == "you're a backend developer owning endpoints at Acme"
    assert _spoken_role("ML Engineer", "Confidential") == "you're an ML Engineer"
    assert _spoken_role("Engineer", "", current=False) == "you were an engineer"


def test_role_question_answer_reads_prose_not_the_header(improved):
    from buddy.services.buddy.brain.conversation_guard import answer_from_role_info

    jd = ("Data Analyst | Acme (fictional) | Mid\n\nABOUT THE TEAM\nThe finance analytics team owns revenue reporting. "
          "It works with sales and billing.\n\nRESPONSIBILITIES\nBuild and reconcile weekly revenue reports.")
    reply = answer_from_role_info("What does the team do?", [], jd)
    assert reply == "Here's what the role description says: The finance analytics team owns revenue reporting. It works with sales and billing."
    assert "Build and reconcile" in answer_from_role_info("What would I work on day to day?", [], jd)


def test_technical_discussion_takes_a_question_bank(improved):
    from buddy.db import init_db
    from buddy.tech.plan import build_deterministic_plan
    from buddy.tech.resolver import normalize_tech_config

    init_db()
    cfg = normalize_tech_config({"format": "coding", "target_level": "L5", "languages": ["python"], "sections": [
        {"type": "tech_discussion", "minutes": 10,
         "questions": [{"id": "Q1", "question": "How would you bound retries?", "competency": "Retries"},
                       "What breaks first at ten times the load?", ""]}]})
    plan, _ = build_deterministic_plan(config=cfg, candidate_name="Arjun", candidate_summary="", session_id="s", user_id=None)
    bank = [s for s in plan["sections"] if s.get("bankQuestion")]
    assert [s["inlineProblem"]["statement"] for s in bank] == ["How would you bound retries?",
                                                               "What breaks first at ten times the load?"]
    assert bank[0]["problemIntro"].startswith("Let's go through some practical questions.")
    assert "2 practical questions" in plan["opening"]


def test_auto_bank_keeps_only_usable_questions():
    raw = {"questions": [
        {"competency": "Retention", "question": "Churn rose 3 points after a price change. How would you tell price effects from seasonality?"},
        {"competency": "Trivia", "question": "Which function in pandas would you use to merge two tables?"},
        {"competency": "Two asks", "question": "What would you check first? And who would you tell about it?"},
        {"competency": "Short", "question": "Why?"}]}
    assert [q["competency"] for q in qb.clean_auto_bank(raw)] == ["Retention"]


def test_auto_bank_is_cached_per_job(improved, monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    from buddy.services.buddy.brain import plan_cache
    from buddy.services.buddy.brain.plan_generator import PlanGenerator

    monkeypatch.setenv("BUDDY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(plan_cache, "enabled", lambda: True)
    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["test-model"])
    calls = []

    class Brain:
        def call(self, args):
            calls.append(args)
            qs = [{"competency": f"Skill {i}", "question": f"A metric moved {i} points overnight. How would you find out why it moved?"}
                  for i in range(6)]
            return NS(text=__import__("json").dumps({"questions": qs}), latencyMs=1)

    gen = PlanGenerator(brain=Brain(), prompt_store=NS())
    cfg = {"question_bank": "auto", "question_bank_count": 6}
    a = gen._auto_question_bank({"jobDescription": "Data analyst for retention.", "claims": {"x": 1}}, {"domain": "Analytics"}, cfg, "s1")
    b = gen._auto_question_bank({"jobDescription": "Data analyst for retention.", "claims": {"y": 2}}, {"domain": "Analytics"}, cfg, "s2")
    assert len(a) == 6 and a == b and len(calls) == 1  # a second candidate for the same job reuses the bank


def test_questions_dropped_for_time_do_not_count_as_failures(improved):
    from buddy.services.buddy.brain.interview_time import apply_time_budget

    bank = [{"id": f"Q{i}", "question": f"Case {i}?", "competency": f"c{i}"} for i in range(12)]
    plan = apply_time_budget(qb.build_bank_plan(bank, domain="x", tools=[], first_name="A"), 15)
    dropped = qb.dropped_stages(plan, None)
    assert len(dropped) == 5
    answered = [(f"bank{i}", 4.5) for i in range(12) if f"bank{i}" not in dropped]
    d = qb.bank_decision(qb.stage_scores(plan, answered), dropped)
    assert d["decision"] == "pass" and d["score"] == 4.5 and "5 left out" in d["reason"] and not d["borderline"]
    # leaving early still counts: the three required questions not reached score 1
    d = qb.bank_decision(qb.stage_scores(plan, answered[:4]), dropped)
    assert d["decision"] == "fail" and "3 not reached" in d["reason"]


def test_dropped_stages_reads_the_reason():
    log = [{"phase": "stage_skipped", "stageId": "bank3", "reason": "interviewLengthUsed"},
           {"phase": "stage_skipped", "stageId": "bank4", "reason": "shortenedAfterNonAnswers"},
           {"phase": "stage_skipped", "stageId": "closing", "reason": "turnBudget"},
           {"phase": "stage_skipped", "stageId": "bank5", "reason": "alreadyAsked"}]
    plan = {"interviewTuning": {"optionalForTime": ["bank4", "bank6"]}}
    assert qb.dropped_stages(plan, log) == {"bank3", "bank5", "bank6"}
    assert qb.dropped_stages({}, None) == set()


def test_a_pass_on_few_answers_goes_to_a_recruiter():
    stages = [{"stageId": f"bank{i}", "score": 4.5 if i < 2 else None} for i in range(6)]
    d = qb.bank_decision(stages, {f"bank{i}" for i in range(2, 6)})
    assert d["decision"] == "pass" and d["borderline"] and "fewer than half" in d["reason"]
    none = [{"stageId": "bank0", "score": None}]
    assert qb.bank_decision(none, {"bank0"})["decision"] == "fail"
