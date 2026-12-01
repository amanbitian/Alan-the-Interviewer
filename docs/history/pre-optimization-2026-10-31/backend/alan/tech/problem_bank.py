"""Problem bank: seeding, loading, selection.

Selection is code, never the LLM (tech_interview.md §9.2):

* pinned `problem_ids` on the section win;
* otherwise pick an approved problem of the section's kind, closest to the
  target difficulty for the level, preferring problems tagged for the level,
  never one this candidate has seen before, lowest exposure first, with a
  deterministic tie-break seeded by the session id.

The candidate is always scored against the TARGET level, so an easier problem
chosen after a weak warm-up can never inflate a hire decision.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any, Iterable, Optional

from sqlalchemy import select

from alan.db import db_session
from alan.tech.constants import LEVEL_DIFFICULTY, SECTION_BEHAVIORAL, SECTION_DESIGN, SECTION_DISCUSSION, SECTION_WARMUP
from alan.tech.models import AlanTechSection, TechProblem, TechProblemTest
from alan.tech.sandbox import TestCase

logger = logging.getLogger("alan.tech.problem_bank")

SECTION_KIND = {SECTION_DESIGN: "design", SECTION_BEHAVIORAL: "behavioral", SECTION_DISCUSSION: "discussion"}


# ── seeding ──────────────────────────────────────────────────────────────────
def _expected_from_reference(problem: dict[str, Any], args: list[Any]) -> Any:
    """Run the trusted reference solution in-process to get the expected value."""
    ref = problem.get("reference_solution", {}).get("python")
    name = problem.get("signature", {}).get("python")
    ns: dict[str, Any] = {}
    exec(compile(ref, f"<ref:{problem['id']}>", "exec"), ns)  # noqa: S102 - trusted bank code
    import copy

    return ns[name](*copy.deepcopy(args))


def _row_fields(problem: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": problem.get("kind", "coding"),
        "title": problem["title"],
        "statement": problem["statement"],
        "constraints": problem.get("constraints", []),
        "examples": problem.get("examples", []),
        "difficulty": int(problem.get("difficulty", 3)),
        "topics": problem.get("topics", []),
        "levels": problem.get("levels", []),
        "expected_minutes": int(problem.get("expected_minutes", 25)),
        "optimal_complexity": problem.get("optimal_complexity", {}),
        "clarifications": problem.get("clarifications", []),
        "hint_ladder": problem.get("hint_ladder", []),
        "follow_ups": problem.get("follow_ups", []),
        "rubric_anchors": problem.get("rubric_anchors", {}),
        "pitfalls": problem.get("pitfalls", []),
        "signature": problem.get("signature", {}),
        "starter_code": problem.get("starter_code", {}),
        "reference_solution": problem.get("reference_solution", {}),
        "extra": problem.get("extra", {}),
        "status": problem.get("status", "approved"),
    }


def validate_problem(problem: dict[str, Any], *, check_tests: bool = True) -> list[str]:
    """Bank-entry checks the admin API and the seeder both run."""
    errors: list[str] = []
    for key in ("id", "title", "statement"):
        if not problem.get(key):
            errors.append(f"missing {key}")
    kind = problem.get("kind", "coding")
    if kind not in ("coding", "design", "behavioral", "discussion"):
        errors.append("kind must be coding, design, behavioral or discussion")
    if kind in ("coding", "design") and len(problem.get("hint_ladder", [])) != 4:
        errors.append("hint_ladder must have exactly 4 levels")
    if kind == "coding":
        sig = problem.get("signature") or {}
        if not sig.get("python"):
            errors.append("signature.python is required")
        if not (problem.get("reference_solution") or {}).get("python"):
            errors.append("reference_solution.python is required")
        tests = problem.get("tests") or []
        if check_tests and sum(1 for t in tests if t.get("visible")) < 1:
            errors.append("at least one visible test is required")
        if check_tests and sum(1 for t in tests if not t.get("visible")) < 3:
            errors.append("at least three hidden tests are required")
        if len(problem.get("clarifications", [])) < 4:
            errors.append("at least four clarifications are required")
    return errors


def upsert_problem(problem: dict[str, Any], *, replace_tests: bool = True) -> str:
    """Insert or update one bank entry (and regenerate its tests when given).
    An edit without `tests` keeps the stored tests — allowed only when some exist."""
    with db_session() as s:
        has_tests = s.scalars(select(TechProblemTest.id).where(TechProblemTest.problem_id == problem.get("id")).limit(1)).first() is not None
    errors = validate_problem(problem, check_tests=bool(problem.get("tests")) or not has_tests)
    if errors:
        raise ValueError(f"problem {problem.get('id')}: " + "; ".join(errors))
    tests: list[dict[str, Any]] = []
    for idx, t in enumerate(problem.get("tests") or []):
        args = t["gen"]() if callable(t.get("gen")) else t["args"]
        expected = t["expected"] if "expected" in t else _expected_from_reference(problem, args)
        tests.append(
            {
                "idx": idx,
                "args": args,
                "expected": expected,
                "visible": bool(t.get("visible")),
                "category": t.get("category", "basic"),
                "weight": float(t.get("weight", 1)),
            }
        )
    with db_session() as s:
        row = s.get(TechProblem, problem["id"])
        fields = _row_fields(problem)
        if row is None:
            s.add(TechProblem(id=problem["id"], **fields))
        else:
            for key, value in fields.items():
                setattr(row, key, value)
        s.flush()
        if replace_tests and (tests or problem.get("kind", "coding") != "coding"):
            s.query(TechProblemTest).filter(TechProblemTest.problem_id == problem["id"]).delete(synchronize_session=False)
            for t in tests:
                s.add(TechProblemTest(problem_id=problem["id"], **t))
    return problem["id"]


def _content_hash(problem: dict[str, Any]) -> str:
    material = repr({k: v for k, v in problem.items() if k != "tests"}) + repr(
        [{k: v for k, v in t.items() if k != "gen"} for t in problem.get("tests", [])]
    )
    return hashlib.sha1(material.encode()).hexdigest()[:12]


def seed_problem_bank() -> int:
    """Idempotent: inserts missing seed problems and refreshes seed problems
    whose content changed, but never touches a problem an admin edited
    (`extra.source != "seed"`)."""
    from alan.tech.bank.coding import CODING_PROBLEMS
    from alan.tech.bank.conversational import BEHAVIORAL_PROBLEMS, DESIGN_PROBLEMS, DISCUSSION_PROBLEMS

    changed = 0
    for problem in [*CODING_PROBLEMS, *DESIGN_PROBLEMS, *BEHAVIORAL_PROBLEMS, *DISCUSSION_PROBLEMS]:
        digest = _content_hash(problem)
        with db_session() as s:
            row = s.get(TechProblem, problem["id"])
            current = (row.extra or {}) if row is not None else None
        if current is not None and (current.get("source") != "seed" or current.get("seedHash") == digest):
            continue
        entry = dict(problem)
        entry["extra"] = {**problem.get("extra", {}), "source": "seed", "seedHash": digest}
        try:
            upsert_problem(entry)
            changed += 1
        except Exception:  # noqa: BLE001 - one bad entry must not block the rest
            logger.exception("[ProblemBank] seeding %s failed", problem.get("id"))
    return changed


# ── loading ──────────────────────────────────────────────────────────────────
def problem_dict(row: TechProblem) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "statement": row.statement,
        "constraints": row.constraints or [],
        "examples": row.examples or [],
        "difficulty": row.difficulty,
        "topics": row.topics or [],
        "levels": row.levels or [],
        "expectedMinutes": row.expected_minutes,
        "optimalComplexity": row.optimal_complexity or {},
        "clarifications": row.clarifications or [],
        "hintLadder": row.hint_ladder or [],
        "followUps": row.follow_ups or [],
        "rubricAnchors": row.rubric_anchors or {},
        "pitfalls": row.pitfalls or [],
        "signature": row.signature or {},
        "starterCode": row.starter_code or {},
        "referenceSolution": row.reference_solution or {},
        "extra": row.extra or {},
        "status": row.status,
        "exposureCount": row.exposure_count,
    }


def section_problem(section: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The problem a plan section holds: an inline one (experience deep
    dive, built from the résumé) or a bank entry."""
    if isinstance(section.get("inlineProblem"), dict):
        return section["inlineProblem"]
    return load_problem(section["problemId"]) if section.get("problemId") else None


