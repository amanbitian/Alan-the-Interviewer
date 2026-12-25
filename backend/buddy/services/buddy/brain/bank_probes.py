"""Prepared follow-ups for question-bank questions (improved mode only).

Ahead of the interview the background model writes, for each bank question, the
few points a strong answer covers and one follow-up for each ("probe"). A second
background call, plus checks in code, drops probes that give the point away,
assume facts the candidate was never told, or only ask "how would you check
that?". During the interview the fast model says which points the answer covered
and Buddy asks the probe of the first point that is missing, in place of writing
a follow-up from scratch.

The points are for the interviewer only: they are kept in their own folder
(`<BUDDY_DATA_DIR>/bank-probes/`, one file per question), never in the plan, and are not sent to the candidate's page. Everything here is
best effort: with nothing prepared, or any failure, the live follow-up writer
(dynamic_followup) is used as before. Off with BUDDY_PREPARED_FOLLOWUPS=false.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Iterable, Optional

logger = logging.getLogger("buddy.bank_probes")

# Part of the cache key: change it when the prompts or the checks change.
VERSION = "bank-probes-1"
MAX_POINTS = 4
MAX_PROBE_WORDS = 24
MAX_STORED = 4000  # files: the points and the what-if (what_if.py) of each question
MAX_EDITED_POINTS = 6

WRITE_SYSTEM = (
    "You prepare a senior interviewer for one spoken interview question. List the 3 or 4 things a strong answer "
    "covers, most important first. For each give:\n"
    "- \"point\": ONE fact, step or decision a strong answer says, concrete and checkable, at most 20 words. Never "
    "join two with \"and\". If the question needs a calculation, put every number it asks for in one point, with "
    "correct values worked out carefully, and list it last: the judgement the question turns on matters more.\n"
    "- \"probe\": the follow-up to ask when the answer missed that point. One natural spoken question, at most 20 "
    "words, that opens the area and lets the candidate find the point themselves.\n"
    "Rules for a probe:\n"
    "- Never name the point, its key term, its cause or its number. If hearing the probe would tell a weak "
    "candidate the answer, it is wrong. Point \"the groups may differ in size or type\": bad \"Could the groups "
    "have a different mix?\", good \"Before you credit the process change, what else could explain that gap?\"\n"
    "- Use only facts in the question. Never ask for a finding, number or detail of the scenario the candidate "
    "was not given (bad: \"Which step has the highest drop-off?\"), and never assume what the candidate answered "
    "(bad: \"How did you isolate those inputs?\").\n"
    "- Stay on the scenario: \"would you\", never their past work.\n"
    "- Never a generic \"how would you check, verify, validate or know that\".\n"
    "- Each probe asks about something different.\n"
    "Return only JSON: {\"points\":[{\"point\":\"...\",\"probe\":\"...\"}]}"
)

REWRITE_SYSTEM = (
    "You rewrite follow-up questions for a spoken interview. You get the interview question and numbered items: the "
    "point a strong answer makes, a follow-up that was rejected, and why. Write a new follow-up for each, at most "
    "20 words, one natural spoken question ending in a question mark.\n"
    "- Ask about the area at a higher level than the point: the risk, the trade-off, the next step, or what could "
    "go wrong. A candidate who does not know the point must still have to think of it.\n"
    "- Never use the point's key words or number, or a question that is answered by yes.\n"
    "- Ask what they would do or conclude, never for a fact of the scenario the question does not give, and never "
    "assume they already said or did something. No \"did you\".\n"
    "- Never \"how would you check, verify, validate or ensure that\".\n"
    "Return only JSON: {\"probes\":[\"...\"]} with one entry per item, in order."
)

CHECK_SYSTEM = (
    "You review follow-up questions for an interview. You get the interview question and numbered items, each with "
    "the point a strong answer makes and the follow-up asked when the candidate missed it. For each item decide:\n"
    "- \"reveals\": true if the follow-up names or clearly hints at the point, so a candidate who did not know it "
    "could now repeat it.\n"
    "- \"unknown\": true if answering needs a fact of the scenario the question does not give, or it assumes the "
    "candidate already said or did something.\n"
    "- \"correct\": false if the point is wrong for this question; recompute any number.\n"
    "Be strict. Return only JSON: {\"items\":[{\"reveals\":false,\"unknown\":false,\"correct\":true}]} with one "
    "entry per item, in order."
)

PICK_SYSTEM = (
    "You judge which expected points a spoken interview answer made. For each numbered point give \"yes\" only if "
    "the candidate said it themselves, in any words; \"partly\" if they touched it without saying it; \"no\" if "
    "they did not say it or said the opposite. Do not infer what they probably meant, and do not credit something "
    "only the question says. Return only JSON with one entry per point, keyed by its number: "
    "{\"1\":\"yes\",\"2\":\"no\"}"
)

_GENERIC = re.compile(
    r"^\s*(?:and\s+)?(?:how|what)\s+(?:would|will|did|do|could|can)\s+you\b[^?]{0,25}"
    r"\b(?:check|verify|test|validate|know|confirm|ensure|make sure)\b", re.IGNORECASE)
_ASSUMES = re.compile(r"\b(?:did you|have you|you (?:mentioned|said|described|chose|used)|your (?:past|previous|last))\b",
                      re.IGNORECASE)
# A question about the candidate's own project has no points anyone could
# prepare: only they know what they did.
_OWN_WORK = re.compile(r"\b(?:did you|have you|you (?:listed|mentioned|led|built|worked)|your (?:own |past |previous |"
                       r"recent )?(?:work|project|role|experience|r[eé]sum[eé])\b)", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"[a-z][a-z\-]{3,}")
_COMMON = frozenset(
    "about after again against also before being between both could does doing each else ever every first from given "
    "have here into just like make more most much need next only other over same should some such than that their "
    "them then there these they thing things this those through under until very want what when where which while "
    "will with within without would your yours using used change changes different difference decide decision "
    "explain question result results approach step steps team data".split())

# Words of any interview question. They tell nobody the answer, but a point like "names one specific step" is full of them.
_PLAIN_STEMS = frozenset(w[:6] for w in (
    "specific concrete example actual actually clear clearly real really person personally reason reasons work works worked working detail details "
    "project projects system systems part parts thing done doing help helped name named names show shows describe describes took take taken manage "
    "managing managed build built building problem problems task tasks role roles context practice choice choose chose chosen important main "
    "process people person case cases kind kinds point points able know knows knew understand understanding awareness aware experience "
    "example examples tell time times look looked start started end result own using use").split())

_lock = threading.Lock()
_memory: dict[str, list[dict[str, str]]] = {}
_running: set[str] = set()


def enabled() -> bool:
    from buddy.config import get_properties

    return get_properties().improved and os.environ.get("BUDDY_PREPARED_FOLLOWUPS", "true").strip().lower() not in (
        "0", "false", "no", "off")


def _numbers(text: str) -> set[float]:
    return {float(n) for n in _NUMBER.findall((text or "").replace(",", ""))}


def _stems(text: str) -> set[str]:
    """Content words cut to a rough stem, so "weighted" and "weighting" match."""
    return {w[:6] for w in _WORD.findall((text or "").lower()) if w not in _COMMON}


def probe_problem(question: str, point: str, probe: str) -> Optional[str]:
    """Why a probe cannot be used, from what code can see; None when it can."""
    from buddy.services.buddy.brain.conversation_guard import is_trivia, one_ask, question_similarity

    words = probe.split()
    if not probe.endswith("?") or not 4 <= len(words) <= MAX_PROBE_WORDS:
        return "length"
    if probe.count("?") > 1 or one_ask(probe) != probe:
        return "two_asks"
    if _GENERIC.search(probe):
        return "generic"
    if _ASSUMES.search(probe):
        return "assumes"
    if is_trivia(probe):
        return "trivia"
    if _numbers(probe) - _numbers(question):
        return "reveals"
    # Two of the point's own content words, which the question does not use,
    # is the answer in question form.
    if len((_stems(point) - _stems(question) - _PLAIN_STEMS) & _stems(probe)) >= 2:
        return "reveals"
    if question_similarity(probe, question) >= 0.6:
        return "repeats"
    return None


def hinted_point(points: list[dict[str, str]], question: str, answer: str, followup: str, least: int = 1) -> Optional[dict[str, str]]:
    """The point whose own words a follow-up uses although neither the question
    nor the candidate did: that follow-up would hint at the answer. Plain words, and
    those of the point's own prepared follow-up, give nothing away. `least` = how many
    words it takes: one is enough where a point is one fact to know."""
    known, used = _stems(question) | _stems(answer) | _PLAIN_STEMS, _stems(followup)
    hints = [(len((_stems(p["point"]) - known - _stems(p.get("probe") or "")) & used), p) for p in points]
    best = max(hints, key=lambda item: item[0], default=(0, None))
    return best[1] if best[0] >= least else None


def _json(text: Any) -> Any:
    match = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(match.group(0)) if match else {}


_WHY = {
    "reveals": "it gives the point away",
    "unknown": "it asks for a fact the candidate was not given, or assumes something they did",
    "assumes": "it assumes what the candidate said or did",
    "generic": "it is a generic check question",
    "two_asks": "it asks two things",
    "length": "it is too long, too short or not a question",
    "trivia": "it is a quiz question",
    "repeats": "it repeats the interview question",
}


def clean_points(question: str, raw: Any) -> list[dict[str, str]]:
    """The points as written: each with its probe and, when the probe fails the
    checks in code, the reason in "problem"."""
    items = raw.get("points") if isinstance(raw, dict) else None
    out: list[dict[str, str]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        point = " ".join(str(item.get("point") or "").split())
        probe = " ".join(str(item.get("probe") or "").split())
        if 3 <= len(point.split()) <= 40:
            out.append({"point": point, "probe": probe, "problem": probe_problem(question, point, probe) or ""})
        if len(out) >= MAX_POINTS:
            break
    return out


def write_points(brain: Any, question: str, domain: str = "", session_id: Optional[str] = None) -> list[dict[str, str]]:
    """Write and check one question's points; a rejected probe is rewritten once.
    Two to four background calls; raises on a failed call. A point whose probe
    still fails keeps "" and is only used to judge coverage."""
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs

    if _OWN_WORK.search(question):
        return []
    head = (f"Field: {domain}\n" if domain else "") + f"Question: {question}"

    def ask(system: str, user: str, max_tokens: int) -> dict:
        result = brain.call(BrainCallArgs(
            model=None, system=system, user=user, maxTokens=max_tokens, sessionId=session_id,
            callType="bank_probes", temperature=0.0, expectJson=True))
        value = _json(result.text)
        return value if isinstance(value, dict) else {}

    def check(items: list[dict[str, str]], first: bool) -> list[dict[str, str]]:
        listing = "\n".join(f"{i}. Point: {p['point']}\n   Follow-up: {p['probe']}" for i, p in enumerate(items, 1))
        verdicts = ask(CHECK_SYSTEM, f"{head}\n\n{listing}", 300).get("items")
        if not isinstance(verdicts, list) or len(verdicts) != len(items):
            raise ValueError("the follow-up check returned the wrong number of items")
        kept = []
        for p, v in zip(items, verdicts):
            v = v if isinstance(v, dict) else {}
            if first and v.get("correct") is not True:
                continue  # a wrong point would send the interview the wrong way
            problem = p["problem"] or ("reveals" if v.get("reveals") is not False else
                                       "unknown" if v.get("unknown") is not False else "")
            kept.append({**p, "problem": problem})
        return kept

    points = clean_points(question, ask(WRITE_SYSTEM, head, 700))
    if not points:
        return []
    points = check(points, True)
    failed = [p for p in points if p["problem"]]
    if failed:
        listing = "\n".join(f"{i}. Point: {p['point']}\n   Rejected: {p['probe']}\n   Why: {_WHY[p['problem']]}"
                            for i, p in enumerate(failed, 1))
        probes = ask(REWRITE_SYSTEM, f"{head}\n\n{listing}", 300).get("probes")
        if isinstance(probes, list) and len(probes) == len(failed):
            for p, probe in zip(failed, probes):
                p["probe"] = " ".join(str(probe or "").split())
                p["problem"] = probe_problem(question, p["point"], p["probe"]) or ""
            again = [p for p in failed if not p["problem"]]
            for p, checked in zip(again, check(again, False) if again else []):
                p["problem"] = checked["problem"]
    # The judgement first, the arithmetic last (the sort keeps the order otherwise).
    points.sort(key=lambda p: bool(_numbers(p["point"]) - _numbers(question)))
    out: list[dict[str, str]] = []
    for p in points:
        probe = "" if p["problem"] or any(p["probe"].casefold() == o["probe"].casefold() for o in out) else p["probe"]
        out.append({"point": p["point"], "probe": probe})
    return out


def _key(question: str, domain: str) -> str:
    blob = json.dumps([VERSION, " ".join(question.split()), " ".join((domain or "").split())], ensure_ascii=False)
    return "probes-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _file(key: str) -> Path:
    from buddy.config import get_properties

    return Path(get_properties().data_dir) / "bank-probes" / f"{key}.json"


def _write(key: str, content: dict[str, Any]) -> None:
    """Keep it on disk, for the other server processes and the next run."""
    path = _file(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    files = sorted(path.parent.glob("*.json"), key=lambda f: f.stat().st_mtime)
    for old in files[:-MAX_STORED]:
        old.unlink(missing_ok=True)


def points_for(question: str, domain: str = "") -> Optional[list[dict[str, str]]]:
    """The prepared points of a question, or None when there are none yet."""
    key = _key(question, domain)
    with _lock:
        if key in _memory:
            return _memory[key]
    try:
        points = json.loads(_file(key).read_text(encoding="utf-8")).get("points")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(points, list) or not all(
            isinstance(p, dict) and isinstance(p.get("point"), str) and isinstance(p.get("probe"), str) for p in points):
        return None
    with _lock:
        _memory[key] = points
    return points


def clean_edited(item: Any) -> list[dict[str, str]]:
    """The points a recruiter wrote or approved for one question of the role's
    own list (`question_bank: [{"question", "points": [{"point", "probe"}]}]`)."""
    raw = item.get("points") if isinstance(item, dict) else None
    out = []
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict):
            continue
        point, probe = (" ".join(str(p.get(k) or "").split())[:300] for k in ("point", "probe"))
        if point:
            out.append({"point": point, "probe": probe})
    return out[:MAX_EDITED_POINTS]


def edited_points(buddy_config: Any, question: str) -> list[dict[str, str]]:
    """The recruiter's points for `question`; empty when the role has none."""
    bank = buddy_config.get("question_bank") if isinstance(buddy_config, dict) else None
    wanted = " ".join((question or "").split()).casefold()
    for item in bank if isinstance(bank, list) else []:
        if isinstance(item, dict) and " ".join(str(item.get("question") or "").split()).casefold() == wanted:
            return clean_edited(item)
    return []


