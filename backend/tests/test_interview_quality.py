"""Question-and-answer behaviour added in improved fidelity mode.

Unit tests for `conversation_guard` (pure functions), plus one end-to-end
domain interview run through the real API and BrainOrchestrator with a fake
model. The fake evaluator returns scripted judgements; everything that decides
what Buddy says next is the real code:

* the opening tells the candidate what the interview covers;
* a recycled answer is named once and the question re-asked, then the
  interview moves on, and no acknowledgement is spoken after it;
* a follow-up already asked this session is not asked again;
* a follow-up written in the third person reaches the candidate in the second;
* the candidate's questions come last, are answered honestly, and only the
  sign-off follows them.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from buddy.services.buddy.brain import conversation_guard as g
from buddy.services.buddy.brain.brain_orchestrator import _move_candidate_questions_last
from buddy.services.buddy.brain.domain_ack_planner import plan_domain_ack

BACKEND = Path(__file__).resolve().parents[1]


def _mode(monkeypatch, mode):
    from buddy import config

    monkeypatch.setenv("BUDDY_FIDELITY_MODE", mode)
    config.get_properties.cache_clear()


# ── conversation_guard ───────────────────────────────────────────────────────


def test_third_person_wording_becomes_second_person():
    text, fixes = g.clean_spoken_line(
        "That helps. How does the candidate use scikit-learn's cross-validation for time-aware splits?"
    )
    assert text == "That helps. How do you use scikit-learn's cross-validation for time-aware splits?"
    assert fixes == ["third_person"]
    assert g.clean_spoken_line("What does the candidate's team own?")[0] == "What does your team own?"
    assert g.clean_spoken_line("The candidate mentioned Kafka. Why?")[0] == "You mentioned Kafka. Why?"


def test_instruction_to_the_interviewer_becomes_a_question():
    assert g.clean_spoken_line("Ask the candidate which Superset feature builds the chart.")[0] == (
        "Which Superset feature builds the chart?"
    )
    assert g.clean_spoken_line("Ask the candidate to describe the rollback.")[0] == "Could you describe the rollback?"


def test_placeholder_employer_prefix_is_dropped():
    text, fixes = g.clean_spoken_line("In your role at Fictional Cedar Analytics, what did you own?")
    assert text == "In your role at Cedar Analytics, what did you own?" and fixes == ["placeholder_prefix"]


def test_plan_internals_make_the_line_unusable():
    assert g.clean_spoken_line("Probe the targetClaim for practical_workflow.") == ("", ["internal_text"])
    assert g.clean_spoken_line('{"question": "x"}') == ("", ["internal_text"])


def test_accusatory_words_are_softened_not_the_question_thrown_away():
    from buddy.services.buddy.brain.tone_gate import apply_tone_gate

    q = "In SQL, what is one objective check you perform to prove that a report output is correct?"
    plan, findings = g.lint_plan_questions({"stages": [{"stageId": "verifying_correctness", "primaryQuestion": q}]})
    softened = plan["stages"][0]["primaryQuestion"]
    assert softened == "In SQL, what is one objective check you perform to show that a report output is correct?"
    assert apply_tone_gate(softened)["question"] == softened  # survives the tone filter intact
    assert g.clean_spoken_line("Did you really own that?")[0] == "Did you own that?"


def test_recall_questions_are_anchored_to_own_work():
    assert g.anchor_to_own_work("What specific SQL window function would you use for a rolling calculation?") == (
        "From your own work: what specific SQL window function did you use for a rolling calculation?"
    )
    assert g.anchor_to_own_work("Can you name a specific pandas function you use for data cleaning?") == (
        "From your own work, tell me about a specific pandas function you use for data cleaning."
    )
    keep = "In your fill-rate dashboard project, which specific Power BI feature did you rely on, and why?"
    assert g.anchor_to_own_work(keep) == keep
    assert g.anchor_to_own_work("How did you validate the classifier?") == "How did you validate the classifier?"


def test_short_general_plans_are_topped_up_to_four_topics():
    from buddy.services.buddy.brain.plan_generator import _ensure_min_general_stages

    plan = {"stages": [
        {"stageId": "opening", "stageType": "openingClosing"},
        {"stageId": "employment0", "stageType": "substantive", "branches": {}},
        {"stageId": "jobSpecificFit", "stageType": "substantive", "branches": {}},
        {"stageId": "candidateAddendum", "stageType": "substantive"},
        {"stageId": "closing", "stageType": "openingClosing"},
    ]}
    out = _ensure_min_general_stages(plan, "s")
    assert [s["stageId"] for s in out["stages"]] == [
        "opening", "employment0", "jobSpecificFit", "projectFocus", "roleCredibility", "candidateAddendum", "closing",
    ]
    assert out["stages"][3]["branches"] == {"ifTooGeneric": "Could you give one specific example of a decision you made in it?"}
    full = {"stages": [{"stageId": f"employment{i}", "stageType": "substantive"} for i in range(4)]}
    assert _ensure_min_general_stages(full, "s") is full


def test_vocabulary_hint_keeps_tool_names_only(monkeypatch):
    from buddy.services.buddy.speech_vocabulary import extract_terms

    plan = {
        "role": "Product Manager",
        "sessionMeta": {"applications": ["SQL", "Power BI"]},
        "stages": [
            {"stageId": "jobSpecificFit", "stageLabel": "Job Fit - Seller Activation",
             "primaryQuestion": "At Fictional Orbit Market you raised Seller Activation; how did DAX help?",
             "evidenceObjective": "How seller activation was measured and what fit the job",
             "primaryQuestionGeneric": "How did ${actualTool} help?", "depthTier": "handsOn"},
        ],
        "technical": {"languages": ["python", "javascript"]},
    }
    _mode(monkeypatch, "improved")
    terms = extract_terms(plan)
    assert terms[:2] == ["SQL", "Power BI"] and "DAX" in terms
    assert {"Python", "JavaScript"} <= set(terms)
    assert not {"Fictional", "actualTool", "handsOn", "Seller", "Activation", "Fit"} & set(terms)
    assert "Orbit" in terms  # a name the plan never writes in lower case stays
    _mode(monkeypatch, "production")


def test_answers_that_miss_the_question_are_re_asked_once():
    from buddy.services.buddy.brain.conversation_guard import off_target_reask

    assert off_target_reask("no", "specific", already_reasked=False)
    assert off_target_reask("no", "specific", already_reasked=True)  # a wrong-question answer is never "good"
    assert off_target_reask("no", "insufficient", already_reasked=False)
    assert off_target_reask("partly", "scopeMismatch", already_reasked=False)
    assert not off_target_reask("partly", "insufficient", already_reasked=True)  # once per stage
    assert not off_target_reask("partly", "specific", already_reasked=False)
    assert not off_target_reask("yes", "tooGeneric", already_reasked=False)
    assert not off_target_reask(None, "insufficient", already_reasked=False)  # older prompt versions


def test_answer_parts_decide_the_label_and_the_follow_up():
    from buddy.services.buddy.brain.answer_assessment import assess, established_by, parse_dims

    dims = parse_dims({"relevance": "yes", "specificity": "Concrete", "completeness": "complete", "evidence": "own",
                       "intent": "answer", "contradiction": "none", "junk": "x"})
    assert dims == {"relevance": "yes", "specificity": "concrete", "completeness": "complete", "evidence": "own_work",
                    "intent": "answer", "contradiction": "none"}
    base = {"nextQuestionCategory": "yes", "classification": "tooGeneric", "needsFollowup": True,
            "followupHint": "Ask for detail."}
    # A complete, concrete, first-hand answer the model under-labelled is upgraded.
    ev, notes = assess(base, dims, domain=False, stage_id="employment0", depth_remaining=1)
    assert ev["classification"] == "specific" and ev["needsFollowup"] is False and notes
    # "Specific" with no first-hand work is not accepted, and the follow-up asks for it.
    hypo = {**dims, "evidence": "hypothetical"}
    ev, _ = assess({**base, "classification": "insufficient"} | {"classification": "specific"}, hypo, domain=True,
                   stage_id="app_capabilities", depth_remaining=1, question="Which feature did you rely on?")
    assert ev["classification"] == "insufficient" and ev["followupFocus"] == "evidence_hypothetical"
    # ...but a hypothetical answer to a "how would you" question is an answer.
    ev, _ = assess({**base, "classification": "specific"}, hypo, domain=True, stage_id="final_approach",
                   depth_remaining=1, question="How would you get productive in a new tool?")
    assert ev["classification"] == "specific"
    # Team-only evidence on an ownership stage becomes ownershipUnclear (general track).
    ev, _ = assess({**base, "classification": "specific"}, {**dims, "evidence": "team"}, domain=False,
                   stage_id="projectFocus", depth_remaining=1)
    assert ev["classification"] == "ownershipUnclear" and ev["followupFocus"] == "evidence_team"
    # A contradiction is flagged, and on the general track labelled inconsistent.
    ev, _ = assess({**base, "classification": "specific"}, {**dims, "contradiction": "resume"}, domain=False,
                   stage_id="employment0", depth_remaining=1)
    assert ev["classification"] == "inconsistent" and ev["contradiction"] == "resume"
    # The ledger: own work was shown earlier in the stage, so it is not asked for again.
    ev, notes = assess({**base, "classification": "ownershipUnclear"}, {**dims, "evidence": "team"}, domain=False,
                       stage_id="projectFocus", depth_remaining=1, established={"evidence_team", "evidence_hypothetical"})
    assert ev["needsFollowup"] is False and any("already established" in n for n in notes)
    assert established_by(dims) == {"specificity", "evidence_team", "evidence_hypothetical", "completeness", "relevance"}
    # Meta turns and old prompts without dims are untouched.
    meta = {**base, "nextQuestionCategory": "no"}
    assert assess(meta, dims, domain=False, stage_id="employment0")[0] is meta
    assert assess(base, None, domain=False, stage_id="employment0")[0] is base


def test_wrong_answers_are_not_good_however_specific_and_scores_follow_the_rubric():
    from buddy.services.buddy.brain.answer_assessment import answer_score, assess, parse_dims

    full = {"relevance": "yes", "specificity": "concrete", "completeness": "complete", "evidence": "own_work",
            "intent": "answer", "contradiction": "none", "correctness": "sound", "verification": "yes"}
    assert parse_dims({**full, "correctness": "Incorrect"})["correctness"] == "wrong"
    # The rubric anchors, from the parts alone.
    assert answer_score(full) == 5
    assert answer_score({**full, "verification": "no"}) == 4
    assert answer_score({**full, "completeness": "partial"}) == 3
    assert answer_score({**full, "correctness": "flawed"}) == 2
    assert answer_score({**full, "correctness": "wrong"}) == 1
    assert answer_score({**full, "relevance": "no"}) == 1
    assert answer_score({**full, "intent": "dont_know"}) == 1
    assert answer_score({**full, "intent": "meta"}) is None
    assert answer_score({**full, "specificity": "general"}) == 3
    # A concrete, first-hand but wrong answer is not accepted as good...
    base = {"nextQuestionCategory": "yes", "classification": "specific", "needsFollowup": False, "followupHint": None}
    ev, notes = assess(base, {**full, "correctness": "wrong"}, domain=True, stage_id="app_capabilities", depth_remaining=1)
    assert ev["classification"] == "insufficient" and ev["needsFollowup"] is True and ev["answerScore"] == 1
    assert ev["followupFocus"] == "correctness" and "check" in ev["followupHint"]
    ev, _ = assess(base, {**full, "correctness": "flawed"}, domain=False, stage_id="employment0", depth_remaining=1)
    assert ev["classification"] == "knowledgeThin" and ev["answerScore"] == 2
    # ...and a weak label is never upgraded when the method is wrong.
    ev, _ = assess({**base, "classification": "tooGeneric"}, {**full, "correctness": "flawed"}, domain=False,
                   stage_id="employment0", depth_remaining=1)
    assert ev["classification"] == "tooGeneric"
    ev, _ = assess({**base, "classification": "tooGeneric"}, full, domain=False, stage_id="employment0", depth_remaining=1)
    assert ev["classification"] == "specific" and ev["answerScore"] == 5


def test_plans_cover_every_required_competency():
    from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS
    from buddy.services.buddy.brain.plan_coverage import DOMAIN_REQUIRED, enforce_coverage

    # Domain: a plan missing must-cover stages gets stock questions, in script order.
    stages = [{"stageId": s, "primaryQuestion": f"Question about {s}?", "minimumSufficientEvidence": "x"}
              for s in DOMAIN_STAGE_IDS if s not in ("verifying_correctness", "input_output")]
    plan, report = enforce_coverage({"stages": stages, "sessionMeta": {"applications": ["SQL", "Power BI"]}}, domain=True)
    ids = [s["stageId"] for s in plan["stages"]]
    assert {"verifying_correctness", "input_output"} <= set(ids) and report["missing"] == []
    assert ids.index("input_output") < ids.index("verifying_correctness")
    assert set(DOMAIN_REQUIRED) <= set(ids)
    # General: an uncovered high-importance claim gets its own stage; a repeated question is dropped.
    general = {"stages": [
        {"stageId": "opening", "stageType": "openingClosing", "primaryQuestion": "Which city are you in?"},
        {"stageId": "employment1", "stageType": "substantive", "primaryQuestion": "At Beta, what did you own?",
         "targetClaim": "Beta - Analyst", "minimumSufficientEvidence": "y", "branches": []},
        {"stageId": "projectFocus", "stageType": "substantive", "primaryQuestion": "At Beta, what did you own?",
         "targetClaim": "Beta", "branches": []},
        {"stageId": "closing", "stageType": "openingClosing", "primaryQuestion": None},
    ]}
    claims = {"employment": [{"company": "Fictional Acme", "title": "PM", "importance": "high",
                              "description": "Raised activation from 34% to 40%. Other things."},
                             {"company": "Beta", "importance": "high", "description": "Built reports."}]}
    plan, report = enforce_coverage(general, domain=False, claims=claims)
    ids = [s["stageId"] for s in plan["stages"]]
    assert "employment0" in ids and ids.index("employment0") < ids.index("closing")
    added = next(s for s in plan["stages"] if s["stageId"] == "employment0")
    assert "Acme" in added["primaryQuestion"] and "Fictional" not in added["primaryQuestion"]
    assert "projectFocus" not in ids and report["dropped"]


def test_numbered_tool_markers_are_never_spoken(monkeypatch):
    from buddy.services.buddy.brain import compact_domain_plan as cdp
    from buddy.services.buddy.brain.conversation_guard import clean_spoken_line
    from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS

    monkeypatch.setattr(cdp, "_improved", lambda: True)
    value = {s: {"q": f"How did you handle {s.replace('_', ' ')} in your work?", "e": "names one artifact"}
             for s in DOMAIN_STAGE_IDS}
    for s in cdp.DOMAIN_HANDS_ON_STAGE_IDS:
        value[s]["tool"] = 1
    value["app_capabilities"]["q"] = "Which capability of [TOOL 1] did you rely on, and why?"
    value["feature_to_task"]["q"] = "Which capability of [TOOL 2] would you use for that task?"
    value["learning_new_apps"]["q"] = "How did you get productive in [TOOL 0]?"
    plan = cdp.expand_domain_questions(value, ["Python", "pandas", "scikit-learn"], "Sam")
    spoken = {s["stageId"]: s["primaryQuestion"] for s in plan["stages"]}
    assert "pandas" in spoken["app_capabilities"] and "[TOOL" not in spoken["app_capabilities"]
    assert "scikit-learn" in spoken["feature_to_task"]
    assert "Python" in spoken["learning_new_apps"]
    assert not any("[TOOL" in q for q in spoken.values())
    assert clean_spoken_line("Which feature of [TOOL 3] did you use?")[0] == ""  # last line of defence


def test_follow_ups_ask_one_thing_of_the_right_type():
    from buddy.services.buddy.brain.conversation_guard import followup_directive, one_ask, question_issues

    assert one_ask("What was the baseline refund rate before the guardrail, and how did you track it?") == \
        "What was the baseline refund rate before the guardrail?"
    assert one_ask("Which part did you decide?") == "Which part did you decide?"
    assert one_ask("What changed? Why?") == "What changed?"
    assert "ownership question" in followup_directive("Ask what they did.", "evidence_team", "projectFocus")
    assert "verification question" in followup_directive(None, None, "verifying_correctness")
    assert "trade-off question" in followup_directive(None, None, "feature_to_task")
    assert "not a quiz" in followup_directive(None, "specificity")
    assert "hypothetical" in question_issues("Imagine the fill rate drops. What would you check first?")
    assert "placeholder" in question_issues("Which capability of [TOOL 0] did you use?")


def test_plan_cache_keys_on_every_input_and_round_trips(monkeypatch, tmp_path):
    monkeypatch.setenv("BUDDY_DATA_DIR", str(tmp_path))
    _mode(monkeypatch, "improved")
    from buddy.services.buddy.brain import plan_cache

    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["amd_dual_gpu", [("9070xt", "Qwen3-8B")]])
    inputs = {"claims": {"employment": [{"company": "Acme"}]}, "jobDescription": "Analyst", "challengeConfig": {"d": 1}}
    prompts = {"m1_plan": "prompt text"}
    key = plan_cache.cache_key(inputs, prompts)
    assert key and key == plan_cache.cache_key(dict(inputs), dict(prompts))  # deterministic
    assert key != plan_cache.cache_key({**inputs, "jobDescription": "Other"}, prompts)  # job changed
    assert key != plan_cache.cache_key(inputs, {"m1_plan": "edited prompt"})  # prompt edited
    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["amd_dual_gpu", [("9070xt", "Gemma")]])
    assert key != plan_cache.cache_key(inputs, prompts)  # different model loaded
    monkeypatch.setattr(plan_cache, "model_identity", lambda: None)
    assert plan_cache.cache_key(inputs, prompts) is None  # unknown model: no caching
    assert plan_cache.get(key) is None
    plan_cache.put(key, {"plan": {"stages": [1]}, "inputTokens": 5})
    assert plan_cache.get(key)["plan"] == {"stages": [1]}
    _mode(monkeypatch, "production")
    assert not plan_cache.enabled()


def test_local_calls_are_repeatable_in_improved_mode(monkeypatch):
    from buddy.config import LlmConfig

    monkeypatch.delenv("BUDDY_LLM_REPEATABLE", raising=False)
    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "improved")
    assert LlmConfig().repeatable and LlmConfig().seed == 42
    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "production")
    assert not LlmConfig().repeatable
    monkeypatch.setenv("BUDDY_LLM_REPEATABLE", "true")
    assert LlmConfig().repeatable


def test_ordinary_questions_are_left_alone():
    q = "Walk me through how you'd build a binary risk classifier in Python, from raw data to a trained model."
    assert g.clean_spoken_line(q) == (q, [])


def test_repeated_answer_is_found_but_a_new_one_is_not():
    a = (
        "I sort on prediction timestamp. I fit transforms only on training folds, keep a later month untouched, "
        "and use features available at prediction time."
    )
    longer = a + " On the holdout I compare precision at fixed recall."
    other = "I use pandas for time-aware feature joins and a ColumnTransformer inside a Pipeline for fitting."
    assert g.find_repeated_answer(longer, [other, a]) == a
    assert g.find_repeated_answer(other, [a]) is None
    # Short answers are never "repeats": "No questions, thanks." twice is normal.
    assert g.find_repeated_answer("No more questions, thanks.", ["No more questions, thanks."]) is None


def test_new_answer_reusing_one_short_earlier_sentence_is_not_a_repeat(monkeypatch):
    _mode(monkeypatch, "improved")
    earlier = "I'd verify the assumptions against a small independently checked case before using it."
    new = ("I'd identify the critical path, customer commitments and risks, then sequence the work so the riskiest "
           "dependency is tested first. I'd verify the assumptions against a small independently checked case before using it.")
    assert g.find_repeated_answer(new, [earlier]) is None
    assert g.find_repeated_answer(earlier + " That is all.", [new]) == new


def test_similar_questions_ignore_the_acknowledgement_in_front():
    asked = ["Can you name a specific pandas function you use for data cleaning?"]
    assert g.count_similar_questions("That helps. Can you name a specific pandas function you use for data cleaning?", asked) == 1
    assert g.count_similar_questions("How did you validate the delayed-label classifier?", asked) == 0


def test_duration_question_is_redundant_only_when_it_asks_nothing_else():
    said = ["I am a data scientist with 5 years of experience."]
    assert g.duration_already_given("How long have you been using Python for modeling work?", said)
    assert not g.duration_already_given(
        "How long did you use Python, and what specific tasks did you perform with it?", said
    )
    assert not g.duration_already_given("How long have you been using Python?", ["I like Python."])


def test_acknowledgements_are_kept_only_after_a_good_answer():
    assert g.keep_acknowledgement("Got it — SQL Lab first.", "specific")
    assert not g.keep_acknowledgement("That helps.", "insufficient")
    assert not g.keep_acknowledgement("Right — the pipeline.", "tooGeneric")
    assert not g.keep_acknowledgement("Got it.", "specific", repeated=True)
    assert g.is_canned_ack("That helps.") and not g.is_canned_ack("Got it — SQL Lab first.")


def test_format_line_goes_between_greeting_and_first_question():
    out = g.with_interview_format(
        "Hey Priya — thanks for joining today. To start, could you walk me through your background?",
        g.interview_format_line("domain", "PostgreSQL, Apache Kafka", "Backend data platforms"),
    )
    assert out.startswith("Hey Priya — thanks for joining today. Here's how this will go:")
    assert "PostgreSQL and Apache Kafka" in out
    assert out.endswith("To start, could you walk me through your background?")
    # Idempotent: never added twice.
    assert g.with_interview_format(out, g.interview_format_line("domain", "PostgreSQL, Apache Kafka", "Backend data platforms")) == out


def test_candidate_question_detection():
    assert g.asks_a_question("What does the team work on?")
    assert g.asks_a_question("how soon would I hear back")
    assert not g.asks_a_question("No more questions, thanks.")
    assert not g.asks_a_question("I think that covers my experience well.")


def test_plan_check_repairs_questions_and_flags_quiz_and_two_part_questions():
    plan = {
        "stages": [
            {"stageId": "app_capabilities", "primaryQuestion": "How does the candidate use pandas at Fictional Cedar?",
             "primaryQuestionGeneric": "How do you use ${actualTool}?",
             "branches": {"ifInsufficient": {"question": "Can you name a specific pandas function?",
                                             "branches": {"ifEvasive": "How long did you use it, and what did you build?"}}}},
            {"stageId": "employment0", "primaryQuestion": "What did you own?",
             "branches": [{"key": "ifTooGeneric", "question": "Ask the candidate to describe one release."}]},
        ]
    }
    out, findings = g.lint_plan_questions(plan)
    s0, s1 = out["stages"]
    assert s0["primaryQuestion"] == "How do you use pandas at Cedar?"
    assert s0["primaryQuestionGeneric"] == "How do you use ${actualTool}?"  # placeholder left alone
    assert s1["branches"][0]["question"] == "Could you describe one release?"
    # The quiz question is rewritten to ask about their own work.
    assert out["stages"][0]["branches"]["ifInsufficient"]["question"] == (
        "From your own work, tell me about a specific pandas function."
    )
    assert any(f["where"] == "app_capabilities.ifInsufficient" and "anchored_to_own_work" in f["fixes"] for f in findings)
    issues = {f["where"]: f["issues"] for f in findings if f["issues"]}
    assert issues["app_capabilities.ifInsufficient.ifEvasive"] == ["two_asks"]


def test_compact_planner_version_matches_the_domain_prompt_file():
    """The fast compact domain planner only runs when the seeded m1_domain row
    has this exact version, so bumping one without the other silently moves
    every domain plan to the slow full prompt."""
    from buddy.services.buddy.brain.compact_domain_plan import STAGE_GOALS, STOCK_COMPACT_PLAN_VERSION

    text = (BACKEND / "prompts" / "defaults" / "m1_domain.md").read_text(encoding="utf-8")
    version = next(line.split(":", 1)[1].strip() for line in text.splitlines() if line.startswith("version:"))
    assert version == STOCK_COMPACT_PLAN_VERSION
    # Goals are copied into questions by the model: no third-person wording.
    assert not any("the candidate" in goal for goal in STAGE_GOALS.values())


def test_browser_recognition_follows_local_whisper(monkeypatch):
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    stt = SpeechToTextService()
    monkeypatch.setattr(SpeechToTextService, "is_enabled", lambda self: True)
    monkeypatch.delenv("BUDDY_BROWSER_SPEECH_RECOGNITION", raising=False)
    assert stt.browser_recognition_allowed() is False
    stt._load_error = "model missing"
    assert stt.browser_recognition_allowed() is True  # no local transcript: keep the browser's
    monkeypatch.setenv("BUDDY_BROWSER_SPEECH_RECOGNITION", "off")
    assert stt.browser_recognition_allowed() is False
    monkeypatch.setattr(SpeechToTextService, "is_enabled", lambda self: False)
    monkeypatch.setenv("BUDDY_BROWSER_SPEECH_RECOGNITION", "auto")
    assert stt.browser_recognition_allowed() is True


def test_dont_know_and_help_requests():
    assert g.is_dont_know("I'm not sure, I would have to check.")
    assert g.is_dont_know("Honestly I haven't done that myself.")
    assert not g.is_dont_know("I don't know the exact number, but we went from 800 to 480 milliseconds at p99 after "
                               "moving the settlement batch off the request path and adding a cache in front.")
    assert g.asks_for_help("Sorry, can you repeat that?")
    assert g.asks_for_help("Give me a second.")
    assert not g.asks_for_help("We used the standard tools that the company had, nothing special.")


def test_location_mention():
    assert g.mentions_location("I'm based in Bengaluru.")
    assert g.mentions_location("Pune.")
    assert not g.mentions_location("I am a product manager with 7 years of experience at Orbit Market.")


def test_candidate_questions_are_answered_only_from_role_info():
    faq = ["Q: What does the team work on? A: The team owns payments reliability."]
    assert g.answer_from_role_info("So what does the team work on day to day?", faq, None) == (
        "The team owns payments reliability."
    )
    jd = "Product Manager, Seller Activation. Define onboarding strategy and prioritize the roadmap. Other text."
    reply = g.answer_from_role_info("What does the team work on?", [], jd)
    assert reply == ("Here's what the role description says: Product Manager, Seller Activation. "
                     "Define onboarding strategy and prioritize the roadmap.")
    assert g.answer_from_role_info("How soon will I hear back?", faq, jd) is None
    assert g.candidate_question_reply(None, first=True) == g.CANDIDATE_QUESTION_REPLY
    assert "pass that one on" in g.candidate_question_reply(None, first=False)


def test_vague_only_concerns_cap_at_uncertain_and_proceed_needs_evidence(monkeypatch):
    _mode(monkeypatch, "improved")
    from buddy.services.buddy.brain.scoring.m5_tiered_rules import aggregate

    depth = {"employment0": 4, "projectFocus": 2}

    def verdict(claims):
        r = aggregate({"facts": {"claimAssessments": claims}, "depthByStage": depth})
        return r["verdict"], r["rule"]

    vague = [{"stageId": s, "status": "CONCERNING", "fraudPattern": "NO_KNOWLEDGE"} for s in depth]
    assert verdict(vague) == ("UNCERTAIN", "HL1V")
    wrong = [{"stageId": "employment0", "status": "CONCERNING", "fraudPattern": "WRONG_CLAIM"},
             {"stageId": "projectFocus", "status": "CONCERNING", "fraudPattern": "NO_KNOWLEDGE"}]
    # Claim checking and integrity are separate: contradicted claims alone go to a recruiter...
    assert verdict(wrong) == ("UNCERTAIN", "HL1C")
    # ...impersonation is an integrity signal and still means fraud review...
    impersonation = [{**wrong[0], "fraudPattern": "IMPERSONATION"}, wrong[1]]
    assert verdict(impersonation) == ("FAKE", "HL1")
    # ...and the old rule is one setting away.
    monkeypatch.setenv("BUDDY_FRAUD_NEEDS_INTEGRITY_SIGNAL", "false")
    assert verdict(wrong) == ("FAKE", "HL1")
    monkeypatch.delenv("BUDDY_FRAUD_NEEDS_INTEGRITY_SIGNAL")
    thin = [{"stageId": s, "status": "PARTIALLY_SUPPORTED"} for s in depth]
    assert verdict(thin) == ("UNCERTAIN", "EV1")
    good = [{"stageId": "employment0", "status": "SUPPORTED"}, {"stageId": "projectFocus", "status": "PARTIALLY_SUPPORTED"}]
    assert verdict(good) == ("REAL", None)
    # A supported answer on the job-fit stage is still positive evidence.
    fit = [{"stageId": "employment0", "status": "PARTIALLY_SUPPORTED"}, {"stageId": "jobSpecificFit", "status": "SUPPORTED"}]
    assert verdict(fit) == ("REAL", None)
    _mode(monkeypatch, "production")
    assert verdict(vague)[0] == "FAKE"  # ported behaviour unchanged


def test_unstated_city_is_missing_data_when_device_agrees(monkeypatch):
    from buddy.services.buddy.brain.scoring.location_v2 import classify_location_v2

    base = {"profileCountry": "IN", "candidateSaidCountry": "BLANK"}
    _mode(monkeypatch, "improved")
    assert classify_location_v2({**base, "deviceCountry": "IN", "browserTimezone": "Asia/Kolkata"})["problem"] is None
    assert classify_location_v2({**base, "deviceCountry": "US", "browserTimezone": "America/New_York"})["problem"] == "PROBLEM_2"
    _mode(monkeypatch, "production")
    assert classify_location_v2({**base, "deviceCountry": "IN", "browserTimezone": "Asia/Kolkata"})["problem"] == "PROBLEM_2"


def test_experience_bar_follows_the_job_description(monkeypatch):
    from buddy.services.buddy.brain.domain_interview import resolve_hiring_policy, years_required_by_job
    from buddy.services.buddy.domain_scoring_pipeline import _apply_job_years

    assert years_required_by_job("Requires 5+ years of experience in Python.") == 5
    assert years_required_by_job("Build and validate models in Python.") is None
    _mode(monkeypatch, "improved")
    policy = resolve_hiring_policy(None)
    assert policy["auto_disqualifiers"]["under_five_years_experience"]["enabled"] is False
    on = _apply_job_years(policy, "We need 3+ years of experience with SQL.")
    assert on["auto_disqualifiers"]["under_five_years_experience"] | {"applies_to_stages": None} == {
        "enabled": True, "threshold_years": 3, "applies_to_stages": None}
    chosen = resolve_hiring_policy({"auto_disqualifiers": {"under_five_years_experience": {"enabled": True}}})
    assert _apply_job_years(chosen, "No years stated.")["auto_disqualifiers"]["under_five_years_experience"]["enabled"]
    _mode(monkeypatch, "production")
    assert resolve_hiring_policy(None)["auto_disqualifiers"]["under_five_years_experience"]["enabled"] is True


def test_insufficient_is_counted_per_stage(monkeypatch):
    from buddy.services.buddy.brain.domain_interview import DEFAULT_DOMAIN_HIRING_POLICY
    from buddy.services.buddy.brain.types.domain_score import count_evidence

    probed_then_good = [{"stageId": "practical_workflow", "classification": "insufficient", "isPrimary": True},
                        {"stageId": "practical_workflow", "classification": "insufficient"},
                        {"stageId": "practical_workflow", "classification": "insufficient"},
                        {"stageId": "practical_workflow", "classification": "specific"},
                        {"stageId": "input_output", "classification": "insufficient", "isPrimary": True}]
    _mode(monkeypatch, "improved")
    assert count_evidence(probed_then_good, DEFAULT_DOMAIN_HIRING_POLICY)["insufficientOnCoreStages"] == 1
    _mode(monkeypatch, "production")
    assert count_evidence(probed_then_good, DEFAULT_DOMAIN_HIRING_POLICY)["insufficientOnCoreStages"] == 4


def test_live_label_counts_do_not_override_a_strong_scorer_rating(monkeypatch):
    from buddy.services.buddy.brain.domain_interview import DEFAULT_DOMAIN_HIRING_POLICY
    from buddy.services.buddy.brain.types.domain_score import recompute_domain_decision

    def output(app_rating):
        return {
            "autoDisqualifiers": {},
            "mustHaveSignals": {"backgroundRelatedToDomain": True, "handsOnFamiliarityWithApplication": True,
                                "describedCompleteWorkflowFromExperience": True},
            "dimensions": {d: {"rating": r} for d, r in (
                ("applicationProficiency", app_rating), ("workflowExecution", "Strong"),
                ("systematicDecomposition", "Acceptable"), ("outputAndVerification", "Acceptable"))},
        }

    counters = {"insufficientOnCoreStages": 3, "workflowFragmentedOnPrimary": True, "workflowFragmentedOnAnyFollowup": True}
    _mode(monkeypatch, "improved")
    assert recompute_domain_decision(output("Strong"), DEFAULT_DOMAIN_HIRING_POLICY, counters)["decision"] == "pass"
    assert recompute_domain_decision(output("Acceptable"), DEFAULT_DOMAIN_HIRING_POLICY, counters)["decision"] == "fail"
    _mode(monkeypatch, "production")
    assert recompute_domain_decision(output("Strong"), DEFAULT_DOMAIN_HIRING_POLICY, counters)["decision"] == "fail"


# ── plan order and acknowledgement rotation ─────────────────────────────────


def test_candidate_questions_move_to_the_end_of_a_domain_plan():
    plan = {"stages": [{"stageId": s} for s in ("background_intro", "edge_cases", "candidate_questions", "final_approach")]}
    assert [s["stageId"] for s in _move_candidate_questions_last(plan)["stages"]] == [
        "background_intro", "edge_cases", "final_approach", "candidate_questions",
    ]
    already = {"stages": [{"stageId": "final_approach"}, {"stageId": "candidate_questions"}]}
    assert _move_candidate_questions_last(already) is already


def test_improved_ack_rotation_never_offers_that_helps_and_echoes_less():
    shapes = [plan_domain_ack({"stageId": "input_output", "stageIdx": i, "globalFollowupCount": 0}, improved=True) for i in range(24)]
    assert all("That helps" not in " ".join(d["availableConnectors"]) for d in shapes)
    assert all(d["preferredShortNodPhrase"] != "That helps." for d in shapes)
    connectors = sum(1 for d in shapes if d["preferredAckShape"] == "connector")
    assert connectors <= 6, connectors
    # Production mode keeps the ported rotation exactly.
    assert plan_domain_ack({"stageId": "input_output", "stageIdx": 0, "globalFollowupCount": 0})["preferredAckShape"] == "connector"


# ── end to end ───────────────────────────────────────────────────────────────

SCRIPT = textwrap.dedent(
    r'''
    import json, re, sys, time

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_DOMAIN_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()

    from buddy.services.buddy.brain import brain_llm_client as blc
    from buddy.services.buddy.brain.conversation_guard import CANDIDATE_QUESTION_REPLY, REPEAT_REDIRECTS
    from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS

    BRANCH_Q = "Can you give one concrete example of that?"

    def domain_plan(payload):
        stages = []
        for sid in DOMAIN_STAGE_IDS:
            stages.append({
                "stageId": sid,
                "depthTier": "surface",
                "targetClaim": f"{sid} claim",
                "depthBudget": 1,
                "skippable": False,
                "scopeIn": "in", "scopeOut": "out",
                "primaryQuestion": f"Question about {sid.replace('_', ' ')} in {payload['application']}?",
                "evidenceObjective": "names concrete steps",
                "minimumSufficientEvidence": "one concrete example",
                "branches": {"ifInsufficient": {"question": BRANCH_Q}},
            })
        return {
            "planVersion": "M1_domain_test_1", "rationale": "test",
            "sessionMeta": {"domain": payload["domain"], "application": payload["application"],
                            "applications": payload.get("applications") or [payload["application"]]},
            "closingMessage": "Thanks, that is everything from me.",
            "stages": stages,
        }

    def m4(user):
        stage = re.search(r"activeStageId: (\S+)", user).group(1)
        verdict = {"app_capabilities": "insufficient", "input_output": "insufficient",
                   "practical_workflow": "workflowFragmented"}.get(stage, "specific")
        follow = verdict != "specific" and "depthRemaining: 1" in user
        return {"nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                "classification": verdict, "confidence": 0.8, "needsFollowup": follow,
                "followupHint": "one concrete example" if follow else "fine",
                "chosenShape": "connector", "ackReasoning": "x",
                "ack": "Got it — that was useful detail.", "reasoning": "test", "toolStatuses": []}

    calls = []

    def fake_call(self, args):
        calls.append(args.callType)
        if args.callType == "m1_domain":
            payload = json.loads(args.user[: args.user.rindex("}") + 1])
            text = json.dumps(domain_plan(payload))
        elif args.callType == "m4_domain":
            text = json.dumps(m4(args.user))
        elif args.callType == "dynamic_followup":
            text = "How does the candidate use the WAL archive in that workflow?"
        else:
            raise RuntimeError(f"unexpected LLM call: {args.callType}")
        return blc.BrainCallResult(text=text, usage=blc.TokenUsage(inputTokens=10, outputTokens=10),
                                   latencyMs=5, model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewPlan

    ANSWERS = iter([
        "I have spent five years building settlement pipelines on PostgreSQL at a payments company.",
        "At Razorpay I owned the settlement ledger on PostgreSQL, partitioned the tables by day and tuned autovacuum for the hot ones.",
        # learning_new_apps: recycled answer, twice
        "At Razorpay I owned the settlement ledger on PostgreSQL, partitioned the tables by day and tuned autovacuum for the hot ones.",
        "At Razorpay I owned the settlement ledger on PostgreSQL, partitioned the tables by day and tuned autovacuum for the hot ones.",
        "Logical replication lets me stream changes into a reporting replica without locking writers.",
        "Mostly I lean on the query planner output and pg_stat_statements to find the slow paths.",
        "Inputs are bank statement files, outputs are reconciled ledger rows and an exceptions report.",
        "Honestly it was a nightly batch job that loaded files into a staging schema first.",
        "We loaded the file, validated totals, merged into the ledger, then published a summary event.",
        "The WAL archive gave us point in time recovery whenever a bad merge slipped through review.",
        "I map each reconciliation rule to a SQL check that runs inside one transaction per file.",
        "For a missing settlement I would use a window function to find gaps in the sequence numbers.",
        "First the file lands, then a stored procedure normalises it, then a merge job posts entries.",
        "I compare row counts and control totals against the bank file before anything is posted.",
        "When totals disagree I diff the staging rows against the source by reference number.",
        "A scheduled job asserts zero unmatched rows older than a day and pages the on-call engineer.",
        "I would show the engineer the exact query, the plan, and the rows that broke the invariant.",
        "An AI assistant could draft the matching rules but a person must approve each threshold change.",
        "Duplicate files and partial uploads are the edge cases that bit us most often in production.",
        "I would read the docs, rebuild one real workflow end to end, and compare it against known totals.",
        "Partition pruning stopped working after a type change, and the planner output showed it straight away.",
        "We kept a runbook with the exact recovery steps and rehearsed it every quarter with the team.",
    ])
    CANDIDATE_TURNS = iter(["What does the team work on?", "No more questions, thanks."])

    def answer_for(question):
        if "candidate questions" in question or "anything else you'd like to ask" in question:
            return next(CANDIDATE_TURNS)
        return next(ANSWERS)

    with TestClient(app) as client:
        token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
        H = {"Authorization": f"Bearer {token}"}
        assignments = client.get("/api/local/assignments", params={"userId": DEMO_USER_ID}).json()["data"]
        challenges = {c["challengeName"]: c["challengeId"] for c in client.get("/api/local/challenges", headers=H).json()["data"]}
        tc = {a["challengeId"]: a["trackChallengeId"] for a in assignments}[challenges[DEMO_DOMAIN_CHALLENGE_NAME]]
        sid = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=H).json()["data"]["sessionId"]
        base = f"/api/buddy/sessions/{sid}"
        client.post(f"{base}/consent", json={"recordingConsent": True}, headers=H)
        client.post(f"{base}/device-check", json={"cameraAvailable": True, "microphoneAvailable": True,
                                                 "screenShareAvailable": True}, headers=H)
        deadline = time.time() + 60
        while time.time() < deadline:
            with db_session() as s:
                if s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first():
                    break
            time.sleep(0.2)
        r = client.post(f"{base}/start", headers=H)
        assert r.status_code == 200, r.text
        transcript = [("buddy", r.json()["data"]["turn"]["contentText"])]
        awaiting = None
        for _ in range(40):
            answer = answer_for(transcript[-1][1] or "")
            res = client.post(f"{base}/turns", json={"transcriptText": answer}, headers=H)
            assert res.status_code == 200, res.text
            nt = res.json()["data"]["nextTurn"] or {}
            transcript.append(("you", answer))
            transcript.append(("buddy", nt.get("contentText")))
            awaiting = nt.get("awaiting")
            if awaiting == "interview_complete":
                break

    print("QUALITY_E2E", json.dumps({"transcript": transcript, "awaiting": awaiting, "calls": calls}))
    '''
)


GENERAL_SCRIPT = textwrap.dedent(
    r'''
    import json, sys, time

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()

    from buddy.services.buddy.brain import brain_llm_client as blc

    PLAN = {
        "candidateName": "Priya Sharma", "role": "Backend Engineer", "rationale": "test",
        "stages": [
            {"stageId": "opening", "stageLabel": "Opening", "stageType": "openingClosing",
             "primaryQuestion": "Hi Priya, thanks for joining today. To start, could you confirm the city you're currently based in?",
             "targetClaim": None, "depthBudget": 0, "evidenceObjective": None, "minimumSufficientEvidence": None, "branches": []},
            {"stageId": "employment0", "stageLabel": "Employment - Razorpay", "stageType": "substantive",
             "primaryQuestion": "At Razorpay you built the ledger API. What did you personally own in it?",
             "targetClaim": "Razorpay ledger API", "depthBudget": 2, "evidenceObjective": "ownership",
             "minimumSufficientEvidence": "names a component they built",
             "branches": [{"key": "ifTooGeneric", "question": "Could you walk me through one request through that API?"}]},
            {"stageId": "projectFocus", "stageLabel": "Project", "stageType": "substantive",
             "primaryQuestion": "How did you measure the latency improvement on the settlement service?",
             "targetClaim": "40% latency cut", "depthBudget": 1, "evidenceObjective": "metric",
             "minimumSufficientEvidence": "baseline and final number",
             "branches": [{"key": "ifTooGeneric", "question": "Could you walk me through one request through that API?"}]},
            {"stageId": "closing", "stageLabel": "Closing", "stageType": "openingClosing", "primaryQuestion": None,
             "targetClaim": None, "depthBudget": 0, "evidenceObjective": None, "minimumSufficientEvidence": None, "branches": []},
        ],
        "candidateAddendum": {"stageId": "candidateAddendum",
                              "primaryQuestion": "Before we wrap up, is there anything you'd like to add, or anything you'd like to ask me about the role or the process?"},
        "closingMessage": "Thanks so much, Priya. Our team will review everything and follow up soon.",
    }

    def m4(user):
        body = json.JSONDecoder().raw_decode(user[user.index("{"):])[0]
        stage = body.get("activeStageId")
        weak = stage in ("employment0", "projectFocus")
        return {"chosenShape": "short_nod", "ackReasoning": "x", "ack": "That helps.",
                "nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                "classification": "tooGeneric" if weak else "specific", "confidence": 0.8,
                "needsFollowup": weak and body.get("depthRemaining", 0) > 0,
                "followupHint": "one request", "reasoning": "test"}

    def fake_call(self, args):
        if args.callType == "m1_plan":
            text = json.dumps(PLAN)
        elif args.callType in ("m4_evaluator_fast",):
            text = json.dumps(m4(args.user))
        elif args.callType == "dynamic_followup":
            text = "What did the candidate measure before the change?"
        else:
            text = "{}"
        return blc.BrainCallResult(text=text, usage=blc.TokenUsage(inputTokens=10, outputTokens=10),
                                   latencyMs=5, model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewPlan

    REPEATED = "I worked on the ledger with my team and we made it faster and more reliable for the merchants over time."
    ANSWERS = iter([
        "I'm based in Bengaluru.",
        REPEATED,
        REPEATED,
        "We measured p99 latency in Grafana before and after the rollout, it went from 800 to 480 milliseconds.",
        "The settlement batch job was the slowest part, we split it per merchant.",
        "Retries used a request key so a duplicate call returned the stored response.",
        "I decide the sprint scope and the rollout order; my manager signs off on hiring.",
        "A migration overran by two weeks, so we now rehearse every cut-over on a staging copy first.",
        "We added a canary stage and an automatic rollback when error rates rise.",
        "I would split the work into smaller releases and agree the order with the product lead.",
    ])
    CANDIDATE_TURNS = iter(["How soon will I hear back?", "No more questions, thanks."])

    with TestClient(app) as client:
        token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
        H = {"Authorization": f"Bearer {token}"}
        assignments = client.get("/api/local/assignments", params={"userId": DEMO_USER_ID}).json()["data"]
        challenges = {c["challengeName"]: c["challengeId"] for c in client.get("/api/local/challenges", headers=H).json()["data"]}
        tc = {a["challengeId"]: a["trackChallengeId"] for a in assignments}[challenges[DEMO_CHALLENGE_NAME]]
        sid = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=H).json()["data"]["sessionId"]
        base = f"/api/buddy/sessions/{sid}"
        client.post(f"{base}/consent", json={"recordingConsent": True}, headers=H)
        client.post(f"{base}/device-check", json={"cameraAvailable": True, "microphoneAvailable": True,
                                                 "screenShareAvailable": True}, headers=H)
        deadline = time.time() + 60
        while time.time() < deadline:
            with db_session() as s:
                if s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first():
                    break
            time.sleep(0.2)
        status = client.get(f"{base}/status", headers=H).json()["data"]
        r = client.post(f"{base}/start", headers=H)
        assert r.status_code == 200, r.text
        transcript = [("buddy", r.json()["data"]["turn"]["contentText"])]
        awaiting = None
        for _ in range(20):
            q = transcript[-1][1] or ""
            answer = next(CANDIDATE_TURNS) if ("ask me about the role" in q or "anything else you'd like to ask" in q) else next(ANSWERS)
            res = client.post(f"{base}/turns", json={"transcriptText": answer}, headers=H)
            assert res.status_code == 200, res.text
            nt = res.json()["data"]["nextTurn"] or {}
            transcript.append(("you", answer))
            transcript.append(("buddy", nt.get("contentText")))
            awaiting = nt.get("awaiting")
            if awaiting == "interview_complete":
                break

    print("QUALITY_E2E", json.dumps({"transcript": transcript, "awaiting": awaiting, "status": status}))
    '''
)


def test_general_interview_question_and_answer_behaviour(tmp_path):
    from buddy.services.buddy.brain.conversation_guard import CANDIDATE_QUESTION_REPLY, REPEAT_REDIRECTS

    out = _run_interview(tmp_path, GENERAL_SCRIPT)
    buddy = [text or "" for role, text in out["transcript"] if role == "buddy"]
    assert out["status"].get("browserRecognition") is True  # client transcription in tests: browser allowed
    assert "Here's how this will go" in buddy[0] and buddy[0].startswith("Hi Priya, thanks for joining today."), buddy[0]
    assert not any("That helps" in t for t in buddy), buddy  # nod after weak answers dropped
    assert not any("the candidate" in t.lower() for t in buddy), buddy
    assert sum(1 for t in buddy if t.startswith(REPEAT_REDIRECTS)) == 1, buddy
    # Asked once, re-asked once after the recycled answer, never a third time
    # (projectFocus carries the same branch question and must not reuse it).
    assert sum(1 for t in buddy if "Could you walk me through one request through that API?" in t) == 2, buddy
    assert CANDIDATE_QUESTION_REPLY in buddy, buddy
    assert out["awaiting"] == "interview_complete", buddy[-3:]


def _run_interview(tmp_path: Path, script: str = SCRIPT) -> dict:
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'quality.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    env["BUDDY_FIDELITY_MODE"] = "improved"
    env["BUDDY_LLM_WARM_UP"] = "false"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-c", script], cwd=str(BACKEND), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=240,
    )
    line = next((l for l in proc.stdout.splitlines() if l.startswith("QUALITY_E2E ")), None)
    assert line, proc.stdout[-3000:] + proc.stderr[-6000:]
    return json.loads(line[len("QUALITY_E2E ") :])


def test_domain_interview_question_and_answer_behaviour(tmp_path):
    from buddy.services.buddy.brain.conversation_guard import CANDIDATE_QUESTION_REPLY, REPEAT_REDIRECTS

    out = _run_interview(tmp_path)
    buddy = [text or "" for role, text in out["transcript"] if role == "buddy"]
    pairs = out["transcript"]

    # Opening: greeting, what to expect, then the first question.
    assert "Here's how this will go" in buddy[0], buddy[0]

    # Nothing third-person or internal is ever spoken.
    assert not any("the candidate" in t.lower() for t in buddy), buddy
    assert any("How do you use the WAL archive" in t for t in buddy), buddy

    # Recycled answer: named once, question re-asked, then the interview moves on.
    redirects = [t for t in buddy if t.startswith(REPEAT_REDIRECTS)]
    assert len(redirects) == 1, redirects
    redirect_at = buddy.index(redirects[0])
    assert "learning new apps" in redirects[0], redirects[0]
    after = buddy[redirect_at + 1]
    assert "learning new apps" not in after and not after.startswith("Got it"), after

    # The shared branch question is asked once, never a second time.
    assert sum(1 for t in buddy if "Can you give one concrete example of that?" in t) == 1, buddy

    # No acknowledgement after a weak answer.
    for i, (role, text) in enumerate(pairs):
        if role == "buddy" and text and "concrete example" in text:
            assert not text.startswith("Got it"), text

    # Candidate questions come last: final approach first, then their questions
    # are answered honestly, and only the sign-off follows.
    final_idx = next(i for i, t in enumerate(buddy) if "final approach" in t)
    cq_idx = next(i for i, t in enumerate(buddy) if "candidate questions" in t)
    assert final_idx < cq_idx, (final_idx, cq_idx)
    # "What does the team work on?" is answered from the job description.
    assert any(t.startswith("Here's what the role description says:") for t in buddy), buddy[-4:]
    assert out["awaiting"] == "interview_complete", buddy[-3:]
    # Several weak answers: the sign-off is neutral, not the plan's warm one.
    from buddy.services.buddy.brain.conversation_guard import NEUTRAL_CLOSING

    assert buddy[-1] == NEUTRAL_CLOSING, buddy[-1]
