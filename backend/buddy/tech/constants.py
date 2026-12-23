"""Buddy Tech vocabulary: track id, levels, sections, phases, rubric, bar table.

Everything a decision depends on lives here as data so the policy engine and
the aggregator stay pure functions of (state, constants) and can be unit
tested without an LLM.
"""
from __future__ import annotations

from typing import Any

# `alan_interview_sessions.interview_type` for a technical interview.
BUDDY_TECH_INTERVIEW_TYPE = "technical_interview"

# Prompts that must be ACTIVE (global or per challenge) for the track to switch
# on — the same two-gate rule as the domain track. The optional prompts
# (tech_observer, tech_hint, m5_tech_feedback) fall back to code when absent.
REQUIRED_TECH_PROMPT_KEYS = ("m1_tech", "m4_tech", "m5_tech")
OPTIONAL_TECH_PROMPT_KEYS = ("tech_observer", "tech_hint", "m5_tech_feedback")
ALL_TECH_PROMPT_KEYS = REQUIRED_TECH_PROMPT_KEYS + OPTIONAL_TECH_PROMPT_KEYS

LEVELS = ("L3", "L4", "L5", "L6")
LEVEL_LABELS = {"L3": "Entry (SDE1)", "L4": "Mid (SDE2)", "L5": "Senior", "L6": "Staff"}

# target level -> (default difficulty, min, max, max follow-up escalation)
LEVEL_DIFFICULTY: dict[str, tuple[int, int, int, int]] = {
    "L3": (2, 1, 3, 1),
    "L4": (3, 2, 4, 2),
    "L5": (4, 3, 5, 3),
    "L6": (4, 4, 5, 3),
}

# Local addition: role families for choosing a coding problem that fits the job
# (profile.infer_role_families; problem `roles`).
ROLE_FAMILIES = ("backend", "frontend", "platform", "data", "ml", "quant", "analyst")

# Local addition: coding topics a hiring team can ask for (challenge
# `technical_interview.coding_topics`, or per candidate on the Assignments page).
# Each maps the bank's own finer topic tags onto one choice. None chosen = the
# standard selection.
CODING_TOPICS: dict[str, dict] = {
    "arrays": {"label": "Arrays", "tags": ["arrays", "prefix_sums", "matrix"]},
    "sql": {"label": "SQL", "tags": ["sql"]},
    "strings": {"label": "Strings", "tags": ["strings", "parsing"]},
    "hashing": {"label": "Hashing", "tags": ["hashing"]},
    "two_pointers": {"label": "Two pointers", "tags": ["two_pointers"]},
    "sliding_window": {"label": "Sliding window", "tags": ["sliding_window"]},
    "stack_queue": {"label": "Stack & queue", "tags": ["stack", "queue", "deque", "monotonic_queue"]},
    "linked_list": {"label": "Linked lists", "tags": ["linked_list"]},
    "trees": {"label": "Trees", "tags": ["trees", "binary_tree", "bst"]},
    "graphs": {"label": "Graphs (BFS/DFS)", "tags": ["graphs", "bfs", "dfs", "topological_sort", "cycle_detection"]},
    "heap": {"label": "Heaps & priority queues", "tags": ["heap", "priority_queue"]},
    "sorting": {"label": "Sorting", "tags": ["sorting", "bucket_sort", "sweep_line"]},
    "binary_search": {"label": "Binary search", "tags": ["binary_search"]},
    "dynamic_programming": {"label": "Dynamic programming", "tags": ["dynamic_programming"]},
    "backtracking": {"label": "Backtracking", "tags": ["backtracking"]},
    "greedy": {"label": "Greedy", "tags": ["greedy"]},
    "intervals": {"label": "Intervals", "tags": ["intervals"]},
    "design": {"label": "Data-structure design", "tags": ["design"]},
    "simulation": {"label": "Simulation & state", "tags": ["simulation", "state", "state_machine", "timers",
                                                         "scheduling", "rate_limiting"]},
    "math": {"label": "Maths & metrics", "tags": ["math", "metrics", "aggregation", "running_max"]},
}
_TOPIC_ALIASES = {"dp": "dynamic_programming", "dynamic programming": "dynamic_programming",
                  "back tracking": "backtracking", "array": "arrays", "string": "strings", "tree": "trees",
                  "graph": "graphs", "stack": "stack_queue", "queue": "stack_queue", "linked list": "linked_list",
                  "binary search": "binary_search", "two pointers": "two_pointers", "sliding window": "sliding_window",
                  "heaps": "heap", "maths": "math"}