def load_problem(problem_id: str) -> Optional[dict[str, Any]]:
    with db_session() as s:
        row = s.get(TechProblem, problem_id)
        return problem_dict(row) if row is not None else None


def list_problems(include_retired: bool = False) -> list[dict[str, Any]]:
    with db_session() as s:
        stmt = select(TechProblem).order_by(TechProblem.kind, TechProblem.difficulty, TechProblem.id)
        rows = s.scalars(stmt).all()
        counts: dict[str, list[int]] = {}
        for t in s.scalars(select(TechProblemTest)).all():
            c = counts.setdefault(t.problem_id, [0, 0])
            c[0 if t.visible else 1] += 1
    out = []
    for row in rows:
        if not include_retired and row.status == "retired":
            continue
        d = problem_dict(row)
        d["visibleTests"], d["hiddenTests"] = counts.get(row.id, [0, 0])
        out.append(d)
    return out


def load_tests(problem_id: str, *, visible: Optional[bool] = None, categories: Optional[Iterable[str]] = None) -> list[TestCase]:
    with db_session() as s:
        stmt = select(TechProblemTest).where(TechProblemTest.problem_id == problem_id).order_by(TechProblemTest.idx)
        rows = s.scalars(stmt).all()
    cats = set(categories) if categories is not None else None
    out = []
    for r in rows:
        if visible is not None and bool(r.visible) != visible:
            continue
        if cats is not None and r.category not in cats:
            continue
        out.append(TestCase(r.idx, r.args, r.expected, bool(r.visible), r.category, float(r.weight)))
    return out


