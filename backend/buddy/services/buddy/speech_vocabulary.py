"""Local-only: a vocabulary hint for speech recognition, taken from the interview plan.

A small Whisper model spells unfamiliar names by sound: on a test clip
`base.en` wrote "Kubernetes" as "Cuban eats". The evaluator then judges that
text, so a misheard tool name can cost a candidate credit for something they
said correctly.

Whisper accepts a list of words it should expect (`hotwords`). The interview
plan already names what this candidate is likely to say — the tools, employers
and products in their résumé and the job description — so the list is built
from the plan: nothing is configured by hand and nothing new is downloaded.

Off unless BUDDY_WHISPER_VOCABULARY=true. On synthetic test clips the hint fixed
the misheard terms and did not put a listed term into speech that did not
contain it (sound-alikes, short answers, noise and silence were all tried), but
that has not been repeated with real voices; `python -m scripts.check_speech
--session <id> <recording>` shows both transcripts side by side.

The extraction is a heuristic over the plan's text, not a model call. It keeps
words that look like names: tool and skill fields as written, then words with
technical spelling (`PostgreSQL`, `gRPC`, `p99`, `Node.js`, `C++`, `AWS`), then
capitalised words that appear in the middle of a sentence (`Kafka`, `Razorpay`).
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any, Iterable, Optional

from buddy.config import get_properties

logger = logging.getLogger("buddy.speech_vocabulary")

MAX_TERMS = 40
# Whisper's prompt holds 224 tokens and faster-whisper gives hotwords half of
# it; 320 characters of comma-separated names stays inside that.
MAX_CHARS = 320

# Plan fields that hold identifiers or settings, not words a candidate says.
_SKIP_KEYS = frozenset({"candidateName", "track", "format", "id", "type", "kind", "policy"})
_SKIP_KEY_SUFFIXES = ("Id", "Type", "Shape", "Model", "Version", "Level")
# Plan fields whose short string values are tool / skill names, taken whole.
_TOOL_KEYS = frozenset(
    {"jobTool", "candidateTool", "toolSlot", "tool", "tools", "skills", "languages", "applications", "technologies"}
)
_TOOL_MAX_CHARS = 40
_TOOL_MAX_WORDS = 4

# A word: letters and digits, with dotted parts ("Node.js") and a "++" / "#"
# tail ("C++", "C#"). Never starts inside a number ("4M" is not a word).
_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*(?:\+\+|#)?")

# Technical-looking spellings that are not names.
_NOT_TERMS = frozenset({"e.g", "i.e", "etc", "vs", "ok", "am", "pm", "us", "uk", "eu", "faq", "ii", "iii", "iv"})
# Capitalised mid-sentence but ordinary: job titles, organisation and education
# words, months, days. A stray one is harmless; this only keeps the list for
# real names.
_COMMON_CAPITALISED = frozenset(
    """
    buddy alan hi hello thanks thank senior junior staff principal lead leader head chief vice president director manager
    officer engineer engineering developer architect analyst consultant specialist scientist designer administrator
    intern associate assistant executive founder owner member team group department division company corporation
    inc ltd llc pvt limited university college institute school bachelor bachelors master masters degree diploma
    science sciences technology technologies software hardware backend frontend fullstack full stack data product
    project program programme platform core services service systems system solutions operations business
    present current january february march april may june july august september october november december
    monday tuesday wednesday thursday friday saturday sunday mr mrs ms dr
    """.split()
)
_SENTENCE_START_AFTER = ".!?:;\n•*–—"
_TRAILING_OPENERS = " \t\"'“‘"


# Local addition (improved mode): plan fields that hold labels, settings or
# templates rather than words the candidate will say.
_SKIP_KEYS_IMPROVED = frozenset(
    {"stageLabel", "depthTier", "promptShape", "interviewTuning", "primaryQuestionGeneric", "rationale",
     "closingMessage", "branchKey", "key"}
)
_PROPER_CASE = {
    "python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "java": "Java", "golang": "Go",
    "kotlin": "Kotlin", "swift": "Swift", "ruby": "Ruby", "rust": "Rust", "scala": "Scala", "php": "PHP",
    "sql": "SQL", "c++": "C++", "c#": "C#", "pandas": "pandas", "scikit-learn": "scikit-learn",
}
# Placeholder and test-data words.
_NOT_TERMS_IMPROVED = frozenset({"fictional", "actualtool", "handson"})


def _known_names() -> dict[str, str]:
    """Technical in any case: a résumé writes "nginx" and "kubectl" in small letters, and recognition gets exactly those
    wrong. The list is the one Buddy's voice uses (coach/pronounce.py)."""
    from buddy.services.buddy.coach.pronounce import known_names

    return {name.lower(): name for name in known_names()}


