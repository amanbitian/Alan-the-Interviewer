"""What a question asks for, as a small set of intent tags.

Used by the synthetic candidates (to pick the fact that answers the question)
and by the reports (to describe which kind of question was asked). Pure regex,
no model.
"""
from __future__ import annotations

import re

_INTENTS: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    # Asking where the candidate is, not a question that mentions a city.
    "location": r"\b(which|what) city\b|\bcity you'?re\b|\bwhere (are you|you'?re) (based|joining|located)\b|"
                r"\bjoining (us )?from\b|\bcurrently based\b",
    "background": r"\b(background|overview|kind of (hands-on )?work|tell me about (yourself|your (role|career|experience)))\b",
    "recent_work": r"\b(recent(ly)?|most recently|latest|personally own(ed)? most recently|a project where)\b",
    "learn": r"\b(unfamiliar|new (tool|application|library|stack|app)|get productive|ramp up|learn(ing)? a new)\b",
    "tool_feature": r"\b(which (specific )?(feature|capability|function|functions|module|method|class|setting)|rely on|built-in|feature of)\b",
    "input_output": r"\b(inputs?|outputs?|artifacts?|files?|data sources?|goes in|come out|comes out|handed over|deliver(ed)?)\b",
    "steps": r"\b(walk me through|steps?|workflow|end-to-end|end to end|in order|first step|chain(ed)?|hand(s|ed)? off|pipeline)\b",
    "decision": r"\b(decisions?|decide[ds]?|your call|chose|choice|choose)\b",
    "ownership": r"\b(personally|your (own )?(part|role|contribution)|you (did|built|wrote|led)|yourself|which part|was yours|"
                 r"part of it|yours to make|direct role|contribution)\b",
    "number": r"(?<!-)\b(baseline|how (much|many)|percent(age)?|rates?|numbers?|values?|from \d+|by how)\b",
    "measure": r"\b(measur\w*|track(ed|ing)?|how did you know|metrics?|kpi)\b",
    "check": r"\b(verif\w*|correct(ness)?|objective check|reconcil\w*|validat\w*|confirm|discrepanc\w*)\b",
    "automation": r"\b(automat\w*|alerts?|scheduled|monitor\w*)\b",
    "explain": r"\b(explain|engineer|reproduc\w*)\b",
    "failure": r"\b(went wrong|fail\w*|mistake|didn't work|did not work|unexpected\w*|drop(ped|s)?|root cause|jumped)\b",
    "tradeoff": r"\b(trade-?offs?|alternatives?|instead|versus|rather than)\b",
    "priority": r"\b(priorit\w*|balanc\w*|competing)\b",
    "stakeholder": r"\b(stakeholders?|disagree\w*|align\w*|conflict\w*|push ?back)\b",
    "edge_case": r"\b(edge cases?|failure modes?|corner cases?)\b",
    "ai": r"\b(ai|automated system|llm|agent)\b",
    "example": r"\b(example|a time|situation|scenario|describe|instance)\b",
    "add": r"\b(anything (else )?(you'd like )?to add|clarify|anything else about)\b",
}.items()}

CANDIDATE_TURN = re.compile(
    r"(would you like to ask|anything you'd like to ask|questions for me|ask me about|any questions about|"
    r"anything else you'd like to ask|questions about the role|what questions do you have|questions do you have for|"
    r"about the role or the (?:interview )?process)",
    re.I,
)
REPEAT_REQUEST = re.compile(r"\b(repeat|say that again)\b", re.I)


_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_ASKING = re.compile(r"\?|\b(tell me|walk me|describe|explain|give me|share|talk me)\b", re.I)


def question_part(text: str) -> str:
    """The question itself, without Buddy's acknowledgement in front of it
    ("Right — SQL views feeding Power BI. Describe a recent project…"), but with
    the question's own framing sentence ("You coordinated a retention
    initiative where churn fell 12%. What was the main driver?")."""
    from buddy.services.buddy.brain.conversation_guard import strip_leading_ack

    original = (text or "").strip()
    body = strip_leading_ack(original)
    sentences = [s for s in _SENTENCES.split(body) if s]
    prefix = original[: len(original) - len(body)].rstrip()
    if prefix.endswith(("—", "-")) and len(sentences) > 1 and not _ASKING.search(sentences[0]):
        sentences = sentences[1:]  # the rest of the acknowledgement ("Right — <their answer>.")
    return " ".join(sentences) or original


def intents(question: str) -> set[str]:
    q = question_part(question)
    return {name for name, rx in _INTENTS.items() if rx.search(q)}