def public_problem(problem: dict[str, Any], language: Optional[str] = None) -> dict[str, Any]:
    """What the candidate may see: no hints, no reference, no hidden tests."""
    visible = load_tests(problem["id"], visible=True) if problem["kind"] == "coding" else []
    return {
        "id": problem["id"],
        "kind": problem["kind"],
        "title": problem["title"],
        "statement": problem["statement"],
        "constraints": problem["constraints"],
        "examples": problem["examples"],
        "functionName": (problem["signature"] or {}).get(language or "python"),
        "params": (problem["signature"] or {}).get("params", []),
        "starterCode": problem["starterCode"],
        "visibleTests": [{"idx": t.idx, "args": t.args, "expected": t.expected} for t in visible],
    }


# ── selection ────────────────────────────────────────────────────────────────
def problems_seen_by_user(user_id: int) -> set[str]:
    from alan.models.alan import AlanInterviewSession

    with db_session() as s:
        rows = s.execute(
            select(AlanTechSection.problem_id)
            .join(AlanInterviewSession, AlanInterviewSession.id == AlanTechSection.session_id)
            .where(AlanInterviewSession.user_id == user_id, AlanTechSection.problem_id.is_not(None))
        ).all()
    return {r[0] for r in rows}


def target_difficulty(section: dict[str, Any], level: str) -> int:
    default, lo, hi, _ = LEVEL_DIFFICULTY.get(level, LEVEL_DIFFICULTY["L4"])
    if isinstance(section.get("difficulty"), int):
        return max(1, min(5, section["difficulty"]))
    if section.get("type") == SECTION_WARMUP:
        return max(1, lo - 1)
    return default


def select_problems(
    section: dict[str, Any],
    level: str,
    *,
    seed: str,
    exclude: set[str],
    difficulty: Optional[int] = None,
    context_text: str = "",
    jd_text: str = "",
) -> list[str]:
    """`context_text` = job description + résumé (lower-cased). Discussion,
    design and behavioral topics are ranked by how well they match it; for
    coding problems it only breaks ties after difficulty and level, so the
    bar stays the same for every candidate."""
    from alan.tech.profile import relevance

    count = int(section.get("count", 1))
    kind = SECTION_KIND.get(section["type"], "coding")
    with db_session() as s:
        rows = s.scalars(select(TechProblem).where(TechProblem.status == "approved", TechProblem.kind == kind)).all()
        pool = [problem_dict(r) for r in rows]
    by_id = {p["id"]: p for p in pool}
    chosen = [pid for pid in section.get("problem_ids", []) if pid in by_id and pid not in exclude][:count]
    if len(chosen) >= count:
        return chosen
    want = difficulty if difficulty is not None else target_difficulty(section, level)
    topics = set(section.get("topics") or [])

    def rank(p: dict[str, Any]) -> tuple:
        tie = hashlib.sha1(f"{seed}:{p['id']}".encode()).hexdigest()
        fit = -relevance(p, context_text, jd_text)
        if kind == "coding":
            return (
                abs(p["difficulty"] - want),
                0 if (not p["levels"] or level in p["levels"]) else 1,
                0 if (not topics or topics & set(p["topics"])) else 1,
                fit,
                p["exposureCount"],
                tie,
            )
        return (
            0 if (not p["levels"] or level in p["levels"]) else 1,
            0 if (not topics or topics & set(p["topics"])) else 1,
            fit,
            p["exposureCount"],
            tie,
        )

    for p in sorted(pool, key=rank):
        if len(chosen) >= count:
            break
        if p["id"] in exclude or p["id"] in chosen:
            continue
        chosen.append(p["id"])
    return chosen


def bump_exposure(problem_ids: Iterable[str]) -> None:
    ids = list(problem_ids)
    if not ids:
        return
    with db_session() as s:
        for row in s.scalars(select(TechProblem).where(TechProblem.id.in_(ids))).all():
            row.exposure_count = (row.exposure_count or 0) + 1
