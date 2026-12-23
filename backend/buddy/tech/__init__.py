"""Buddy Tech — the `technical_interview` track.

A third Buddy track, built the way the domain-expertise track is built: a
resolver decides the track once at session creation, a plan is prepared before
the interview, a live brain chooses each step (LLM proposes, code disposes),
and a scoring pipeline locks a decision in code before any prose is written.

Package map:

    config.py          BUDDY_TECH_* settings
    models.py          problem bank + per-session code/run/hint/score tables
    constants.py       sections, phases, dimensions, bar table, hint penalties
    problem_bank.py    problem loading, seeding, selection (adaptive difficulty)
    resolver.py        TechTrackResolver (challenge config + active prompts)
    plan.py            TechPlanGenerator (deterministic plan + optional m1_tech polish)
    sandbox.py         code execution (local subprocess / docker) + test harnesses
    policy.py          policy engine: allowed actions, time manager, stuck score, hints
    clarify.py         clarification fast path (no LLM)
    brain.py           TechBrain — start / preload / advance / tick
    observer.py        background code observer (debounced, low priority)
    workspace.py       snapshots, runs, hints API service
    scoring.py         M5-tech ratings → deterministic aggregator → locked hire level
    llm.py             thin JSON-schema LLM helper for the tech prompts
"""
