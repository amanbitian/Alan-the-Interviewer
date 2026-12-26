"""Every fixed number and name of the blueprint interview, in one place.

They come from docs/interview-blueprint-plan.md (sections 6 to 10). Nothing here
reads a file or calls a model, so a rule can be checked by looking at it.
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence, TypeVar

BLUEPRINT_VERSION = 1
RUBRIC_VERSION = "2"

T = TypeVar("T")

# ── names ────────────────────────────────────────────────────────────────────

INPUT_CASES = ("resume", "resume_jd", "role", "jd")
DIFFICULTIES = ("easy", "medium", "hard")
LEVELS = {"junior": "Junior", "mid": "Mid-level", "senior": "Senior"}
MODES = ("practice", "hiring")
# How a practice interview goes. Learn teaches one concept and gives no score, Coach helps and uses the skill map, Real is
# like the real thing: no help, and the skill map is only used to avoid repeats.
INTERVIEW_MODES = ("learn", "coach", "real")
STYLES = ("mentor", "senior", "sceptic", "manager")
DURATIONS = (15, 30, 45, 60, 90)

SECTIONS = {
    "coding": "Coding",
    "design": "System design",
    "case_study": "Case study",
    "projects": "Projects",
    "skills": "Skills",
    "behaviour": "Behaviour",
}
SECTION_HELP = {
    "coding": "Solve a problem in the editor and talk through it.",
    "design": "Design a system out loud, one part at a time.",
    "case_study": "Work through a real problem. Ask for the facts you need.",
    "projects": "Your own past work. Needs a resume.",
    "skills": "The skills the job needs, or the ones on your resume.",
    "behaviour": "Real examples of how you work with people.",
}
# Shortest useful time for each section.
MIN_MINUTES = {"coding": 20, "design": 30, "case_study": 20, "projects": 8, "skills": 8, "behaviour": 8}
# Sections made of spoken questions. The others use their own prepared question.
TALK_SECTIONS = ("projects", "skills", "behaviour")
BANK_SECTIONS = ("coding", "design", "case_study")

ROLES = {
    "software_developer": "Software developer",
    "data_scientist": "Data scientist",
    "business_analyst": "Business analyst",
    "product_analyst": "Product analyst",
    "product_manager": "Product manager",
    "ai_engineer": "AI engineer",
    "ml_engineer": "ML engineer",
    "forward_deployed_engineer": "Forward deployed engineer",
    "data_engineer": "Data engineer",
    "data_analyst": "Data / BI analyst",
    "other": "Other",
}
COMPANIES = {
    "amazon": "Amazon", "google": "Google", "meta": "Meta", "microsoft": "Microsoft", "apple": "Apple",
    "netflix": "Netflix", "openai": "OpenAI", "anthropic": "Anthropic", "palantir": "Palantir", "databricks": "Databricks",
}
GROUPS = {
    "faang": "FAANG and similar", "ai_lab": "AI lab", "tier1": "Tier 1", "tier2": "Tier 2", "tier3": "Tier 3",
    "general": "General",
}
SOURCES = {
    "company": "Company, recent", "random": "Random", "blind75": "Blind 75", "blind150": "Blind 150", "topics": "My topics",
}
CASE_TYPES = {
    "product": "Product", "business": "Business", "data": "Data", "incident": "Engineering incident", "ai": "AI",
    "ml": "Machine learning", "breakdown": "Break down a vague problem", "customer": "Customer conversation",
}
CODING_TOPICS = {
    "arrays": "Arrays", "strings": "Strings", "hashing": "Hashing", "two_pointers": "Two pointers",
    "sliding_window": "Sliding window", "stack_queue": "Stacks and queues", "linked_lists": "Linked lists",
    "trees": "Trees", "graphs": "Graphs", "heaps": "Heaps", "sorting": "Sorting", "binary_search": "Binary search",
    "dynamic_programming": "Dynamic programming", "backtracking": "Backtracking", "greedy": "Greedy",
    "intervals": "Intervals", "data_structure_design": "Design a data structure", "simulation": "Simulation",
    "maths_metrics": "Maths and metrics", "sql": "SQL",
}

# ── what the role changes ────────────────────────────────────────────────────

ENGINEERING_ROLES = frozenset({"software_developer", "ai_engineer", "ml_engineer", "forward_deployed_engineer", "data_engineer"})
# These jobs have no coding round, so coding and design are left out unless the person switches them on.
NO_CODE_ROLES = frozenset({"product_manager", "other"})

ALGORITHM_TOPICS = tuple(t for t in CODING_TOPICS if t != "sql")
PRACTICAL_TOPICS = ("strings", "hashing", "arrays", "simulation", "data_structure_design", "sorting", "intervals", "stack_queue")
ROLE_CODING_TOPICS: dict[str, tuple[str, ...]] = {
    "software_developer": ALGORITHM_TOPICS,
    "data_scientist": ("sql", "arrays", "strings", "hashing", "sorting", "maths_metrics"),
    "business_analyst": ("sql",),
    "product_analyst": ("sql",),
    "product_manager": (),
    "ai_engineer": PRACTICAL_TOPICS,
    "ml_engineer": ALGORITHM_TOPICS,
    "forward_deployed_engineer": PRACTICAL_TOPICS + ("sql",),
    "data_engineer": ("sql",) + PRACTICAL_TOPICS,
    "data_analyst": ("sql",),
    "other": (),
}
# A company round can ask for one kind of coding. A kind not listed here changes nothing.
KIND_CODING_TOPICS = {"sql": ("sql",), "practical": PRACTICAL_TOPICS, "algorithms": ALGORITHM_TOPICS}

# At least three for each job, so that five interviews in a row never repeat a story.
ROLE_CASE_TYPES: dict[str, tuple[str, ...]] = {
    "software_developer": ("incident", "breakdown", "data"),
    "data_scientist": ("data", "ml", "product"),
    "business_analyst": ("business", "breakdown", "data"),
    "product_analyst": ("product", "data", "business"),
    "product_manager": ("product", "business", "data"),
    "ai_engineer": ("ai", "ml", "incident"),
    "ml_engineer": ("ml", "ai", "data"),
    "forward_deployed_engineer": ("breakdown", "customer", "incident"),
    "data_engineer": ("data", "incident", "breakdown"),
    "data_analyst": ("data", "business", "product"),
    "other": ("business", "breakdown", "customer"),
}
# The company packs call the vague-problem round "decomposition".
KIND_CASE_TYPES = {"decomposition": "breakdown", **{key: key for key in CASE_TYPES}}
# Design rounds for AI and ML jobs start from this page of System design practice.
KIND_DESIGN_TOPIC = {"llm": "design-ml", "ml": "design-ml"}
ROLE_DESIGN_TOPIC = {"ai_engineer": "design-ml", "ml_engineer": "design-ml"}

USUAL_SECTIONS: dict[str, tuple[str, ...]] = {
    "software_developer": ("coding", "design", "behaviour"),
    "data_scientist": ("coding", "skills", "case_study", "behaviour"),
    "business_analyst": ("coding", "case_study", "projects", "behaviour"),
    "product_analyst": ("coding", "case_study", "skills", "behaviour"),
    "product_manager": ("case_study", "behaviour"),
    "ai_engineer": ("coding", "design", "projects", "behaviour"),
    "ml_engineer": ("coding", "design", "skills", "behaviour"),
    "forward_deployed_engineer": ("coding", "case_study", "projects", "behaviour"),
    "data_engineer": ("coding", "design", "projects", "behaviour"),
    "data_analyst": ("coding", "case_study", "projects", "behaviour"),
    "other": ("skills", "projects"),
}
# group → (engineering jobs, other jobs). The plan has no row for AI labs: theirs follows the OpenAI and Anthropic packs.
GROUP_SECTIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "faang": (("behaviour", "coding", "design"), ("behaviour", "case_study", "skills")),
    "ai_lab": (("coding", "design", "projects", "behaviour"), ("case_study", "skills", "behaviour")),
    "tier1": (("coding", "design", "behaviour"), ("case_study", "skills", "behaviour")),
    "tier2": (("coding", "projects", "case_study"), ("projects", "case_study")),
    "tier3": (("skills", "projects"), ("skills", "projects")),
    "general": (("skills", "projects"), ("skills", "projects")),
}
GROUP_STYLE = {
    "faang": "Structured and polite. Asks how you got there, and wants numbers and your own part.",
    "ai_lab": "Practical work over puzzles. Clear reasoning, clean code and honest limits.",
    "tier1": "Focused and quick. Expects depth in the main skills of the job.",
    "tier2": "Friendly and practical. Mostly about work you have really done.",
    "tier3": "Relaxed. Checks that you know the main skills and can do the daily work.",
    "general": "Friendly and clear. One question at a time, with short follow-ups.",
}
# Amazon asks about its principles in every round, so behaviour is kept when only some sections fit.
VALUES_EVERY_ROUND = frozenset({"amazon"})

# Skills to ask about when there is a role but no resume, job description or topic.
ROLE_SKILLS: dict[str, tuple[str, ...]] = {
    "software_developer": (
        "API design", "Databases and indexes", "Testing", "Debugging", "Caching", "Concurrency", "Code review",
        "Deployment and rollback", "Monitoring", "Security basics"),
    "data_scientist": (
        "Statistics", "Experiment design", "Feature engineering", "Model evaluation", "Data cleaning", "Python",
        "Causal inference", "Explaining results", "Forecasting", "Sampling and bias"),
    "business_analyst": (
        "Requirements gathering", "SQL", "Dashboards and reporting", "Stakeholder management", "Process mapping",
        "Data quality", "Excel modelling", "KPI design", "Root cause analysis", "Writing recommendations"),
    "product_analyst": (
        "Product metrics", "Experiment design", "SQL", "Funnel analysis", "Retention and cohorts", "Dashboards and reporting",
        "Event tracking", "User segmentation", "Explaining results", "Data quality"),
    "product_manager": (
        "User research", "Prioritisation", "Product metrics", "Roadmap planning", "Stakeholder management", "Writing requirements",
        "Launch planning", "Pricing", "Experiment design", "Competitor analysis"),
    "ai_engineer": (
        "Retrieval augmented generation", "LLM evaluation", "Prompt design", "Agents and tools", "Embeddings and search",
        "Fine-tuning", "LLM cost and latency", "Guardrails and safety", "Python", "Monitoring"),
    "ml_engineer": (
        "Model evaluation", "Feature pipelines", "Model serving", "Drift monitoring", "Training pipelines", "Overfitting",
        "Data labelling", "Recommendation systems", "Python", "Experiment tracking"),
    "forward_deployed_engineer": (
        "Customer discovery", "System integration", "Data pipelines", "SQL", "Scoping a pilot", "Debugging", "API design",
        "Explaining technical ideas", "Deployment and rollback", "Handling difficult customers"),
    "data_engineer": (
        "Data pipelines", "SQL", "Data modelling", "Data quality", "Batch and streaming", "Handling late and repeated data", "Python",
        "Databases and indexes", "Monitoring", "Data warehouse cost"),
    "data_analyst": (
        "SQL", "Dashboards and reporting", "Data cleaning", "KPI design", "Explaining results", "Data modelling for reports", "Excel modelling",
        "Finding the cause of a change", "Data quality", "Working out what people need"),
    "other": (
        "Planning your work", "Solving a hard problem", "Working with other teams", "Communication", "Learning a new skill",
        "Handling deadlines", "Quality of your work", "Making decisions", "Handling feedback", "Improving a process"),
}

# ── time and counts ──────────────────────────────────────────────────────────


def reserved_minutes(duration: int) -> int:
    """Two minutes to open. From 30 minutes, also two or three for the candidate's own questions."""
    return 2 + (0 if duration < 30 else 2 if duration < 60 else 3)


