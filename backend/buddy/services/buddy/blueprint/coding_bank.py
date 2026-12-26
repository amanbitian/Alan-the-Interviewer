"""The coding questions of a blueprint interview. Pure code, no model.

Sources: the interview bank (74 problems), the Blind 75 / 150 (bank/blind.json) and the SQL interview questions.
Some problems of the first bank are the same task as a Blind one; those are left out here, so a person never gets
one task twice and the counts are honest. `get` still finds every problem.

The company list (data/company_questions) is not in git: titles and dates only. Without it the company source uses
the company tags of the Practice section, and any question when a company has no tags. `company_basis` says which.
"""
from __future__ import annotations

import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Optional

from buddy.services.buddy.blueprint import rules
from buddy.tech.bank.ai_coding import AI_CODING_PROBLEMS
from buddy.tech.bank.blind import BLIND_PROBLEMS
from buddy.tech.bank.coding import CODING_PROBLEMS
from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS
from buddy.tech.bank.sql_coding import SQL_CODING_PROBLEMS
from buddy.tech.bank.sql_interview import SQL_INTERVIEW_PROBLEMS
from buddy.tech.bank.topic_coding import TOPIC_CODING_PROBLEMS
from buddy.tech.constants import problem_coding_topics

Stage = dict[str, Any]
Problem = dict[str, Any]
Row = tuple[Problem, str, tuple[str, ...]]
COMPANY_LIST = Path(__file__).resolve().parents[5] / "data" / "company_questions" / "company_questions.json"
WINDOWS = ("30d", "3m", "6m", "older")   # asked within the last 30 days, 3 months, 6 months, or before that
_LEVEL = {1: "easy", 2: "easy", 3: "medium", 4: "hard", 5: "hard"}
# The bank's own topic names where they differ from the ones on the start screen.
_TOPIC = {"linked_list": "linked_lists", "heap": "heaps", "design": "data_structure_design", "math": "maths_metrics"}
# Problems written for a kind of job come up more often for it. Roles not listed here have no preference.
_FAMILIES = {"data_scientist": {"data", "ml"}, "ai_engineer": {"ml", "backend"}, "ml_engineer": {"ml", "data"},
             "forward_deployed_engineer": {"backend", "data"}, "data_engineer": {"data", "backend"}}
# Problem of the first bank → the Blind walkthrough with the same task.
TWINS = {
    "valid_brackets": "valid-parentheses", "pair_sum": "two-sum", "merge_intervals": "merge-intervals",
    "longest_unique_substring": "longest-substring-without-repeating-characters", "top_k_frequent": "top-k-frequent-elements",
    "count_islands": "number-of-islands", "meeting_rooms": "meeting-rooms-ii", "lru_cache": "lru-cache", "course_order": "course-schedule",
    "sliding_window_max": "sliding-window-maximum", "word_ladder": "word-ladder", "min_cost_stairs": "min-cost-climbing-stairs",
    "fewest_coins": "coin-change", "longest_increasing_subsequence": "longest-increasing-subsequence", "edit_distance": "edit-distance",
    "all_subsets": "subsets", "combination_sum": "combination-sum", "word_search": "word-search", "n_queens_count": "n-queens",
    "tree_max_depth": "maximum-depth-of-binary-tree", "tree_level_order": "binary-tree-level-order-traversal", "can_reach_end": "jump-game",
    "min_interval_removals": "non-overlapping-intervals", "three_sum_zero": "3sum", "trapped_rain_water": "trapping-rain-water",
}
# What the other problems of the first bank are about, in words that can be spoken.
GISTS = {
    "vwap": "you get trades with a price and a size, and need the average price weighted by size",
    "max_drawdown": "you get the value of a portfolio over time and need its largest fall from a high point",
    "match_orders": "you get buy and sell orders one by one and need to match them like a stock exchange does",
    "debounce_times": "you get the times of some events and need to know when a delayed handler really runs",
    "parse_query": "you need to read the query part of a web address and turn it into keys and values",
    "edit_text_history": "you need to run typing, undo and redo steps like a text editor and give the final text",
    "visible_range": "a long list shows only a part on the screen, and you need to find which rows are visible",
    "worst_endpoint": "you get request logs and need the address with the worst share of errors",
    "sliding_rate_limit": "you need to decide for each request whether a client has sent too many in a short time",
    "idempotent_payments": "payment requests can arrive twice, and you must make sure that nobody pays twice",
    "token_bucket": "you need to decide which requests to let through with a bucket of tokens that fills up over time",
    "ring_owners": "servers and keys sit on a ring, and you need to find which server is responsible for each key",
    "critical_path": "tasks depend on each other, and you need the shortest time in which all of them can be finished",
    "daily_totals": "you get a list of sales and need the total for each day",
    "count_sessions": "you get the times of user actions and need to count how many separate visits each user made",
    "validate_rows": "you get the rows of an uploaded file and need to report which ones are wrong and why",
    "funnel_counts": "users go through several steps in order, and you need to count how many reach each step",
    "mean_recall_at_k": "you get search results and the correct answers, and need to measure how many of them were found near the top",
    "best_f1_threshold": "you get the scores of a classifier and need the cut that gives the best balance of precision and recall",
    "dynamic_batches": "requests for a model arrive over time, and you need to group them into batches without making anyone wait too long",
    "max_profit_k_trades": "you get daily prices and need the best profit when you may trade only a limited number of times",
    "lowest_common_ancestor": "you get a tree and two of its values, and need the lowest node that is above both",
    "first_position": "you get a sorted list with repeated numbers and need the first place where a value appears",
    "min_ship_capacity": "packages must leave in order within a few days, and you need the smallest truck that can do it",
    "sql_top_customers": "you get a table of orders and need the customers who bring in the most money",
    "sql_monthly_active_users": "you get a table of events and need how many different users were active in each month",
    "sql_conversion_by_channel": "you get sign-ups and purchases and need the share of buyers for each channel",
    "sql_second_salary_by_dept": "you get a table of employees and need the second highest salary in each department",
    "sql_seven_day_retention": "you get users and their events and need to know how many come back after a week",
}
_OPENINGS = ("Here is a coding problem: {}.", "Let's write some code. In this problem, {}.", "Please solve this problem in the editor. In short, {}.")
_CLOSINGS = ("Read the full text in the editor, then tell me your first idea.", "The details are in the editor. Tell me how you would start.",
             "Take a moment to read it in the editor, and share your plan before you code.")


