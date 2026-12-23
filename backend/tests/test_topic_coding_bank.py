"""Coding topics: the topic problems, topic-aware selection, per-candidate topics
and the optional short coding round for spoken-only roles."""
from __future__ import annotations

import pytest

from buddy.tech.bank.coding import CODING_PROBLEMS
from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS
from buddy.tech.bank.sql_coding import SQL_CODING_PROBLEMS
from buddy.tech.bank.topic_coding import TOPIC_CODING_PROBLEMS
from buddy.tech.constants import CODING_TOPICS, normalize_coding_topics, problem_coding_topics
from buddy.tech.problem_bank import _expected_from_reference, choose_from_pool, validate_problem
from buddy.tech.resolver import normalize_tech_config
from buddy.tech.sandbox import Sandbox, TestCase

ALL_CODING = CODING_PROBLEMS + ROLE_CODING_PROBLEMS + TOPIC_CODING_PROBLEMS + SQL_CODING_PROBLEMS


@pytest.mark.parametrize("problem", TOPIC_CODING_PROBLEMS, ids=lambda p: p["id"])
def test_topic_problems_are_valid(problem):
    assert validate_problem(problem) == []
    assert problem_coding_topics(problem["topics"]), "every topic problem falls under a catalogue topic"
    for lang, code in problem["starter_code"].items():
        assert problem["signature"][lang] in code
    assert "keep the signature" not in problem["starter_code"]["python"]


def test_problem_ids_are_unique():
    ids = [p["id"] for p in ALL_CODING]
    assert len(ids) == len(set(ids))


def _cases(problem):
    cases = []
    for i, t in enumerate(problem["tests"]):
        args = t["gen"]() if callable(t.get("gen")) else t["args"]
        cases.append(TestCase(i, args, _expected_from_reference(problem, args), bool(t.get("visible"))))
    return cases


@pytest.mark.parametrize("language", ["python", "javascript"])
@pytest.mark.parametrize("problem", TOPIC_CODING_PROBLEMS, ids=lambda p: p["id"])
def test_both_references_pass_every_test_in_the_sandbox(problem, language):
    if language not in Sandbox().available_languages() or not Sandbox().readiness()["languages"].get(language):
        pytest.skip(f"code runner for {language} not available")
    r = Sandbox().run(language, problem["reference_solution"][language], problem["signature"], _cases(problem), 30)
    assert r.passed == r.total == len(problem["tests"]), r.as_dict()


# ── catalogue ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("topic", ["dynamic_programming", "backtracking", "arrays", "strings", "trees", "graphs",
                                   "binary_search", "greedy", "two_pointers", "hashing"])
def test_requested_topics_have_a_problem_for_every_level(topic):
    # Within one step of each level's target difficulty (the selection's own tolerance).
    from buddy.tech.constants import LEVEL_DIFFICULTY

    diffs = {p["difficulty"] for p in ALL_CODING if topic in problem_coding_topics(p["topics"])}
    for level, (target, *_rest) in LEVEL_DIFFICULTY.items():
        assert any(abs(d - target) <= 1 for d in diffs), (topic, level, sorted(diffs))


def test_every_catalogue_topic_has_a_problem():
    missing = [t for t in CODING_TOPICS if not any(t in problem_coding_topics(p["topics"]) for p in ALL_CODING)]
    assert missing == []


def test_topic_names_are_normalized():
    assert normalize_coding_topics(["DP", "back tracking", "Arrays", "strings", "nonsense", "dp"]) == [
        "dynamic_programming", "backtracking", "arrays", "strings"]
    assert normalize_coding_topics("Dynamic programming") == ["dynamic_programming"]
    assert normalize_coding_topics(None) == []
    assert normalize_tech_config({"coding_topics": ["dp", "graphs"]})["codingTopics"] == ["dynamic_programming", "graphs"]


# ── selection ────────────────────────────────────────────────────────────────
def _pool():
    return [{**{k: p.get(k) for k in ("id", "difficulty", "topics", "levels")}, "kind": "coding",
             "roles": p.get("roles", []), "exposureCount": 0} for p in ALL_CODING]


TOPICS_OF = {p["id"]: problem_coding_topics(p["topics"]) for p in ALL_CODING}
DIFF_OF = {p["id"]: p["difficulty"] for p in ALL_CODING}


def _pick(level, topics=None, families=None, difficulty=None, section=None, exclude=()):
    return choose_from_pool(_pool(), section or {"type": "coding", "count": 1}, level, seed="s1", exclude=set(exclude),
                            difficulty=difficulty, role_families=families, coding_topics=topics)[0]


