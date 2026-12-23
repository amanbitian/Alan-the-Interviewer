"""Declared, intentional differences between Buddy Tech and the TypeScript
source the parity tests compare against. Anything not listed here must still
match production exactly; add an entry only with a reason."""

# Columns Buddy Tech adds to tables that exist in production.
EXTRA_COLUMNS: dict[str, set[str]] = {
    # Section / phase / hint / run state of a technical interview.
    "alan_interview_states": {"tech_state"},
}

# Tables that exist only in Buddy Tech (no TS entity).
EXTRA_TABLES: set[str] = {
    "tech_problems",
    "tech_problem_tests",
    "alan_tech_sections",
    "alan_code_snapshots",
    "alan_code_runs",
    "alan_tech_hints",
    "alan_tech_scores",
    "alan_tech_decisions",
    # B3 (roadmap): durable local job queue replacing BullMQ/Redis.
    "alan_local_jobs",
    # Per-reply audio timing (local audio path; also in Buddy).
    "alan_local_turn_timings",
    # B6 (roadmap): local login credentials (scripts/create_admin.py).
    "alan_local_credentials",
}

# Brain-state fields snapshotted for answer-continuation rollback.
EXTRA_STATE_FIELDS: set[str] = {"techState"}

# Response DTO fields Buddy Tech adds.
EXTRA_DTO_FIELDS: dict[str, set[str]] = {
    # Tech track: "nothing to say, keep listening on the same question".
    "SubmitBuddyTurnNextTurn": {"silent"},
    "SubmitBuddyUtteranceNextTurn": {"silent"},
    # B4 (roadmap): liveness request accepts the face tracker's multiple-face and
    # virtual-background flags; stored only in `improved` fidelity mode.
    "SubmitBuddyLivenessClientResult": {"multipleFaces", "virtualBackground"},
}

# Routes Buddy Tech adds (no TS counterpart).
EXTRA_ROUTES: set[tuple[str, str]] = {
    ("GET", "/api/buddy/sessions/:sessionId/tech/state"),
    ("POST", "/api/buddy/sessions/:sessionId/tech/tick"),
    ("POST", "/api/buddy/sessions/:sessionId/tech/snapshot"),
    ("POST", "/api/buddy/sessions/:sessionId/tech/run"),
    ("POST", "/api/buddy/sessions/:sessionId/tech/hint"),
    ("GET", "/api/buddy/review/sessions/:sessionId/tech"),
    ("GET", "/api/admin/tech/problems"),
    ("GET", "/api/admin/tech/problems/:problemId"),
    ("PUT", "/api/admin/tech/problems/:problemId"),
    ("POST", "/api/admin/tech/problems/:problemId/verify"),
    ("POST", "/api/admin/tech/problems/:problemId/status"),
    ("GET", "/api/admin/tech/config"),
}