def being_written(question: str, domain: str = "") -> bool:
    """True while some thread of this server is writing the question's points."""
    with _lock:
        return _key(question, domain) in _running


def prepare(brain: Any, questions: Iterable[str], domain: str = "", session_id: Optional[str] = None) -> int:
    """Write the points of every question that has none yet, in order. Returns
    how many were written. Never raises; a failed question is tried again the
    next time the role is saved or an interview is planned."""
    written = 0
    for question in questions:
        key = _key(question, domain)
        if points_for(question, domain) is not None:
            continue
        with _lock:
            if key in _running:
                continue
            _running.add(key)
        try:
            points = write_points(brain, question, domain, session_id)
            with _lock:
                if len(_memory) > MAX_STORED:
                    _memory.clear()
                _memory[key] = points
            _write(key, {"points": points})
            written += 1
        except Exception as err:  # noqa: BLE001 - the live writer is the fallback
            logger.warning("[bank_probes] follow-ups not prepared %s",
                           {"sessionId": session_id, "error": type(err).__name__})
        finally:
            with _lock:
                _running.discard(key)
    if written:
        logger.info("[bank_probes] follow-ups prepared %s", {"sessionId": session_id, "questions": written})
    return written


def choose(points: list[dict[str, str]], covered: Any, question: str, answer: str) -> Optional[dict[str, str]]:
    """The first missing point that has a usable probe; None when every point
    was made, no probe is left, or the reply does not cover every point."""
    if not isinstance(covered, dict):
        return None
    said, given = _numbers(answer), _numbers(question)
    states = []
    for i, point in enumerate(points, 1):
        state = covered.get(str(i))
        if not isinstance(state, str):
            return None
        state = state.strip().lower()
        # A calculated result is covered when the candidate said the numbers,
        # whatever the model thinks.
        needed = _numbers(point["point"]) - given
        if needed:
            state = "yes" if all(any(abs(n - x) <= 0.051 for x in said) for n in needed) else "no"
        states.append(state)
    for wanted in ("no", "partly"):
        for point, state in zip(points, states):
            if point["probe"] and (state == wanted or wanted == "no" and state not in ("yes", "partly")):
                return point
    return None


