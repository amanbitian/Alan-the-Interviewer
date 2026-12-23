"""Role-specific coding problems, role-aware selection and per-candidate difficulty."""
from __future__ import annotations

import shutil

import pytest

from buddy.tech.bank.coding import CODING_PROBLEMS
from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS
from buddy.tech.bank.sql_coding import SQL_CODING_PROBLEMS
from buddy.tech.constants import LEVEL_DIFFICULTY, ROLE_FAMILIES
from buddy.tech.problem_bank import _expected_from_reference, choose_from_pool, validate_problem
from buddy.tech.profile import infer_role_families
from buddy.tech.resolver import normalize_tech_config
from buddy.tech.sandbox import Sandbox, TestCase

ALL_CODING = CODING_PROBLEMS + ROLE_CODING_PROBLEMS + SQL_CODING_PROBLEMS


# ── bank integrity ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("problem", ROLE_CODING_PROBLEMS, ids=lambda p: p["id"])
def test_role_problems_are_valid(problem):
    assert validate_problem(problem) == []
    assert problem["roles"] and set(problem["roles"]) <= set(ROLE_FAMILIES)
    assert all(level in LEVEL_DIFFICULTY for level in problem["levels"])
    for lang, code in problem["starter_code"].items():
        assert problem["signature"][lang] in code
    assert problem["reference_solution"].get("javascript"), "every role problem carries a JavaScript reference"
    for c in problem["clarifications"]:
        assert c.get("keywords"), c["q"]


def test_problem_ids_are_unique():
    ids = [p["id"] for p in ALL_CODING]
    assert len(ids) == len(set(ids))


def _cases(problem):
    cases = []
    for i, t in enumerate(problem["tests"]):
        args = t["gen"]() if callable(t.get("gen")) else t["args"]
        cases.append(TestCase(i, args, _expected_from_reference(problem, args), bool(t.get("visible"))))
    return cases


def _sandbox_ready(language: str) -> bool:
    return language in Sandbox().available_languages() and Sandbox().readiness()["languages"].get(language)


@pytest.mark.parametrize("language", ["python", "javascript"])
@pytest.mark.parametrize("problem", ROLE_CODING_PROBLEMS, ids=lambda p: p["id"])
def test_both_references_pass_every_test_in_the_sandbox(problem, language):
    # The JavaScript reference agreeing with the Python one on every case shows the
    # statement, the expected values and the comparison mode work in both languages.
    if not _sandbox_ready(language):
        pytest.skip(f"code runner for {language} not available")
    code = problem["reference_solution"][language]
    r = Sandbox().run(language, code, problem["signature"], _cases(problem), 30)
    assert r.passed == r.total == len(problem["tests"]), r.as_dict()


# ── coverage: every family has a problem at every level ──────────────────────
@pytest.mark.parametrize("family", ROLE_FAMILIES)
@pytest.mark.parametrize("level", list(LEVEL_DIFFICULTY))
def test_each_family_has_a_problem_near_each_level(family, level):
    want = LEVEL_DIFFICULTY[level][0]
    fits = [p["id"] for p in ALL_CODING if family in p.get("roles", []) and abs(p["difficulty"] - want) <= 1]
    assert fits, f"no {family} problem within one step of difficulty {want} ({level})"


# ── selection ────────────────────────────────────────────────────────────────
def _pool():
    return [{**{k: p.get(k) for k in ("id", "difficulty", "topics", "levels")}, "kind": "coding",
             "roles": p.get("roles", []), "exposureCount": 0} for p in ALL_CODING]


def _pick(level, families, difficulty=None, section=None):
    return choose_from_pool(_pool(), section or {"type": "coding", "count": 1}, level, seed="s1", exclude=set(),
                            difficulty=difficulty, role_families=families)[0]


ROLE_OF = {p["id"]: p.get("roles", []) for p in ALL_CODING}
DIFF_OF = {p["id"]: p["difficulty"] for p in ALL_CODING}


@pytest.mark.parametrize("family", ROLE_FAMILIES)
@pytest.mark.parametrize("level", ["L3", "L4", "L5", "L6"])
def test_selection_picks_a_problem_for_the_role_at_the_level(family, level):
    pid = _pick(level, [family])
    assert family in ROLE_OF[pid]
    assert abs(DIFF_OF[pid] - LEVEL_DIFFICULTY[level][0]) <= 1


def test_different_roles_at_one_level_get_different_problems():
    picks = {f: _pick("L4", [f]) for f in ROLE_FAMILIES}
    assert len(set(picks.values())) == len(ROLE_FAMILIES), picks


def test_primary_family_comes_before_the_secondary_one():
    assert "platform" in ROLE_OF[_pick("L5", ["platform", "ml"])]
    assert "ml" in ROLE_OF[_pick("L5", ["ml", "platform"])]


