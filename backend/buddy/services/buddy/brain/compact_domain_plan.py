"""Build the standard domain plan from a small model-authored question set."""
from __future__ import annotations

import re
from typing import Any

from buddy.services.buddy.brain.domain_interview import (
    DOMAIN_HANDS_ON_STAGE_IDS,
    DOMAIN_SKIPPABLE_STAGE_IDS,
    DOMAIN_STAGE_IDS,
)

STOCK_COMPACT_PLAN_VERSION = "local-1.2"  # keep equal to the version in prompts/defaults/m1_domain.md
TOOL_MARKER = "[TOOL]"
_NUMBERED_TOOL_RE = re.compile(r"\[TOOL\s*(\d+)\]", re.IGNORECASE)

# In script order. Code owns stage metadata and depth to keep scoring stable.
# Goals describe what a stage should learn; the model turns each into ONE
# spoken question addressed to the candidate ("you"), so the goals avoid
# third-person wording that the model would otherwise copy.
STAGE_GOALS = dict(zip(DOMAIN_STAGE_IDS, (
    "Open question about their background and the kind of hands-on work they do in the domain. Omit the greeting.",
    "What real work they have used the configured applications for, with one recent example. Do not ask how many years.",
    "How they get productive in an unfamiliar application.",
    "A capability of the application they relied on in a real situation, and why it was the right choice.",
    "What goes into and comes out of one real task: the data or files in, the artifacts out.",
    "One real end-to-end workflow from input to completed output, in order.",
    "Which capability they would use for a distinct business need from the job, and why.",
    "A concrete task from the job's scenario: which feature they use for it and what trade-off it involves.",
    "A harder scenario that chains several features, and how each step hands off to the next.",
    "One objective check that shows an output is correct.",
    "A scenario where the result is not what they expected: what they check first, and why.",
    "A test, alert or validation they automate, and what it catches.",
    "How they would explain a reproducible problem precisely enough for an engineer to act on.",
    "What an AI system would need to get right to do this work, and where it would fail.",
    "An edge case or failure mode of the application they have run into.",
    "Invite their own questions about the role or the process.",
    "How they would get productive in a new application in this domain.",
), strict=True))

COMPACT_DOMAIN_SYSTEM = (
    "Write a spoken domain interview using the supplied résumé and job context. "
    "Pick one realistic, job-relevant scenario for the hands-on questions and reuse it so the interview feels like "
    "one conversation. Ask about the candidate's own experience, and never assume they used a tool just because "
    "the job lists it. Ask one distinct, short question per goal. "
    "Question rules: speak TO the candidate as \"you\" (never \"the candidate\"); one ask per question, never two "
    "joined with \"and\"; no yes/no questions; no trivia such as \"can you name a function\" or \"which class is "
    "best\"; never ask how many years or how long except in background_intro; at least three hands-on questions put "
    "the candidate in a concrete situation from the job (for example a metric that suddenly drops); pitch the depth "
    "at the seniority shown in the résumé; never ask about anything the job description excludes. "
    "Return only a JSON object keyed by every provided stage ID. Each value is "
    '{"q":"spoken question", "e":"minimum evidence"}. For hands-on stages also set "tool" '
    "to a zero-based index from tools. Use [TOOL] where you would say the selected tool's name. "
    "The application_experience question may name the actual tools. "
    "Keep minimum evidence brief and checkable. For hands-on stages it must require a named application "
    "artifact, for example a module, function, setting, or file type, and the stage-specific action. "
    "Ask for one artifact per probe unless the goal requires ordered steps."
)

# Local addition: hands-on stages whose question does not need the tool's name
# ("In Python, how would you explain a bug to an engineer?" reads badly). The
# tool slot stays, so a tool ruled out earlier is still handled.
_TOOL_OPTIONAL_STAGES = frozenset({"explain_to_engineer", "ai_performing_task", "edge_cases", "expected_vs_actual"})


def _improved() -> bool:
    from buddy.config import get_properties

    return get_properties().improved


def _log_reject(stage_id: str, reason: str, text: str) -> None:
    import logging

    logging.getLogger("buddy.compact_domain_plan").warning(
        "[CompactDomainPlan] rejected %s", {"stageId": stage_id, "reason": reason, "text": (text or "")[:200]}
    )


_FOLLOWUPS = {
    "background_intro": ("What work did you personally own most recently?",),
    "application_experience": ("Tell me about one project where you used it yourself.",),
    "app_capabilities": ("Walk me through how you used that capability in that project, step by step.",),
    "input_output": ("Walk me through what went into that task and what you handed over at the end.",),
    "practical_workflow": (
        "Walk me through the first step and what it produced.",
        "How did that result become the final output?",
    ),
    "feature_to_task": ("Why did that approach fit the task better than the alternatives?",),
    "multi_step_workflow": ("How did you pass the result of one step to the next?",),
    "verifying_correctness": (
        "What check did you run to verify the output?",
        "What result would have told you that check failed?",
    ),
}