@pytest.mark.parametrize("topic", ["dynamic_programming", "backtracking", "trees", "binary_search", "two_pointers", "greedy"])
@pytest.mark.parametrize("level", ["L3", "L4", "L5"])
def test_a_chosen_topic_is_what_gets_asked(topic, level):
    pid = _pick(level, [topic], families=["backend"])
    assert topic in TOPICS_OF[pid]


def test_topic_comes_before_role_and_difficulty_still_counts():
    pid = _pick("L5", ["dynamic_programming"], families=["quant"])
    assert "dynamic_programming" in TOPICS_OF[pid] and DIFF_OF[pid] >= 4


def test_no_topic_is_the_standard_choice():
    standard = choose_from_pool(_pool(), {"type": "coding", "count": 1}, "L4", seed="s1", exclude=set(),
                                role_families=["quant"])
    assert _pick("L4", [], families=["quant"]) == standard[0]
    assert _pick("L4", None, families=["quant"]) == standard[0]


def test_earlier_listed_topic_first_and_seen_problems_skipped():
    first = _pick("L4", ["backtracking", "dynamic_programming"])
    assert "backtracking" in TOPICS_OF[first]
    second = _pick("L4", ["backtracking", "dynamic_programming"], exclude=[first])
    assert second != first


# ── per-candidate topics and the short coding round ──────────────────────────
from buddy.services.buddy import coding_round  # noqa: E402
from buddy.services.buddy.difficulty_layers import apply_layers  # noqa: E402


def test_candidate_topics_replace_the_challenge_topics():
    cfg = {"technical_interview": {"target_level": "L4", "coding_topics": ["graphs"]}}
    out = apply_layers(cfg, {"codingTopics": ["dp", "arrays"]})
    assert out["technical_interview"]["coding_topics"] == ["dynamic_programming", "arrays"]
    assert apply_layers(cfg, {"codingTopics": []}) is cfg


BANK = [{"id": f"Q{i:02d}", "question": f"Question {i}?", "competency": "c"} for i in range(1, 21)]
DS = {"domain_interview": {"domain": "Data science"}, "question_bank": BANK, "interview_tuning": {"difficulty": "hard"}}


def test_coding_round_is_off_unless_asked():
    assert coding_round.settings(DS) is None
    assert coding_round.apply_coding_round(DS) is DS
    assert coding_round.settings({**DS, "coding_round": {"enabled": False}}) is None


def test_coding_round_builds_a_spoken_screen_plus_one_problem():
    cfg = {**DS, "coding_round": {"enabled": True, "minutes": 15, "topics": ["dp"]}}
    out = coding_round.apply_coding_round(cfg, "", 35)
    tech = out["technical_interview"]
    types = [s["type"] for s in tech["sections"]]
    assert types == ["intro", "tech_discussion", "coding", "candidate_questions", "close"]
    spoken = tech["sections"][1]["questions"]
    assert 3 <= len(spoken) <= len(BANK) and spoken[0]["id"] == "Q01"       # spread across the bank, in order
    assert tech["target_level"] == "L5"                                       # from the role's difficulty (hard)
    assert tech["coding_topics"] == ["dynamic_programming"]
    assert tech["duration_minutes"] == 35 + 15
    cfg_tech = normalize_tech_config(tech)
    assert [s["type"] for s in cfg_tech["sections"]][2] == "coding" and len(cfg_tech["sections"][1]["questions"]) == len(spoken)
    assert "technical_interview" not in DS                                    # the challenge is untouched


def test_coding_round_without_a_written_bank_uses_a_deep_dive():
    out = coding_round.apply_coding_round({"question_bank": "auto", "coding_round": True}, "", 35)
    assert [s["type"] for s in out["technical_interview"]["sections"]][1] == "experience_deep_dive"


def test_coding_round_never_replaces_an_existing_coding_interview():
    cfg = {"technical_interview": {"target_level": "L4"}, "coding_round": True}
    assert coding_round.apply_coding_round(cfg) is cfg


def test_candidate_layers_apply_on_top_of_the_coding_round():
    cfg = coding_round.apply_coding_round({**DS, "coding_round": "short"}, "", 35)
    out = apply_layers(cfg, {"coding": "L3", "codingTopics": ["strings"]})
    assert out["technical_interview"]["target_level"] == "L3"
    assert out["technical_interview"]["coding_topics"] == ["strings"]