def _improved() -> bool:
    return bool(getattr(get_properties(), "improved", False))


def _skip_key(key: str) -> bool:
    if _improved() and key in _SKIP_KEYS_IMPROVED:
        return True
    return key in _SKIP_KEYS or key.endswith(_SKIP_KEY_SUFFIXES)


def _is_identifier(token: str) -> bool:
    """camelCase plan identifiers ("jobSpecificFit", "actualTool")."""
    return token[0].islower() and any(c.isupper() for c in token[1:]) and not any(c.isdigit() for c in token)


def _walk(node: Any, key: str, texts: list[str], tools: list[str]) -> None:
    if isinstance(node, dict):
        for child_key, child in node.items():
            if isinstance(child_key, str) and _skip_key(child_key):
                continue
            _walk(child, child_key if isinstance(child_key, str) else key, texts, tools)
    elif isinstance(node, (list, tuple)):
        for child in node:
            _walk(child, key, texts, tools)
    elif isinstance(node, str):
        value = node.strip()
        if not value:
            return
        if key in _TOOL_KEYS and len(value) <= _TOOL_MAX_CHARS and len(value.split()) <= _TOOL_MAX_WORDS:
            tools.append(value)
        texts.append(value)


def _kind(token: str) -> int:
    """1 = technical spelling, 2 = capitalised word, 0 = ordinary."""
    if len(token) < 2:
        return 0
    if "." in token or token.endswith(("++", "#")):
        return 1
    if any(c.isdigit() for c in token) or token.isupper() or any(c.isupper() for c in token[1:]):
        return 1
    return 2 if token[0].isupper() else 0


def _starts_a_sentence(text: str, start: int) -> bool:
    before = text[:start].rstrip(_TRAILING_OPENERS)
    return not before or before[-1] in _SENTENCE_START_AFTER or before.endswith((" -", "\t-"))


