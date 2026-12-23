"""Port of `server/services/admin/AlanMonitoringService/sql-fragments.ts`.

The TS file builds raw MySQL fragments (`GREATEST(...)`, `CASE WHEN model LIKE`).
The Python monitoring service aggregates in Python so it runs on SQLite and
MySQL alike; the cost rule therefore lives here as a plain function
(`llm_call_cost_usd`) with the exact same branches. `LLM_CALL_COST_EXPR` is
kept as a *portable* SQL string (GREATEST replaced by an equivalent CASE) for
ad-hoc queries via `sqlalchemy.text`, and `llm_call_cost_expr()` builds the
same thing as a SQLAlchemy expression.
"""
from __future__ import annotations

from typing import Any, Optional

from buddy.services.admin.buddy_monitoring_service.rates import (
    OPENAI_RATES,
    RTK_RATES,
    STT_RATES,
    TTS_RATES,
)


def rate(m: str, k: str) -> float:
    return float(OPENAI_RATES[m][k])


# Order matters: '*-mini' must be tested before its base family.
_MODEL_PREFIX_ORDER: list[tuple[str, str]] = [
    ("gpt-5.4-mini", "gpt-5.4-mini"),
    ("gpt-5.4", "gpt-5.4"),
    ("gpt-4o-mini", "gpt-4o-mini"),
    ("gpt-4o", "gpt-4o"),
]


def _cost_branch_sql(m: str) -> str:
    # GREATEST(x, 0) → CASE WHEN x > 0 THEN x ELSE 0 END (portable).
    uncached = "(COALESCE(input_tokens,0) - COALESCE(cache_read_input_tokens,0))"
    return (
        f"(CASE WHEN {uncached} > 0 THEN {uncached} ELSE 0 END / 1000000.0) * {rate(m, 'inputPerM')}\n"
        f"  + (COALESCE(cache_read_input_tokens,0) / 1000000.0) * {rate(m, 'cachedInputPerM')}\n"
        f"  + (COALESCE(output_tokens,0) / 1000000.0) * {rate(m, 'outputPerM')}"
    )


# SQL expression returning the USD cost of a single alan_llm_calls row.
# Branches on `model` literal (post modelOverride/tier). Uncached input is
# billed at the base rate; cache_read tokens at the cached rate. Order
# matters: '*-mini' must be tested before its base family.
# Unknown models fall through to gpt-5.4 rates as a safe upper bound.
LLM_CALL_COST_EXPR = f"""
  CASE
    WHEN model LIKE 'gpt-5.4-mini%' THEN {_cost_branch_sql('gpt-5.4-mini')}
    WHEN model LIKE 'gpt-5.4%'      THEN {_cost_branch_sql('gpt-5.4')}
    WHEN model LIKE 'gpt-4o-mini%'  THEN {_cost_branch_sql('gpt-4o-mini')}
    WHEN model LIKE 'gpt-4o%'       THEN {_cost_branch_sql('gpt-4o')}
    ELSE {_cost_branch_sql('gpt-5.4')}
  END
""".strip()


def resolve_rate_model(model: Optional[str]) -> str:
    """Which OPENAI_RATES family a literal `model` value is billed as.

    Mirrors `model LIKE '<prefix>%'` — LIKE is case-insensitive under the
    default MySQL collation (and for ASCII on SQLite), so compare lowercased.
    """
    m = (model or "").lower()
    for prefix, family in _MODEL_PREFIX_ORDER:
        if m.startswith(prefix):
            return family
    return "gpt-5.4"


def llm_call_cost_usd(
    model: Optional[str],
    input_tokens: Optional[int],
    cache_read_input_tokens: Optional[int],
    output_tokens: Optional[int],
) -> float:
    """Python twin of LLM_CALL_COST_EXPR for one alan_llm_calls row."""
    fam = resolve_rate_model(model)
    inp = input_tokens or 0
    cached = cache_read_input_tokens or 0
    out = output_tokens or 0
    return (
        (max(inp - cached, 0) / 1000000.0) * rate(fam, "inputPerM")
        + (cached / 1000000.0) * rate(fam, "cachedInputPerM")
        + (out / 1000000.0) * rate(fam, "outputPerM")
    )


def llm_call_cost_expr(entity: Any = None) -> Any:
    """LLM_CALL_COST_EXPR as a SQLAlchemy expression (portable)."""
    from sqlalchemy import case, func

    if entity is None:
        from buddy.models.buddy import BuddyLlmCall

        entity = BuddyLlmCall

    inp = func.coalesce(entity.input_tokens, 0)
    cached = func.coalesce(entity.cache_read_input_tokens, 0)
    out = func.coalesce(entity.output_tokens, 0)
    uncached = case((inp - cached > 0, inp - cached), else_=0)

    def branch(m: str) -> Any:
        return (
            (uncached / 1000000.0) * rate(m, "inputPerM")
            + (cached / 1000000.0) * rate(m, "cachedInputPerM")
            + (out / 1000000.0) * rate(m, "outputPerM")
        )

    lowered = func.lower(entity.model)
    return case(
        *[(lowered.like(f"{prefix}%"), branch(fam)) for prefix, fam in _MODEL_PREFIX_ORDER],
        else_=branch("gpt-5.4"),
    )


# Per-session STT cost (gpt-4o-transcribe).
# Audio input billed as tokens (~6000 tok/min audio). Approximated from
# the sum of candidate answer_duration_ms in alan_interview_turns.
STT_INPUT_COST_PER_SECOND = (STT_RATES["tokensPerMinute"] / 60 / 1000000) * STT_RATES["audioInputPerM"]

# STT text output cost — gpt-4o-transcribe bills the transcribed text it
# returns at $10/M tokens. We don't store a token count for transcripts so
# we approximate via candidate content_text length (~4 chars / token).
STT_OUTPUT_CHARS_PER_TOKEN = 4
STT_OUTPUT_COST_PER_CHAR = (1 / STT_OUTPUT_CHARS_PER_TOKEN / 1000000) * STT_RATES["textOutputPerM"]

# TTS cost estimate — the legacy monitoring rate is per output character. We
# bill the actual character count of interviewer turn `content_text` (the
# text we sent to TTS), not playback duration — matching the production
# cost-audit query. Provider-specific cost rates can replace this estimate
# now that turns retain their actual provider.
TTS_COST_PER_CHAR = TTS_RATES["perMillionChars"] / 1000000

# RTK video cost per second (4-decimal precision rate, per minute).
RTK_VIDEO_COST_PER_SECOND = RTK_RATES["videoPerMinute"] / 60

# RTK recording cost per second. Recording bills at 2x video minutes ×
# recording rate (which is itself a per-minute rate).
RTK_RECORDING_COST_PER_SECOND = (
    RTK_RATES["recordingPerMinuteMultiplier"] * RTK_RATES["recordingDurationMultiplier"]
) / 60