# ── the pool ─────────────────────────────────────────────────────────────────
def _all() -> list[Problem]:
    return [*BLIND_PROBLEMS, *CODING_PROBLEMS, *ROLE_CODING_PROBLEMS, *TOPIC_CODING_PROBLEMS, *SQL_CODING_PROBLEMS, *SQL_INTERVIEW_PROBLEMS,
            *AI_CODING_PROBLEMS]


@lru_cache(maxsize=1)
def _by_id() -> dict[str, Problem]:
    return {p["id"]: p for p in _all()}


def get(problem_id: str) -> Optional[Problem]:
    return _by_id().get(problem_id)


def _topics(problem: Problem) -> tuple[str, ...]:
    """Topics as the start screen names them, the main one first. A SQL question is only SQL: its other tags
    ("aggregation") would put it into an algorithm interview."""
    if "sql" in problem["topics"]:
        return ("sql",)
    return tuple(dict.fromkeys(_TOPIC.get(t, t) for tag in problem["topics"] for t in sorted(problem_coding_topics([tag]))))


@lru_cache(maxsize=1)
def _pool() -> tuple[Row, ...]:
    """(problem, difficulty, topics) of every problem that can be picked."""
    ids = _by_id()
    return tuple((p, _LEVEL[p["difficulty"]], _topics(p)) for p in ids.values() if f"blind:{TWINS.get(p['id'])}" not in ids)