def extract_terms(plan: Any, *, limit: int = MAX_TERMS, max_chars: int = MAX_CHARS) -> list[str]:
    """Names worth telling the recogniser about, most useful first."""
    if not isinstance(plan, dict):
        return []
    texts: list[str] = []
    tools: list[str] = []
    _walk(plan, "", texts, tools)

    name = plan.get("candidateName")
    name_parts = {part.lower() for part in _TOKEN.findall(name)} if isinstance(name, str) else set()

    technical: Counter[str] = Counter()
    capitalised: Counter[str] = Counter()
    mid_sentence: set[str] = set()
    spelling: dict[str, str] = {}  # lower-case → the form first seen
    known = _known_names() if _improved() else {}
    for text in texts:
        for match in _TOKEN.finditer(text):
            token = match.group(0)
            lowered = token.lower()
            kind = 1 if lowered in known else _kind(token)
            if kind == 0 or lowered in name_parts:
                continue
            if _improved() and (lowered in _NOT_TERMS_IMPROVED or _is_identifier(token)):
                continue
            if kind == 1:
                if lowered in _NOT_TERMS:
                    continue
                technical[lowered] += 1
            else:
                if lowered in _COMMON_CAPITALISED:
                    continue
                capitalised[lowered] += 1
                if not _starts_a_sentence(text, match.start()):
                    mid_sentence.add(lowered)
            spelling.setdefault(lowered, known.get(lowered, token))

    if _improved():
        # Settings store languages in lower case ("python"); Whisper copies the
        # hint's casing, so give it the names as they are written.
        tools = [known.get(t.lower()) or _PROPER_CASE.get(t.lower(), t[0].upper() + t[1:] if t.islower() else t) for t in tools]
        for key in list(spelling):
            if spelling[key].islower() and key in _PROPER_CASE:
                spelling[key] = _PROPER_CASE[key]
    ordered: list[str] = list(tools)
    ordered += [spelling[t] for t, _n in technical.most_common()]
    # A capitalised word counts only if it is capitalised somewhere other than
    # the start of a sentence — "Kafka", not "Could" or "Designed".
    # Improved mode keeps a capitalised word only when the plan never writes it
    # in lower case: "Razorpay" is a name, "Seller" / "Activation" (also written
    # "seller", "activation") are ordinary words, and on synthetic speech those
    # pushed Whisper into Title Case ("I am a Product Manager with 6 Years…").
    lowercase_words = (
        {m.group(0) for text in texts for m in _TOKEN.finditer(text) if m.group(0).islower()} if _improved() else set()
    )
    ordered += [
        spelling[t] for t, _n in capitalised.most_common() if t in mid_sentence and t not in lowercase_words
    ]

    terms: list[str] = []
    seen: set[str] = set()
    used = 0
    for term in ordered:
        lowered = term.lower()
        if lowered in seen:
            continue
        cost = len(term) + (2 if terms else 0)
        if used + cost > max_chars:
            continue
        seen.add(lowered)
        terms.append(term)
        used += cost
        if len(terms) >= limit:
            break
    return terms


def vocabulary_hint(plan: Any, own: Iterable[str] = ()) -> Optional[str]:
    """The hint as Whisper takes it (comma-separated), or None when there is nothing to say.
    `own`: names the person added themselves (settings `words`); they come first and may use a third of the room."""
    first: list[str] = []
    for name in own:
        if len(", ".join([*first, name])) <= MAX_CHARS // 3 and name.lower() not in {f.lower() for f in first}:
            first.append(name)
    taken = {name.lower() for name in first}
    room = MAX_CHARS - sum(len(name) + 2 for name in first)
    rest = extract_terms(plan, limit=MAX_TERMS - len(first), max_chars=room)
    terms = [*first, *(term for term in rest if term.lower() not in taken)]
    if not terms:
        return None
    # A list with no full stop taught small.en to leave them all out (1 of 4 test
    # answers ended with one, 4 of 4 with it), and the end of a sentence is what
    # tells a finished answer from a pause.
    return ", ".join(terms) + ("." if _improved() else "")


def _load_plan(session_id: str) -> Any:
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewPlan

    with db_session() as s:
        plan = s.scalars(
            select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == session_id).limit(1)
        ).first()
    if isinstance(plan, (str, bytes)):
        plan = json.loads(plan)
    return plan


def session_plan_vocabulary(session_id: str) -> Optional[str]:
    """The hint a session's plan gives, whatever the setting says. For
    `scripts.check_speech`, which exists to try the hint before switching it on."""
    from buddy.services.buddy.coach.pronounce import words_of_session

    return vocabulary_hint(_load_plan(session_id), [write for write, _ in words_of_session(session_id)])


def vocabulary_for_session(session_id: Optional[str]) -> Optional[str]:
    """The hint for one session's answers, or None when BUDDY_WHISPER_VOCABULARY
    is off or the plan gives nothing. One indexed read of the plan row per
    answer; never raises, because a missing hint must not cost the turn."""
    try:
        if not session_id or not get_properties().speech.whisper_vocabulary:
            return None
        return session_plan_vocabulary(session_id)
    except Exception as err:  # noqa: BLE001
        logger.warning("[BuddyStt] vocabulary hint skipped %s", {"sessionId": session_id, "error": str(err)})
        return None