def normalize_coding_topics(raw) -> list[str]:
    """Any list of topic names (ids, labels or common spellings) → canonical ids, in order, unique."""
    values = [raw] if isinstance(raw, str) else raw if isinstance(raw, (list, tuple)) else []
    out: list[str] = []
    labels = {v["label"].lower(): k for k, v in CODING_TOPICS.items()}
    for v in values:
        key = str(v).strip().lower()
        topic = key.replace("-", "_").replace(" ", "_") if key.replace("-", "_").replace(" ", "_") in CODING_TOPICS \
            else _TOPIC_ALIASES.get(key) or labels.get(key)
        if topic and topic not in out:
            out.append(topic)
    return out


def problem_coding_topics(problem_topics) -> set[str]:
    """The catalogue topics a problem's own tags fall under."""
    tags = set(problem_topics or [])
    return {k for k, v in CODING_TOPICS.items() if tags & set(v["tags"])}

LANGUAGES = ("python", "javascript", "sql")   # sql: SQL problems only (problem_bank.problem_languages)
LANGUAGE_LABELS = {"python": "Python", "javascript": "JavaScript"}

# ── sections ─────────────────────────────────────────────────────────────────
SECTION_INTRO = "intro"
SECTION_WARMUP = "warmup"
SECTION_CODING = "coding"
SECTION_DESIGN = "design"
SECTION_BEHAVIORAL = "behavioral"
# Verbal technical screen: concepts, practical experience, debugging — no editor.
SECTION_DISCUSSION = "tech_discussion"
# Résumé-anchored: depth on one piece of the candidate's own work (built in code).
SECTION_DEEP_DIVE = "experience_deep_dive"
SECTION_QUESTIONS = "candidate_questions"
SECTION_CLOSE = "close"
SECTION_KINDS = (
    SECTION_INTRO,
    SECTION_WARMUP,
    SECTION_CODING,
    SECTION_DESIGN,
    SECTION_BEHAVIORAL,
    SECTION_DISCUSSION,
    SECTION_DEEP_DIVE,
    SECTION_QUESTIONS,
    SECTION_CLOSE,
)
# Sections that hold a problem (from the bank, or built inline for a deep dive).
PROBLEM_SECTIONS = (SECTION_WARMUP, SECTION_CODING, SECTION_DESIGN, SECTION_BEHAVIORAL, SECTION_DISCUSSION, SECTION_DEEP_DIVE)
# Sections with a shared editor.
CODE_SECTIONS = (SECTION_WARMUP, SECTION_CODING)