@lru_cache(maxsize=1)
def _company_list() -> Optional[dict[str, dict[str, str]]]:
    """company → {walkthrough: when it was last asked}. None = the list is not on this computer."""
    try:
        raw = json.loads(COMPANY_LIST.read_text("utf8"))
        guides = {slug: p["guide"] for slug, p in raw["problems"].items() if p.get("guide")}
        return {name: {guides[slug]: row[0] for slug, row in rows.items() if slug in guides} for name, rows in raw["companies"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _tagged(company: str) -> dict[str, str]:
    return {p["extra"]["guide"]: "older" for p in BLIND_PROBLEMS if company in p["extra"]["companies"]}


def company_basis(company: str) -> str:
    """Where the company questions come from: `recent` (dated list), `tags` (Practice section) or `random`."""
    if _company_list() is not None:
        return "recent"
    return "tags" if _tagged(company) else "random"


def _asked(company: Optional[str]) -> Optional[dict[str, str]]:
    """walkthrough → window for one company. None = nothing is known, so any question may be used."""
    listed = _company_list()
    if listed is not None:
        return listed.get(company or "", {})
    return _tagged(company or "") or None


def _in_source(source: str, company: Optional[str]) -> list[Row]:
    """`blind150` holds the Blind 75 too. `random` and `topics` are the whole pool."""
    if source in ("blind75", "blind150"):
        return [row for row in _pool() if row[0].get("extra", {}).get("blind", 999) <= int(source[5:])]
    if source == "company" and (asked := _asked(company)) is not None:
        return [row for row in _pool() if row[0].get("extra", {}).get("guide") in asked]
    return list(_pool())


def counts(source: str = "random", company: Optional[str] = None) -> dict[str, dict[str, int]]:
    """A problem counts under each of its topics."""
    table = {topic: dict.fromkeys(rules.DIFFICULTIES, 0) for topic in rules.CODING_TOPICS}
    for _, difficulty, topics in _in_source(source, company):
        for topic in topics:
            table[topic][difficulty] += 1
    return table


# ── the question ─────────────────────────────────────────────────────────────
def pick(rng: random.Random, difficulty: str, *, topics: Collection[str] = (), source: str = "random", company: Optional[str] = None,
         role: Optional[str] = None, exclude: Collection[str] = frozenset(), minutes: int = 30) -> Optional[Stage]:
    """One problem as a stage, or None when nothing fits. Another difficulty is never used instead."""
    used = set(exclude) | {f"blind:{TWINS[ref]}" for ref in exclude if ref in TWINS}
    rows = [row for row in _in_source(source, company) if row[1] == difficulty and row[0]["id"] not in used]
    # Without chosen topics the job decides, so SQL comes up only for jobs that use it.
    wanted = set(topics or rules.ROLE_CODING_TOPICS.get(role or "") or rules.ALGORITHM_TOPICS)
    rows = [row for row in rows if wanted & set(row[2])]
    if source == "company" and (asked := _asked(company)) is not None:
        newest = min((WINDOWS.index(asked[row[0]["extra"]["guide"]]) for row in rows), default=0)
        rows = [row for row in rows if WINDOWS.index(asked[row[0]["extra"]["guide"]]) == newest]
    rows = [row for row in rows if row[0]["expected_minutes"] <= minutes + 10] or rows
    if not rows:
        return None
    families = _FAMILIES.get(role or "", set())
    problem, _, own = rng.choices(rows, [4 if families & set(row[0].get("roles", [])) else 1 for row in rows])[0]
    topic = next(t for t in own if t in wanted)
    return _stage(rng, problem, difficulty, rules.CODING_TOPICS[topic], minutes)


def _points(p: Problem, difficulty: str) -> list[dict[str, str]]:
    if "points" in p.get("extra", {}):
        return [dict(point) for point in p["extra"]["points"]]
    best = p["reference_solution"]
    points = [
        {"point": f"Finds a working approach. {best['approach']}", "probe": "Why does this approach work here?"},
        {"point": f"Avoids the usual mistakes: {'; '.join(p['pitfalls'])}.", "probe": "Which special cases would you test first?"},
        {"point": f"Explains the cost: {best['complexity']}", "probe": "How does it behave when the data gets very large?"},
        {"point": "Compares the solution with a simpler one and says when each is good enough.",
         "probe": "What is the simplest solution you can think of, and where does it break down?"},
    ]
    return points[:rules.POINTS[difficulty]]


def _stage(rng: random.Random, p: Problem, difficulty: str, skill: str, minutes: int) -> Stage:
    best, points, extra = p["reference_solution"], _points(p, difficulty), p.get("extra", {})
    gist = extra.get("gist") or GISTS.get(p["id"]) or f"the task is called {re.sub(r'[^A-Za-z0-9 ,-]', '', p['title'])}"
    simple = extra.get("bruteForce", {}).get("approach", "A direct solution that checks everything.")
    notes = [f"Best approach: {best['approach']} Cost: {best['complexity']}.", f"Simple approach: {simple}",
             *(f"Hint {i}: {hint}" for i, hint in enumerate(p["hint_ladder"][:3], 1)), f"Full explanation: {p['hint_ladder'][3]}",
             *(f"Follow-up when the code works: {f['spoken']} Good answer: {f['expectedAnswer']}" for f in p["follow_ups"])]
    return {
        "id": p["id"], "group": p["id"], "part": "", "section": "coding", "difficulty": difficulty, "minutes": minutes, "skill": skill,
        "mustHave": False, "question": f"{rng.choice(_OPENINGS).format(gist)} {rng.choice(_CLOSINGS)}", "points": points,
        "examples": {
            "weak": f"Has only the simple idea, or code that fails some tests. {simple}",
            "good": f"Reaches the best approach and the tests pass. {best['approach']}",
            "excellent": f"Does it without help, tests special cases first and explains the cost: {best['complexity']}. {points[1]['point']}",
        },
        "facts": [{"ask": c["q"], "answer": c["a"]} for c in p["clarifications"]], "notes": "\n".join(notes),
        "maxFollowups": rules.MAX_FOLLOWUPS[difficulty], "source": {"type": "bank", "ref": p["id"]}, "payload": {"problemId": p["id"]},
    }