# Talking minutes → (skills to test, main questions at least and at most, reserve questions). This is the plan's
# table: 15, 30, 45, 60 and 90 minutes without the reserved minutes. The first row is one 8-minute section beside
# a coding or design round.
ASK_TABLE = (
    (8, 2, 2, 2, 1),
    (13, 2, 3, 4, 2),
    (26, 4, 5, 7, 3),
    (40, 5, 7, 10, 4),
    (55, 6, 9, 12, 5),
    (85, 8, 12, 16, 6),
)


def ask_counts(minutes: float, difficulty: str = "medium") -> dict[str, int]:
    """How much to ask in this many minutes of talking. Hard questions have more follow-ups, so there are fewer of them."""
    if minutes <= 0:
        return {"skills": 0, "main": 0, "reserve": 0}
    rows = ASK_TABLE
    low = max((r for r in rows if r[0] <= minutes), default=rows[0])
    high = min((r for r in rows if r[0] >= minutes), default=rows[-1])
    part = (minutes - low[0]) / (high[0] - low[0]) if high[0] > low[0] else 0.0
    skills, least, most, reserve = (low[i] + part * (high[i] - low[i]) for i in range(1, 5))
    main = {"easy": most, "medium": (least + most) / 2, "hard": least}.get(difficulty, (least + most) / 2)
    return {"skills": round(skills), "main": round(main), "reserve": round(reserve)}