def test_no_family_keeps_the_original_choice():
    original = choose_from_pool(_pool(), {"type": "coding", "count": 1}, "L4", seed="s1", exclude=set())
    assert _pick("L4", []) == original[0]


def test_pinned_problem_still_wins():
    section = {"type": "coding", "count": 1, "problem_ids": ["valid_brackets"]}
    assert _pick("L5", ["quant"], section=section) == "valid_brackets"


def test_adaptive_difficulty_stays_in_the_role():
    # After a clean warm-up the main problem is asked one step harder.
    pid = _pick("L4", ["quant"], difficulty=4)
    assert pid == "match_orders"


# ── role inference ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("title, jd, expected", [
    ("Senior Quant Developer, Low-Latency Simulation and Execution", "", ["quant"]),
    ("Frontend Software Developer", "Build React screens.", ["frontend"]),
    ("Full-stack Software Developer", "", ["backend", "frontend"]),
    ("Platform Software Developer", "Kubernetes clusters and reliability.", ["platform"]),
    ("Data Engineer", "ETL pipelines and SQL in the warehouse.", ["data"]),
    ("Machine Learning Engineer", "Model training and inference.", ["ml"]),
    ("Software Engineer", "", []),
])
def test_infer_role_families(title, jd, expected):
    assert infer_role_families(title, jd) == expected


def test_config_role_family_overrides_and_full_stack_expands():
    assert normalize_tech_config({"role_family": "quant"})["roleFamilies"] == ["quant"]
    assert normalize_tech_config({"role_family": "full-stack"})["roleFamilies"] == ["backend", "frontend"]
    assert normalize_tech_config({"role_family": "nonsense"})["roleFamilies"] == []
    assert normalize_tech_config({})["roleFamilies"] == []


# ── per-candidate difficulty layers ──────────────────────────────────────────
from buddy.services.buddy.difficulty_layers import apply_layers, normalize_layers, resolve_layers  # noqa: E402

TECH = {"technical_interview": {"target_level": "L4"}, "interview_tuning": {"difficulty": "intermediate", "depth": "auto"}}


def test_layers_normalize_aliases_and_levels():
    assert normalize_layers({"overall": "Senior", "interview": "medium", "coding": "hard"}) == {
        "overall": "hard", "interview": "intermediate", "coding": "L5"}
    assert normalize_layers({"coding": "l6"})["coding"] == "L6"
    assert normalize_layers({"overall": "???"}) == {"overall": None, "interview": None, "coding": None}


def test_candidate_overall_sets_both_rounds():
    out = apply_layers(TECH, {"overall": "hard"})
    assert out["interview_tuning"]["difficulty"] == "hard"
    assert out["interview_tuning"]["depth"] == "deep"          # follows the chosen difficulty
    assert out["technical_interview"]["target_level"] == "L5"
    assert TECH["technical_interview"]["target_level"] == "L4"  # the challenge itself is untouched


def test_specific_layer_beats_overall():
    out = apply_layers(TECH, {"overall": "easy", "coding": "L6"})
    assert out["interview_tuning"]["difficulty"] == "easy"
    assert out["technical_interview"]["target_level"] == "L6"


def test_explicit_challenge_depth_is_kept():
    cfg = {"interview_tuning": {"difficulty": "easy", "depth": "light"}}
    assert apply_layers(cfg, {"interview": "hard"})["interview_tuning"] == {"difficulty": "hard", "depth": "light"}


def test_nothing_set_changes_nothing():
    assert apply_layers(TECH, {}) is TECH
    assert apply_layers(None, {"overall": None}) is None


def test_challenge_overall_applies_when_the_layer_is_unset():
    cfg = {"difficulty": {"overall": "hard"}, "technical_interview": {}}
    out = apply_layers(cfg, {})
    assert out["interview_tuning"]["difficulty"] == "hard"
    assert out["technical_interview"]["target_level"] == "L5"


def test_auto_reads_the_job_description():
    r = resolve_layers({}, {"overall": "auto"}, "Senior Backend Engineer with 8+ years of experience")
    assert r["interview"]["value"] == "hard" and r["coding"]["value"] == "L5"
    r = resolve_layers({}, {"interview": "auto"}, "Junior analyst, internship")
    assert r["interview"]["value"] == "easy"


def test_coding_layer_ignored_without_a_coding_round():
    out = apply_layers({"interview_tuning": {"difficulty": "easy"}}, {"coding": "L6"})
    assert "technical_interview" not in out


def test_interview_layer_sets_the_spoken_level_of_a_coding_interview():
    out = apply_layers(TECH, {"coding": "L6", "interview": "easy"})
    assert out["technical_interview"]["target_level"] == "L6"
    assert out["technical_interview"]["interview_level"] == "L3"
    cfg = normalize_tech_config(out["technical_interview"])
    assert cfg["targetLevel"] == "L6" and cfg["interviewLevel"] == "L3"
    assert normalize_tech_config({"target_level": "L5"})["interviewLevel"] == "L5"   # unset → same as coding
