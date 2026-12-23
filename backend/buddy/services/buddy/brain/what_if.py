"""One "what if" per question-bank question, asked after a good answer (improved
mode only).

A good first answer used to end the question, so a rehearsed one was never
tested. Ahead of the interview the background model writes a follow-up that
changes one condition of the case, so that the usual answer no longer works as
it is; a second call and checks in code drop the ones that change nothing,
cannot be answered or assume what the candidate said. During the interview code
alone decides whether to ask it (no model call, no extra wait): after a good
first answer, at most MAX_ASKED times, spread over the interview.

The answers never change a question's score; the report says how they held up.
A recruiter can write their own in the role form (`whatIf` on a question of the
role's list; an empty text means none for that question). Off with
BUDDY_STRONG_FOLLOWUPS=false.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from typing import Any, Iterable, Optional

from buddy.services.buddy.brain import bank_probes

logger = logging.getLogger("buddy.what_if")

# Part of the file name: change it when the prompts or the checks change.
VERSION = "what-if-1"
MAX_ASKED = 3
QUESTIONS_PER_WHAT_IF = 4
MAX_WORDS = 30
BRANCH = "what_if"  # `branch_fired` of the good answer it follows

WRITE_SYSTEM = (
    "You prepare a senior interviewer for one spoken interview question. A candidate has just given a good, standard "
    "answer. Write 3 follow-ups that each change ONE condition of the case, so that the standard answer no longer "
    "works as it is and the candidate has to think again. They separate someone who understands from someone who "
    "learned the answer by heart.\n"
    "For each give:\n"
    "- \"question\": one natural spoken question, at most 25 words, that states the new condition and asks what they "
    "would do or change. Start with \"What if\", \"Suppose\" or \"Now\".\n"
    "- \"changes\": what a strong candidate would now do differently, at most 20 words.\n"
    "Rules:\n"
    "- The new condition must be realistic, belong to this case, and force a different decision, not just more care "
    "or more communication.\n"
    "- It must make sense whatever the candidate answered. Never say \"your plan\", \"your approach\" or \"you said\".\n"
    "- State everything they need to know; never ask for a calculation or for a fact they were not given.\n"
    "- Never hint at what to do about it.\n"
    "- Change a different condition each time: for example time, people, access, data, scale or who disagrees.\n"
    "Return only JSON: {\"items\":[{\"question\":\"...\",\"changes\":\"...\"}]}"
)

CHECK_SYSTEM = (
    "You review follow-ups for a spoken interview. Each changes one condition of the interview question and is asked "
    "after a good answer. For each numbered item decide:\n"
    "- \"different\": true only if a good answer to the original question would no longer be enough and a strong "
    "candidate would have to decide something new.\n"
    "- \"answerable\": false if it needs a fact that is not given, or assumes what the candidate said or did.\n"
    "- \"realistic\": false if it contradicts the question or would not happen in this job.\n"
    "- \"hints\": true if it tells the candidate what to do.\n"
    "Be strict. Return only JSON: {\"items\":[{\"different\":true,\"answerable\":true,\"realistic\":true,"
    "\"hints\":false}]} with one entry per item, in order."
)

# The normal 1-5 answer score cannot judge this: on 22 recorded answers it rated
# a reply that only repeated the first answer higher than one that adapted.
JUDGE_SYSTEM = (
    "An interview candidate gave a good answer to a question. The interviewer then changed one condition. Decide "
    "whether the reply deals with the new condition. You are not scoring how complete or polished it is.\n"
    "- \"yes\": it says what they would decide, change or conclude because of the new condition, and that is sensible "
    "for it. Saying with a sound reason that nothing changes is also \"yes\".\n"
    "- \"partly\": it recognises the new condition, but what they would do about it is vague or does not solve it.\n"
    "- \"no\": it ignores the new condition, repeats the first answer in the same or other words, or does something "
    "that fails under it.\n"
    "If the first answer had already dealt with exactly this condition, repeating that part is \"yes\".\n"
    "Return only JSON: {\"handled\":\"yes\"}"
)

_REFERS_BACK = re.compile(r"\b(?:your|that|this) (?:plan|approach|answer|solution|method|suggestion|proposal)\b", re.IGNORECASE)

_lock = threading.Lock()
_memory: dict[str, str] = {}
_running: set[str] = set()


def enabled() -> bool:
    return bank_probes.enabled() and os.environ.get("BUDDY_STRONG_FOLLOWUPS", "true").strip().lower() not in (
        "0", "false", "no", "off")


def problem(question: str, what_if: str) -> Optional[str]:
    """Why a what-if cannot be used, from what code can see; None when it can."""
    from buddy.services.buddy.brain.conversation_guard import clean_spoken_line, is_trivia, one_ask, question_similarity
    from buddy.services.buddy.brain.tone_gate import apply_tone_gate

    if not what_if.endswith("?") or not 6 <= len(what_if.split()) <= MAX_WORDS:
        return "length"
    if what_if.count("?") > 1 or one_ask(what_if) != what_if:
        return "two_asks"
    if bank_probes._ASSUMES.search(what_if) or _REFERS_BACK.search(what_if):
        return "assumes"
    if is_trivia(what_if):
        return "trivia"
    if question_similarity(what_if, question) >= 0.6:
        return "repeats"
    if clean_spoken_line(what_if)[0] != what_if or apply_tone_gate(what_if)["question"] != what_if:
        return "wording"
    return None


def write(brain: Any, question: str, domain: str = "", session_id: Optional[str] = None) -> str:
    """The question's what-if, or "" when none passes the checks. Two background
    calls; raises on a failed call."""
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs

    if bank_probes._OWN_WORK.search(question):
        return ""  # only they know what they did, so nothing can be changed ahead
    head = (f"Field: {domain}\n" if domain else "") + f"Question: {question}"

    def ask(system: str, user: str, max_tokens: int) -> list:
        result = brain.call(BrainCallArgs(
            model=None, system=system, user=user, maxTokens=max_tokens, sessionId=session_id,
            callType="bank_what_if", temperature=0.0, expectJson=True))
        value = bank_probes._json(result.text)
        items = value.get("items") if isinstance(value, dict) else None
        if not isinstance(items, list):
            raise ValueError("the reply has no items")
        return items

    items = []
    for item in ask(WRITE_SYSTEM, head, 500):
        text = " ".join(str(item.get("question") or "").split()) if isinstance(item, dict) else ""
        if text and problem(question, text) is None:
            items.append((text, " ".join(str(item.get("changes") or "").split())))
    if not items:
        return ""
    listing = "\n".join(f"{i}. Follow-up: {text}\n   A strong candidate would now: {changes}"
                        for i, (text, changes) in enumerate(items, 1))
    verdicts = ask(CHECK_SYSTEM, f"{head}\n\n{listing}", 250)
    if len(verdicts) != len(items):
        raise ValueError("the check returned the wrong number of items")
    for (text, _), v in zip(items, verdicts):
        if isinstance(v, dict) and v.get("hints") is False and all(
                v.get(k) is True for k in ("different", "answerable", "realistic")):
            return text
    return ""


def _key(question: str, domain: str) -> str:
    return bank_probes._key(question, domain).replace("probes-", f"{VERSION}-", 1)


def for_question(question: str, domain: str = "") -> Optional[str]:
    """The prepared what-if, "" when none passed, None when not written yet."""
    key = _key(question, domain)
    with _lock:
        if key in _memory:
            return _memory[key]
    try:
        text = json.loads(bank_probes._file(key).read_text(encoding="utf-8")).get("whatIf")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(text, str):
        return None
    with _lock:
        _memory[key] = text
    return text


def edited(buddy_config: Any, question: str) -> Optional[str]:
    """The recruiter's own what-if for `question`; "" = none wanted, None = not set."""
    bank = buddy_config.get("question_bank") if isinstance(buddy_config, dict) else None
    wanted = " ".join((question or "").split()).casefold()
    for item in bank if isinstance(bank, list) else []:
        if isinstance(item, dict) and " ".join(str(item.get("question") or "").split()).casefold() == wanted:
            text = item.get("whatIf")
            return " ".join(text.split())[:300] if isinstance(text, str) else None
    return None