def _branches(stage_id: str, questions: tuple[str, ...]) -> dict[str, Any]:
    if not questions:
        return {}
    keys = ["ifInsufficient", "ifEvasive"]
    if stage_id in {"practical_workflow", "multi_step_workflow"}:
        keys.append("ifWorkflowFragmented")
    if stage_id == "verifying_correctness":
        keys.append("ifVerificationSubjective")
    if len(questions) == 1:
        return dict.fromkeys(keys, questions[0])
    return {
        key: {"question": questions[0], "branches": dict.fromkeys(keys, questions[1])}
        for key in keys
    }


def domain_question_schema(tool_count: int) -> dict[str, Any]:
    stages = {}
    for stage_id in DOMAIN_STAGE_IDS:
        properties: dict[str, Any] = {"q": {"type": "string"}, "e": {"type": "string"}}
        if stage_id in DOMAIN_HANDS_ON_STAGE_IDS:
            properties["tool"] = {"type": "integer", "minimum": 0, "maximum": tool_count - 1}
        stages[stage_id] = {
            "type": "object", "properties": properties, "required": list(properties), "additionalProperties": False,
        }
    return {"type": "object", "properties": stages, "required": list(stages), "additionalProperties": False}


def expand_domain_questions(value: Any, tools: list[str], first_name: str | None) -> dict[str, Any] | None:
    if not isinstance(value, dict) or set(value) != set(DOMAIN_STAGE_IDS):
        return None
    stages = []
    seen = set()
    for stage_id in DOMAIN_STAGE_IDS:
        hands_on = stage_id in DOMAIN_HANDS_ON_STAGE_IDS
        item = value[stage_id]
        if not isinstance(item, dict):
            return None
        question, evidence = item.get("q"), item.get("e")
        if not isinstance(question, str) or not isinstance(evidence, str):
            return None
        question, evidence = question.strip(), evidence.strip().replace(TOOL_MARKER, "the application")
        improved = _improved()
        if improved:
            # Local addition: some models number the marker ("[TOOL 0]", "[TOOL 2]";
            # Gemma 4 31B did in 16 of 102 questions). The stage's own tool stays a
            # marker; any other index becomes that tool's name, so no bracket is
            # ever spoken.
            stage_tool = item.get("tool") if type(item.get("tool")) is int else None

            def _numbered(m: re.Match) -> str:
                n = int(m.group(1))
                if hands_on and (stage_tool is None or n == stage_tool):
                    return TOOL_MARKER
                return tools[n] if 0 <= n < len(tools) else (tools[0] if tools else "the application")

            question = _NUMBERED_TOOL_RE.sub(_numbered, question)
            evidence = _NUMBERED_TOOL_RE.sub(lambda m: "the application", evidence)
            if not hands_on and TOOL_MARKER in question:
                question = question.replace(TOOL_MARKER, tools[0] if tools else "the application")
            # Local addition: repair small slips instead of discarding the whole
            # plan for the slow full prompt (about 130 s instead of about 40 s).
            if question.count("?") > 1:
                question = question[: question.index("?") + 1].strip()
            if len(question) > 280 and "?" in question[:280]:
                question = question[: question.index("?") + 1].strip()
            if not hands_on and TOOL_MARKER in question:
                question = question.replace(TOOL_MARKER, tools[0] if tools else "the application")
        question_key = tuple(re.findall(r"\w+", question.casefold()))
        reason = (
            "empty question" if not question else
            "two questions in one" if question.count("?") > 1 else
            "question too long" if len(question) > 280 else
            "no evidence bar" if not evidence else
            "duplicate question" if question_key in seen else None
        )
        if reason:
            _log_reject(stage_id, reason, question)
            return None
        seen.add(question_key)
        stage = {}
        if hands_on:
            tool_index = item.get("tool")
            if type(tool_index) is not int or not 0 <= tool_index < len(tools):
                if not (improved and tools):
                    _log_reject(stage_id, "invalid tool index", str(tool_index))
                    return None
                tool_index = 0
            tool = tools[tool_index]
            if TOOL_MARKER not in question:
                question = re.sub(rf"(?<!\w){re.escape(tool)}(?!\w)", TOOL_MARKER, question, flags=re.IGNORECASE)
            if TOOL_MARKER not in question and not (_improved() and stage_id in _TOOL_OPTIONAL_STAGES):
                question = f"In {TOOL_MARKER}, {question[0].lower()}{question[1:]}"
            stage["primaryQuestionGeneric"] = question.replace(TOOL_MARKER, "${actualTool}")
            stage["toolSlot"] = {"jobTool": tool, "role": "primary"}
            stage["jdSiblingTools"] = [other for other in tools if other != tool]
            question = question.replace(TOOL_MARKER, tool)
        elif TOOL_MARKER in question:
            return None
        if stage_id == "background_intro":
            question = f"Hi {first_name or 'there'}, thanks for joining. {question}"

        followups = _FOLLOWUPS.get(stage_id, ())
        stages.append({
            **stage,
            "stageId": stage_id,
            "primaryQuestion": question,
            "targetClaim": evidence,
            "evidenceObjective": STAGE_GOALS[stage_id],
            "minimumSufficientEvidence": evidence,
            # A third follow-up uses the existing live generator.
            "depthBudget": 3 if len(followups) == 2 else len(followups),
            "skippable": stage_id in DOMAIN_SKIPPABLE_STAGE_IDS,
            "branches": _branches(stage_id, followups),
        })
    return {"planVersion": "M1_domain_compact_1", "stages": stages}