# Shares of the project and skill questions for the four cases (plan section 9).
SHARES: dict[str, dict[str, int]] = {
    "resume": {"project": 60, "skill": 25, "claim": 15},
    "resume_jd": {"both": 50, "missing": 30, "claim": 20},
    "role": {"topic": 100},
    "jd": {"must": 70, "duty": 30},
}
# Which of those kinds each section asks about.
SECTION_KINDS = {"projects": ("project", "claim"), "skills": ("skill", "both", "missing", "topic", "must", "duty")}

POINTS = {"easy": 2, "medium": 3, "hard": 4}
MAX_FOLLOWUPS = {"easy": 1, "medium": 2, "hard": 3}
MAX_QUESTION_WORDS = 60
MAX_REQUIREMENTS = 35

# ── scoring ──────────────────────────────────────────────────────────────────

PASS_MARK = 3.5
BORDERLINE_MARK = 3.1
HINT_COST = 0.25
EXPLANATION_COST = 0.75
MAX_HELP_COST = 1.5
LEVEL_NEEDED = {"junior": "easy", "mid": "medium", "senior": "hard"}

PARTS = {
    "job": "Job skills", "problem": "Problem solving", "experience": "Real experience and ownership",
    "communication": "Communication",
}
PART_WEIGHTS = {"job": 40, "problem": 25, "experience": 20, "communication": 15}
COMPANY_PART_WEIGHTS = {"amazon": {"job": 35, "problem": 25, "experience": 30, "communication": 10}}