FORMAT_PRESETS: dict[str, list[dict[str, Any]]] = {
    "coding": [
        {"type": SECTION_INTRO, "minutes": 3},
        {"type": SECTION_CODING, "minutes": 32, "count": 1},
        {"type": SECTION_QUESTIONS, "minutes": 5},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
    "coding_with_warmup": [
        {"type": SECTION_INTRO, "minutes": 3},
        {"type": SECTION_WARMUP, "minutes": 8},
        {"type": SECTION_CODING, "minutes": 27, "count": 1},
        {"type": SECTION_QUESTIONS, "minutes": 4},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
    "system_design": [
        {"type": SECTION_INTRO, "minutes": 3},
        {"type": SECTION_DESIGN, "minutes": 45},
        {"type": SECTION_QUESTIONS, "minutes": 5},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
    "behavioral": [
        {"type": SECTION_INTRO, "minutes": 2},
        {"type": SECTION_BEHAVIORAL, "minutes": 25, "count": 3},
        {"type": SECTION_QUESTIONS, "minutes": 4},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
    "tech_screen": [
        {"type": SECTION_INTRO, "minutes": 3},
        {"type": SECTION_DEEP_DIVE, "minutes": 10},
        {"type": SECTION_DISCUSSION, "minutes": 20, "count": 2},
        {"type": SECTION_QUESTIONS, "minutes": 5},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
    "full_loop": [
        {"type": SECTION_INTRO, "minutes": 3},
        {"type": SECTION_CODING, "minutes": 30, "count": 1},
        {"type": SECTION_DEEP_DIVE, "minutes": 8},
        {"type": SECTION_BEHAVIORAL, "minutes": 6, "count": 1},
        {"type": SECTION_QUESTIONS, "minutes": 4},
        {"type": SECTION_CLOSE, "minutes": 1},
    ],
}

# ── phases ───────────────────────────────────────────────────────────────────
# Coding section script (tech_interview.md §6.1).
PHASE_PROBLEM = "problem"
PHASE_CLARIFY = "clarify"
PHASE_APPROACH = "approach"
PHASE_CODE = "code"
PHASE_TEST = "test"
PHASE_COMPLEXITY = "complexity"
PHASE_FOLLOWUP = "followup"
PHASE_WRAP = "wrap"
CODING_PHASES = (
    PHASE_CLARIFY,
    PHASE_APPROACH,
    PHASE_CODE,
    PHASE_TEST,
    PHASE_COMPLEXITY,
    PHASE_FOLLOWUP,
    PHASE_WRAP,
)
# Conversational sections use one phase: "discuss".
PHASE_DISCUSS = "discuss"
# Phases where Buddy stays quiet unless addressed (silence policy §8.3).
QUIET_PHASES = (PHASE_CODE, PHASE_TEST)

# Fraction of the coding section's minutes each phase may use before the time
# manager nudges forward (approach overrun → "let's start coding").
PHASE_BUDGET_FRACTION = {
    PHASE_CLARIFY: 0.15,
    PHASE_APPROACH: 0.22,
    PHASE_CODE: 0.45,
    PHASE_TEST: 0.15,
    PHASE_COMPLEXITY: 0.07,
}

# ── live actions (M4-tech) ───────────────────────────────────────────────────
ACTIONS = (
    "answer_clarification",
    "defer_unknown",
    "acknowledge",
    "ask_approach",
    "ask_complexity",
    "ask_better",
    "probe",
    "give_hint",
    "suggest_test",
    "point_to_failure",
    "time_check",
    "move_on",
    "follow_up",
    "wrap_up",
    "stay_silent",
    "answer_candidate_question",
)

# ── hints ────────────────────────────────────────────────────────────────────
HINT_LEVEL_NAMES = {1: "nudge", 2: "direction", 3: "concrete", 4: "reveal"}
DEFAULT_HINT_PENALTY = {1: 0.0, 2: 0.25, 3: 0.75, 4: 1.5}
# A level-4 reveal caps problem solving at this score.
REVEAL_PROBLEM_SOLVING_CAP = 2.0
# Minutes stuck before the policy offers the next level (§8.1).
HINT_STUCK_MINUTES = {1: 4.0, 2: 3.0, 3: 3.0, 4: 2.0}
# L3 is also offered when this little time is left in the section.
HINT_L3_TIME_LEFT_MIN = 10.0
# L4 (reveal) only when this little time is left and no working approach.
HINT_L4_TIME_LEFT_MIN = 6.0
# Minimum spacing between two policy hints.
HINT_MIN_GAP_MIN = 2.0

# Idle check-in during quiet phases: no typing and no speech for this long.
IDLE_CHECK_MINUTES = 3.0

# ── rubric ───────────────────────────────────────────────────────────────────
CODING_DIMENSIONS = ("problem_solving", "coding", "verification", "complexity", "communication")
DESIGN_DIMENSIONS = ("requirements", "architecture", "depth", "tradeoffs", "communication")
BEHAVIORAL_DIMENSIONS = ("ownership", "impact", "collaboration", "reflection", "communication")
DISCUSSION_DIMENSIONS = ("knowledge", "practical_experience", "tradeoffs", "communication")
DEEP_DIVE_DIMENSIONS = ("ownership", "depth", "tradeoffs", "communication")
SECTION_DIMENSIONS = {
    SECTION_WARMUP: CODING_DIMENSIONS,
    SECTION_CODING: CODING_DIMENSIONS,
    SECTION_DESIGN: DESIGN_DIMENSIONS,
    SECTION_BEHAVIORAL: BEHAVIORAL_DIMENSIONS,
    SECTION_DISCUSSION: DISCUSSION_DIMENSIONS,
    SECTION_DEEP_DIVE: DEEP_DIVE_DIMENSIONS,
}
DIMENSION_WEIGHTS = {
    SECTION_CODING: {
        "problem_solving": 0.35,
        "coding": 0.25,
        "verification": 0.15,
        "complexity": 0.10,
        "communication": 0.15,
    },
    SECTION_DESIGN: {
        "requirements": 0.20,
        "architecture": 0.30,
        "depth": 0.20,
        "tradeoffs": 0.20,
        "communication": 0.10,
    },
    SECTION_BEHAVIORAL: {
        "ownership": 0.30,
        "impact": 0.25,
        "collaboration": 0.20,
        "reflection": 0.15,
        "communication": 0.10,
    },
}
DIMENSION_WEIGHTS[SECTION_DISCUSSION] = {"knowledge": 0.35, "practical_experience": 0.30, "tradeoffs": 0.20, "communication": 0.15}
DIMENSION_WEIGHTS[SECTION_DEEP_DIVE] = {"ownership": 0.30, "depth": 0.35, "tradeoffs": 0.20, "communication": 0.15}
DIMENSION_WEIGHTS[SECTION_WARMUP] = DIMENSION_WEIGHTS[SECTION_CODING]
# A warm-up counts for less of the overall score than the main problem.
SECTION_WEIGHT_MULTIPLIER = {SECTION_WARMUP: 0.4}
# Dimensions that must be ≥ 3 for Hire or above at L4+ (§10.3).
CORE_DIMENSIONS = {
    SECTION_CODING: ("problem_solving", "coding"),
    SECTION_WARMUP: ("problem_solving", "coding"),
    SECTION_DESIGN: ("architecture", "tradeoffs"),
    SECTION_BEHAVIORAL: ("ownership", "impact"),
    SECTION_DISCUSSION: ("knowledge", "practical_experience"),
    SECTION_DEEP_DIVE: ("ownership", "depth"),
}

RUBRIC_ANCHORS: dict[str, dict[int, str]] = {
    "problem_solving": {
        1: "No viable approach even with hints",
        2: "Brute force only; needed a concrete (L3) hint",
        3: "Reaches the optimal approach with at most a nudge or direction hint",
        4: "Optimal unaided; explains why it works",
        5: "Optimal unaided, handles follow-ups and generalises",
    },
    "coding": {
        1: "Code does not run",
        2: "Runs with major bugs",
        3: "Works on core cases; readable",
        4: "Clean, idiomatic, edge cases handled",
        5: "Production quality, well structured",
    },
    "verification": {
        1: "No testing",
        2: "Tests only when told",
        3: "Tests the happy path and one edge case unprompted",
        4: "Systematic edge cases; finds own bugs",
        5: "Thinks in invariants and failure modes",
    },
    "complexity": {
        1: "Cannot analyse",
        2: "Wrong analysis",
        3: "Correct time and space",
        4: "Correct and compares alternatives",
        5: "Correct, plus memory/IO trade-offs",
    },
    "communication": {
        1: "Silent or confusing",
        2: "Explains only when asked",
        3: "Narrates key decisions",
        4: "Clear and structured throughout",
        5: "Teaches; anticipates questions",
    },
    "requirements": {
        1: "Starts designing without any requirements",
        3: "Asks about scale, latency and consistency before designing",
        5: "Derives requirements, prioritises them, and states assumptions with numbers",
    },
    "architecture": {
        1: "No coherent design",
        3: "Sensible components and data flow for the stated requirements",
        5: "Elegant design that clearly meets every requirement and scales",
    },
    "depth": {
        1: "Cannot go below the boxes",
        3: "Explains one component in real depth (data model, failure handling)",
        5: "Deep, precise reasoning on several components including failure modes",
    },
    "tradeoffs": {
        1: "No trade-offs discussed",
        3: "Names the main trade-offs and picks one with a reason",
        5: "Quantifies trade-offs and explains what changes at 10x",
    },
    "knowledge": {
        1: "Wrong or no understanding of the core concepts",
        3: "Correct explanation of the core concepts at the level's depth",
        5: "Precise, deep understanding, including internals and edge cases",
    },
    "practical_experience": {
        1: "Only textbook answers; no sign of having done it",
        3: "Concrete examples from their own work (tools, commands, numbers)",
        5: "Rich first-hand detail: what broke, how it was measured and fixed",
    },
    "ownership": {
        1: "Describes the team's work, no personal role",
        3: "Clear personal decisions and actions ('I')",
        5: "Owned the outcome end to end, including what went wrong",
    },
    "impact": {
        1: "No outcome described",
        3: "Concrete outcome, ideally measured",
        5: "Significant, measured impact beyond the immediate task",
    },
    "collaboration": {
        1: "Conflict avoided or blamed on others",
        3: "Worked through disagreement constructively",
        5: "Raised the bar for the team; resolved conflict with lasting effect",
    },
    "reflection": {
        1: "No learning",
        3: "Names what they would do differently",
        5: "Generalises the lesson and shows it applied later",
    },
}

# ── hire decision ────────────────────────────────────────────────────────────
HIRE_LEVELS = ("strong_hire", "hire", "lean_hire", "lean_no_hire", "no_hire")
HIRE_LEVEL_LABELS = {
    "strong_hire": "Strong Hire",
    "hire": "Hire",
    "lean_hire": "Lean Hire",
    "lean_no_hire": "Lean No Hire",
    "no_hire": "No Hire",
}
# Weighted-score thresholds per target level, highest first (§10.3).
# (min_score, hire_level)
BAR_TABLE: dict[str, list[tuple[float, str]]] = {
    "L3": [(4.3, "strong_hire"), (3.7, "strong_hire"), (3.2, "hire"), (2.7, "lean_hire"), (0.0, "no_hire")],
    "L4": [(4.3, "strong_hire"), (3.7, "hire"), (3.2, "lean_hire"), (2.7, "lean_no_hire"), (0.0, "no_hire")],
    "L5": [(4.3, "strong_hire"), (3.7, "hire"), (3.2, "lean_no_hire"), (2.7, "no_hire"), (0.0, "no_hire")],
    "L6": [(4.5, "strong_hire"), (4.0, "hire"), (3.5, "lean_no_hire"), (3.0, "no_hire"), (0.0, "no_hire")],
}
# Hidden-test pass rate caps on the coding dimension (§10.2).
HIDDEN_TEST_CAPS = ((0.5, 2.0), (0.9, 3.0))

# Hire level -> recommended_action (existing routing vocabulary).
HIRE_LEVEL_ACTION = {
    "strong_hire": "proceed_to_next_stage",
    "hire": "proceed_to_next_stage",
    "lean_hire": "recruiter_review",
    "lean_no_hire": "recruiter_review",
    "no_hire": "recruiter_review",
}

# Words Buddy must never use during the interview (X2). Checked by the
# validator on every spoken line, on top of the shared tone gate.
EVALUATIVE_WORDS = (
    "great",
    "excellent",
    "perfect",
    "correct",
    "incorrect",
    "wrong",
    "awesome",
    "brilliant",
    "impressive",
    "nailed",
    "exactly right",
    "well done",
    "good job",
    "easy",
    "obviously",
    "simple",
)

# Behavioral answers: the STAR elements reviewers look for. Same for every
# competency; a topic may add its own via extra.keyPoints.
BEHAVIORAL_KEY_POINTS: list[dict[str, Any]] = [
    {"id": "personal_action", "point": "What they personally decided or did", "keywords": ["i decided", "i built", "i wrote", "i led", "i proposed", "i owned", "i chose", "i took", "i drove", "i designed", "i fixed", "i pushed", "my decision"], "probe": "What was the specific decision you made yourself, as opposed to the team?"},
    {"id": "outcome", "point": "A concrete, ideally measured, outcome", "keywords": ["%", "percent", "reduced", "increased", "saved", "million", "thousand", "hours", "latency", "revenue", "users", "customers", "result"], "probe": "What was the outcome, and how did you measure it?"},
    {"id": "reflection", "point": "Reflection: what they learned or would change", "keywords": ["learned", "learnt", "differently", "in hindsight", "next time", "would change", "takeaway", "lesson"], "probe": "Looking back, what would you do differently?"},
]
