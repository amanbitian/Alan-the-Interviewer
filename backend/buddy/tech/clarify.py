"""Clarification fast path + cheap intent detection (no LLM).

Most candidate questions in a coding interview are about the problem
("can the array be empty?"). The bank stores a clarification table per
problem; a confident lexical match answers in milliseconds with the
human-approved text, and the LLM is only used when nothing matches.

Intents detected here (each saves an LLM round trip):
  hint      — the candidate asks for help
  done      — the candidate says the code is finished
  repeat    — the candidate asks Buddy to repeat
  progress  — "how am I doing?" (Buddy never evaluates; fixed reply)
  no_more   — "no more questions" / "I'm good"
  question  — the utterance is a question (for the clarification matcher)
"""
from __future__ import annotations

import re
from typing import Any, Optional

_WORD = re.compile(r"[a-z0-9']+")
_STOP = set(
    "a an the is are was were be can could would should will do does did i we you it its it's this that "
    "there of to in on for and or if so my me what how which when where who whether just okay ok um uh "
    "like also any some about with as at by from have has had then than".split()
)

_HINT = re.compile(
    r"\b(hint|clue|nudge|i'?m stuck|i am stuck|stuck here|help me|can you help|any (tips?|pointers?|suggestions?)|"
    r"point me|not sure (how|where) to (start|go)|no idea how)\b",
    re.I,
)
_DONE = re.compile(
    r"\b(i'?m done|i am done|i think i'?m done|that'?s (it|done|my solution)|done coding|finished( coding)?|"
    r"i think (it|this) works|this should work|that should work|i'?m finished|ready for review|all done|"
    r"i'?m (all )?set|(it'?s|that'?s|this is) (complete|finished|ready)|i think (that'?s|this is) it|"
    r"(can|could) you (take a look|have a look|review)|that'?s my (final )?(answer|code|implementation))\b",
    re.I,
)
_REPEAT = re.compile(
    r"\b(repeat (that|the question|it)|say that again|come again|pardon|didn'?t (catch|hear) (that|you)|"
    r"what was the question|could you repeat|can you repeat)\b",
    re.I,
)
_PROGRESS = re.compile(r"\b(how am i doing|how did i do|am i (doing )?(ok|okay|right|on track)|is (this|that|it) (right|correct)\b)", re.I)
_NO_MORE = re.compile(
    r"\b(no (more |other |further )?questions?|nothing else|i'?m good|i think that'?s all|that'?s all( from me)?|"
    r"no,? (i'?m|that'?s) (good|fine|it)|not really)\b",
    re.I,
)
_QUESTION_START = re.compile(
    r"^(can|could|is|are|do|does|did|will|would|should|what|how|which|when|where|who|may|am|must|shall)\b", re.I
)


_COMPLEXITY = re.compile(
    r"\b(o\s*\(\s*[^)]{1,20}\)|o of (n|one|1|log|k|v|m)[\w\s]{0,20}?(time|space|squared)?|"
    r"(linear|constant|logarithmic|quadratic|n log n|n squared)( time| space)?)",
    re.I,
)
_APPROACH_WORDS = re.compile(
    r"\b(i'?d|i would|i'?ll|i will|we could|we can|my approach|the idea is|use an?|using an?|iterate|loop|scan|sort|"
    r"traverse|keep track|store|map|set|stack|queue|heap|pointer|window|recurs|dfs|bfs|binary search|dynamic programming)\b",
    re.I,
)


def heuristic_signals(text: str) -> dict[str, Any]:
    """Signals code can read without an LLM: a stated complexity and whether
    the utterance sounds like an approach. Used to fill gaps in M4's signals
    and as the whole signal set when M4 is unavailable."""
    t = (text or "").strip()
    out: dict[str, Any] = {"statedComplexity": None, "statedApproach": None}
    m = _COMPLEXITY.findall(t)
    if m:
        found = [x[0].strip() for x in m if x[0].strip()]
        out["statedComplexity"] = ", ".join(dict.fromkeys(found))[:60] or None
    if len(t.split()) >= 12 and not is_question(t) and len(_APPROACH_WORDS.findall(t)) >= 2:
        first = re.split(r"(?<=[.!?])\s+", t)[0]
        out["statedApproach"] = " ".join(first.split()[:18])
    return out


def tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall((text or "").lower()) if t not in _STOP]


def is_question(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if "?" in t:
        return True
    last_sentence = re.split(r"(?<=[.!])\s+", t)[-1]
    return bool(_QUESTION_START.match(last_sentence)) or bool(
        re.search(r"\b(i (was )?wonder(ing)?|do you mean|should i assume|can i assume|is it ok if)\b", t, re.I)
    )


def detect_intent(text: str) -> Optional[str]:
    t = (text or "").strip()
    if not t:
        return None
    if _REPEAT.search(t) and len(t.split()) <= 14:
        return "repeat"
    if _HINT.search(t):
        return "hint"
    if _PROGRESS.search(t) and len(t.split()) <= 16:
        return "progress"
    if _DONE.search(t):
        return "done"
    if _NO_MORE.search(t) and len(t.split()) <= 14:
        return "no_more"
    if is_question(t):
        return "question"
    return None


def match_clarification(text: str, table: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Best clarification row for the question, or None when not confident.

    Score = keyword phrase hits (strong) + token overlap with the canonical
    question (weak). A keyword phrase hit is required, so a vague question
    never gets a confidently wrong canned answer."""
    if not table or not text:
        return None
    lowered = " " + re.sub(r"\s+", " ", text.lower()) + " "
    toks = set(tokens(text))
    best: Optional[dict[str, Any]] = None
    best_score = 0.0
    second = 0.0
    for row in table:
        kw_hits = sum(1 for kw in row.get("keywords", []) if kw and kw.lower() in lowered)
        if kw_hits == 0:
            continue
        q_toks = set(tokens(row.get("q", "")))
        overlap = len(toks & q_toks) / max(1, len(q_toks))
        score = kw_hits * 2 + overlap
        if score > best_score:
            second, best_score, best = best_score, score, row
        elif score > second:
            second = score
    if best is None:
        return None
    # Two rows equally plausible → let the LLM decide which one was meant.
    if second and best_score - second < 0.5:
        return None
    return best


def find_all_clarifications(text: str, table: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Several questions in one breath ("can it be empty, and are there
    negatives?") — answer each one that matches confidently."""
    parts = [p for p in re.split(r"\?|\band (also )?(can|could|is|are|do|does|what|how)\b", text or "", flags=re.I) if p and len(p.split()) >= 2]
    found: list[dict[str, Any]] = []
    for part in parts or [text]:
        row = match_clarification(part, table)
        if row is not None and row not in found:
            found.append(row)
    return found


# ── key points (what a strong answer covers) ─────────────────────────────────
def _kw_pattern(keyword: str) -> re.Pattern:
    kw = keyword.lower().strip()
    lead = r"\b" if kw[:1].isalnum() else ""
    return re.compile(lead + re.escape(kw), re.I)


def covered_points(text: str, key_points: list[dict[str, Any]]) -> list[str]:
    """Ids of the key points the text touches (keyword match, no LLM).

    Deliberately generous: a false "covered" only means Buddy skips one probe,
    while a false "missed" would make him ask about something already said."""
    if not text or not key_points:
        return []
    out = []
    for point in key_points:
        if any(_kw_pattern(kw).search(text) for kw in point.get("keywords", []) if kw):
            out.append(point["id"])
    return out


_EDGE_CASE = re.compile(
    r"\b(edge case|corner case|empty|null|none|negative|duplicate|overflow|zero|single element|one element|"
    r"out of bounds|off by one|unicode|large input|very large|max(imum)? size|ties?)\b",
    re.I,
)


def edge_case_mention(text: str) -> Optional[str]:
    """A short snippet when the candidate mentions an edge case while
    thinking aloud — recorded without asking the LLM."""
    m = _EDGE_CASE.search(text or "")
    if not m:
        return None
    start = max(0, m.start() - 40)
    return " ".join(text[start : m.end() + 40].split())[:80]