# section → what is scored: key, label, share of the section in %, and the part of the result it counts for.
RUBRIC: dict[str, tuple[dict, ...]] = {
    section: tuple({"key": k, "label": label, "share": share, "part": part} for k, label, share, part in items)
    for section, items in {
        "coding": (
            ("problem_solving", "Problem solving", 35, "problem"), ("code", "Code", 25, "job"), ("testing", "Testing", 15, "job"),
            ("communication", "Communication", 15, "communication"), ("speed", "Speed and memory", 10, "job")),
        "design": (
            ("architecture", "Architecture", 30, "job"), ("requirements", "Requirements", 20, "problem"), ("depth", "Depth", 20, "job"),
            ("trade_offs", "Trade-offs", 20, "problem"), ("communication", "Communication", 10, "communication")),
        "case_study": (
            ("approach", "Approach", 30, "problem"), ("understanding", "Understanding the problem", 20, "problem"),
            ("numbers", "Numbers and facts", 20, "problem"), ("judgement", "Judgement", 20, "problem"),
            ("communication", "Communication", 10, "communication")),
        "projects": (
            ("depth", "Depth", 35, "job"), ("own_work", "Own work", 30, "experience"), ("trade_offs", "Trade-offs", 20, "problem"),
            ("communication", "Communication", 15, "communication")),
        "skills": (
            ("knowledge", "Knowledge", 35, "job"), ("real_use", "Real use", 30, "experience"), ("trade_offs", "Trade-offs", 20, "problem"),
            ("communication", "Communication", 15, "communication")),
        "behaviour": (
            ("own_actions", "Own actions", 30, "experience"), ("result", "Result", 25, "experience"),
            ("working_with_others", "Working with others", 20, "experience"), ("learning", "Learning", 15, "problem"),
            ("communication", "Communication", 10, "communication")),
    }.items()
}
# What a weak, good and excellent answer looks like (plan section 10).
EXAMPLES = {
    "coding": ("No working approach, even with hints.", "Works on the main cases with a small hint.",
               "Finds the best approach alone, tests it and handles edge cases."),
    "design": ("Names boxes and gives no reasons.", "Fits the needs, with one part explained well.",
               "Covers several parts in depth, with failures and numbers."),
    "case_study": ("Jumps to an answer.", "Asks key questions, takes clear steps and makes a sensible decision.",
                   "Finds the real problem, checks the numbers and adapts to the change."),
    "projects": ("Says we did it, and never names an own part.", "Shows clear own work and gives one reason for it.",
                 "Shows own decisions, a measured result and what they would change."),
    "skills": ("Uses textbook words, or is wrong.", "Is correct and gives one real use.",
               "Is correct, and says where the limits are and when not to use it."),
    "behaviour": ("Talks in general, with no example.", "Gives a real example with own actions.",
                  "Gives own actions, a measured result and a lesson used later."),
}