def being_written(question: str, domain: str = "") -> bool:
    with _lock:
        return _key(question, domain) in _running


def prepare(brain: Any, questions: Iterable[str], domain: str = "", session_id: Optional[str] = None) -> int:
    """Write the what-if of every question that has none yet. Never raises; a
    failed one is tried again the next time the role is saved or planned."""
    written = 0
    for question in questions if enabled() else ():
        key = _key(question, domain)
        if for_question(question, domain) is not None:
            continue
        with _lock:
            if key in _running:
                continue
            _running.add(key)
        try:
            text = write(brain, question, domain, session_id)
            with _lock:
                if len(_memory) > bank_probes.MAX_STORED:
                    _memory.clear()
                _memory[key] = text
            bank_probes._write(key, {"whatIf": text})
            written += 1
        except Exception as err:  # noqa: BLE001 - the interview simply moves on
            logger.warning("[what_if] not prepared %s", {"sessionId": session_id, "error": type(err).__name__})
        finally:
            with _lock:
                _running.discard(key)
    return written


def prepare_role(brain: Any, questions: Iterable[str], buddy_config: Any, domain: str = "",
                 session_id: Optional[str] = None) -> None:
    """Everything a role's questions still need that the recruiter did not write
    themselves: the points first (they matter more), then the what-ifs."""
    questions = list(questions)
    bank_probes.prepare(brain, [q for q in questions if not bank_probes.edited_points(buddy_config, q)], domain, session_id)
    prepare(brain, [q for q in questions if edited(buddy_config, q) is None], domain, session_id)


