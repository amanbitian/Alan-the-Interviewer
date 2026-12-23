"""Port of server/services/alan_interview/constants.ts."""

# Default interview script when challenge has no linked dv2_problem rows (Buddy is problem-independent).
BUDDY_INTERVIEW_DEFAULT_PROMPT = "What's your name?"

# Opaque id included in encrypted `problem` JSON for clients (not a dv2_problem row).
BUDDY_INTERVIEW_VIRTUAL_PROBLEM_ID = 1