# The same for every single thing to score: weak (1 to 2), good (3 to 4), excellent (5). Same order as RUBRIC.
ROWS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "coding": (
        ("No plan that works.", "Finds a working way with a small hint.", "Finds the best way alone and says why."),
        ("Does not run, or fails the tests.", "Main cases work, readable.", "All hidden tests pass, clean."),
        ("Does not test.", "Tries normal cases.", "Tries the edges before being asked."),
        ("Silent or unclear.", "Explains the steps.", "Explains choices while working."),
        ("Does not know them.", "Names them correctly.", "Compares two ways.")),
    "design": (
        ("Names boxes.", "The parts fit the needs.", "A clear path of the data, with no weak spot left out."),
        ("Starts at once, without needs.", "Asks about users and size.", "Also says what is not needed."),
        ("Stays on the surface.", "Explains one part well.", "Several parts, with failures."),
        ("One way only.", "Gives a reason.", "Compares ways with numbers."),
        ("Jumps around.", "Clear order.", "Leads the talk and checks with Buddy.")),
    "case_study": (
        ("Jumps to an answer.", "Clear steps.", "Tests the most likely cause first."),
        ("Solves another problem.", "Asks the key questions.", "Finds the real problem behind the words."),
        ("Ignores or invents them.", "Uses them correctly.", "Notices what does not fit."),
        ("No decision.", "A sensible decision.", "A decision with its risk and a way back."),
        ("Hard to follow.", "Clear.", "Clear for someone who is not an expert too.")),
    "projects": (
        ("Only buzzwords.", "Explains how it worked.", "Explains why, and where it breaks."),
        ("Only says we.", "Names the own part.", "Names own decisions."),
        ("No other option.", "One reason.", "Says what they would change today."),
        ("Unclear.", "A clear story.", "Short, with the result first.")),
    "skills": (
        ("Wrong, or a textbook line.", "Correct.", "Correct, with the limits."),
        ("None.", "One real or realistic use.", "Steps, checks, or what goes wrong."),
        ("None.", "Says when it fits, or why this way.", "Says when not to use it, or what it costs."),
        ("Unclear.", "Clear.", "Simple words for a hard idea.")),
    "behaviour": (
        ("General talk.", "A real example with own actions.", "An own decision under pressure."),
        ("None.", "A clear result.", "A measured result."),
        ("Blames others.", "Listens and agrees on a way.", "Changes someone's mind, or their own."),
        ("None.", "Names a lesson.", "Used the lesson later."),
        ("Rambling.", "Clear order.", "Short and complete.")),
}


# What a question is about when the candidate said that it does not fit their past: what they did instead.
CORRECTED_POINTS = {
    "projects": (("Says what they did themselves, in concrete steps", "What did you do there yourself?"),
                 ("Gives a reason for doing it that way", "Why did you do it that way?")),
    "skills": (("Gives a real example from their own work, in concrete steps", "Where did you do that yourself?"),
               ("Gives a reason for doing it that way", "Why did you do it that way?")),
}


# ── helpers ──────────────────────────────────────────────────────────────────


def no_help(setup: dict) -> bool:
    """No hints and explanations: a hiring round, or a practice interview in Real mode."""
    return setup.get("mode") == "hiring" or setup.get("interviewMode") == "real"


def fitted(stage: dict, corrected: bool) -> dict:
    """The question with points that still make sense after the candidate corrected it. Nobody loses points for the honest answer that a
    colleague did it."""
    points = CORRECTED_POINTS.get(stage["section"]) if corrected else None
    return {**stage, "points": [{"point": point, "probe": probe} for point, probe in points], "corrected": True} if points else stage


def asked_points(stage: dict, asked: Optional[Iterable[int]]) -> dict:
    """Without the points that neither the question nor Buddy asked for. `asked` = points Buddy asked about or heard, None when not known."""
    if asked is None or not any(point.get("extra") for point in stage.get("points") or []):
        return stage
    numbers = set(asked)
    return {**stage, "points": [p for n, p in enumerate(stage["points"], 1) if not p.get("extra") or n in numbers]}


def is_coding_role(role: str | None) -> bool:
    return role in ROLES and role not in NO_CODE_ROLES


def examples(section: str) -> dict[str, str]:
    return dict(zip(("weak", "good", "excellent"), EXAMPLES[section]))


def split(total: int, weights: Sequence[float]) -> list[int]:
    """Share out `total` whole units by weight, with nothing lost to rounding."""
    whole = sum(weights)
    if not weights or whole <= 0:
        return [0] * len(weights)
    exact = [total * w / whole for w in weights]
    result = [int(x) for x in exact]
    order = sorted(range(len(weights)), key=lambda i: (result[i] - exact[i], i))
    for i in order[: total - sum(result)]:
        result[i] += 1
    return result


def join_words(items: Iterable[str]) -> str:
    names = list(items)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + (" and " + names[-1] if names else "")