def prepare_role_in_background(brain: Any, questions: Iterable[str], buddy_config: Any, domain: str = "",
                               session_id: Optional[str] = None) -> None:
    """`prepare_role` on its own thread, so a session start never waits."""
    if not bank_probes.enabled():
        return
    todo = [q for q in questions
            if not bank_probes.edited_points(buddy_config, q) and bank_probes.points_for(q, domain) is None
            or enabled() and edited(buddy_config, q) is None and for_question(q, domain) is None]
    if todo:
        threading.Thread(target=prepare_role, args=(brain, todo, buddy_config, domain, session_id), daemon=True).start()


def due(position: int, total: int, asked: int) -> bool:
    """Whether a good answer to bank question `position` (from 0) of `total` is
    one to test, with `asked` what-ifs so far: one for every
    QUESTIONS_PER_WHAT_IF questions, at most MAX_ASKED, spread over them."""
    limit = min(MAX_ASKED, max(1, total // QUESTIONS_PER_WHAT_IF))
    return asked < limit and position * limit >= asked * total


def already_covered(question: str, what_if: str, answer: str) -> bool:
    """The answer already talks about the new condition: at least two, and at
    least half, of the words it adds to the question."""
    new = bank_probes._stems(what_if) - bank_probes._stems(question)
    said = new & bank_probes._stems(answer)
    return len(said) >= 2 and len(said) * 2 >= len(new)


def pick(question: str, answer: str, *, domain: str = "", buddy_config: Any = None,
         asked: Iterable[str] = ()) -> Optional[str]:
    """The what-if to ask after this good answer, or None. No model call."""
    from buddy.services.buddy.brain.conversation_guard import count_similar_questions

    if not enabled():
        return None
    own = edited(buddy_config, question)
    text = own if own is not None else for_question(question, domain)
    if not text or already_covered(question, text, answer) or count_similar_questions(text, list(asked)):
        return None
    return text


def judge(brain: Any, *, question: str, first: str, what_if: str, reply: str,
          session_id: Optional[str] = None) -> Optional[str]:
    """Whether the reply dealt with the new condition: "yes", "partly" or "no";
    None when the model did not say. One background call after the interview."""
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs

    try:
        result = brain.call(BrainCallArgs(
            model=None, system=JUDGE_SYSTEM, maxTokens=80, sessionId=session_id, callType="bank_what_if",
            user=f"Question: {question}\nFirst answer: {first}\nNew condition: {what_if}\nReply: {reply}",
            temperature=0.0, expectJson=True))
        value = bank_probes._json(result.text)
        handled = str(value.get("handled") or "").strip().lower() if isinstance(value, dict) else ""
        return handled if handled in ("yes", "partly", "no") else None
    except Exception as err:  # noqa: BLE001 - reported as not judged
        logger.warning("[what_if] reply not judged %s", {"sessionId": session_id, "error": type(err).__name__})
        return None


def results(brain: Any, answers: list[dict[str, Any]], session_id: Optional[str] = None) -> list[dict[str, Any]]:
    """How each what-if was answered, from the bank answers in order
    (domain_scoring_pipeline). A reply that says nothing ("I don't know", an
    earlier answer again) is a "no" without asking the model."""
    out: dict[str, dict[str, Any]] = {}
    first: dict[str, str] = {}
    for a in answers:
        sid = a["stageId"]
        if not a.get("whatIf"):
            first.setdefault(sid, a["answer"])
            continue
        if a["nonAnswer"]:
            handled: Optional[str] = "no"
        else:
            handled = judge(brain, question=a["bankQuestion"], first=first.get(sid, ""), what_if=a["question"],
                            reply=a["answer"], session_id=session_id)
        if sid not in out or handled not in (None, "no"):  # asked again after a repeated answer: the better reply counts
            out[sid] = {"stageId": sid, "question": a["question"], "turn": a["turn"], "handled": handled}
    return list(out.values())