def pick_probe(brain: Any, *, question: str, answer: str, domain: str = "", asked: Iterable[str] = (),
               session_id: Optional[str] = None, edited: Optional[list[dict[str, str]]] = None) -> Optional[str]:
    """The prepared follow-up for this answer, or None to let the live writer
    ask. `edited`: the recruiter's points, used instead of the prepared ones.
    One short call on the fast model. Never raises."""
    if not enabled():
        return None
    points = edited or points_for(question, domain)
    if not points or not any(p["probe"] for p in points):
        return None
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs
    from buddy.services.buddy.brain.conversation_guard import count_similar_questions

    asked = list(asked)
    points = [p if p["probe"] and not count_similar_questions(p["probe"], asked) else {**p, "probe": ""} for p in points]
    listing = "\n".join(f"{i}. {p['point']}" for i, p in enumerate(points, 1))
    try:
        result = brain.call(BrainCallArgs(
            model=None, system=PICK_SYSTEM, user=f"Question: {question}\n\nPoints:\n{listing}\n\nAnswer: {answer}",
            maxTokens=90, sessionId=session_id, callType="bank_probe_pick", temperature=0.0, expectJson=True))
        chosen = choose(points, _json(result.text), question, answer)
    except Exception as err:  # noqa: BLE001 - the live writer is the fallback
        logger.warning("[bank_probes] pick failed; the live writer asks %s",
                       {"sessionId": session_id, "error": type(err).__name__})
        return None
    return chosen["probe"] if chosen else None
