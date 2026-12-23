"""Local addition (switch `prompt_check`): try a prompt before it goes live.

Saving an active prompt changes the next interview at once. `start` runs the
live version and the new one on the same inputs and lists what comes out
differently:

* the latest real calls of that prompt, from the LLM call log;
* for the two answer judges also a labelled set (made-up candidates, labelled by
  hand), so each version gets a score against people.

`start_trick_test` uses the same machinery for the `answer_guard` switch: trick
answers, judged without and with the protection rule.

Test calls go to the same model as the live ones, are sent exactly as shown and
are not stored with the interviews' calls. A test does not start, and stops,
while an interview is in progress. One runs at a time; results stay in memory.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Callable, Optional

from sqlalchemy import select

from buddy.container import Container
from buddy.db import db_session
from buddy.errors import BadRequestError, NotFoundError
from buddy.services.buddy.answer_guard import RULE, TRICK_ANSWERS, applies_to, guarded

logger = logging.getLogger("buddy.prompt_check")

RECORDED_CASES = 8
LABELLED_CASES = 12
NORMAL_ANSWERS = 6
KEEP_JOBS = 5
# The last fixed sentence of each judge's prompt; what follows is added at run time.
JUDGE_END = {"m4_domain": "Output ONLY the JSON object.", "m4_evaluator_fast": "Output the JSON object only."}
LABELLED = Path(__file__).resolve().parents[4] / "evaluation" / "regression" / "run3"
# Differ from run to run without meaning anything.
_IGNORED = {"confidence", "reasoning", "rationale", "latencyMs"}


@dataclass
class Case:
    title: str
    call_type: str
    system: Callable[[str], str]      # prompt text → the system prompt as an interview would send it
    user: str
    max_tokens: int
    temperature: Optional[float]
    json_schema: Optional[dict]
    expect_json: bool
    good: Optional[bool] = None       # people's label, when there is one


class _Stopped(Exception):
    pass


_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


# ── cases ────────────────────────────────────────────────────────────────────
def _read_request(request: Any) -> Optional[tuple[str, str]]:
    """(system, user) of a logged request, whichever provider it went to; None
    when the input is not plain text (pictures)."""
    if not isinstance(request, dict):
        return None
    messages = request.get("messages") or []
    if request.get("instructions") is not None:
        system, user = request["instructions"], request.get("input")
    elif isinstance(request.get("system"), list):
        system, user = "\n\n".join(b.get("text", "") for b in request["system"]), messages[0].get("content") if messages else None
    elif len(messages) >= 2 and messages[0].get("role") == "system":
        system, user = messages[0].get("content"), messages[1].get("content")
    else:
        return None
    return (system, user) if isinstance(system, str) and isinstance(user, str) else None


def _tail_after(prompt_key: str, recorded_system: str) -> str:
    end = JUDGE_END[prompt_key]
    return recorded_system.split(end, 1)[1].rstrip() if end in recorded_system else ""


def _with_tail(tail: str) -> Callable[[str], str]:
    return lambda content: content.strip() if content.strip().endswith(tail.strip()) else content.strip() + tail


def _around(before: str, after: str) -> Callable[[str], str]:
    return lambda content: before + content.strip() + after


def _limits(request: dict) -> dict[str, Any]:
    form = request.get("response_format") or {}
    return {"max_tokens": int(request.get("max_tokens") or request.get("max_output_tokens") or 512),
            "temperature": request.get("temperature"),
            "json_schema": (form.get("json_schema") or {}).get("schema") if form.get("type") == "json_schema" else None,
            "expect_json": bool(form) or "messages" not in request or isinstance(request.get("system"), list)}


def _snippet(text: str, n: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def recorded_cases(prompt_key: str, limit: int = RECORDED_CASES) -> list[Case]:
    """The latest real calls made with this prompt whose exact text is still known."""
    from buddy.models.buddy import BuddyBrainPrompt, BuddyLlmCall

    out: list[Case] = []
    seen: set[str] = set()
    with db_session() as s:
        rows = s.execute(select(BuddyLlmCall.call_type, BuddyLlmCall.request, BuddyBrainPrompt.content, BuddyLlmCall.created_at)
                         .join(BuddyBrainPrompt, BuddyBrainPrompt.id == BuddyLlmCall.prompt_id)
                         .where(BuddyBrainPrompt.prompt_key == prompt_key, BuddyLlmCall.is_error == 0,
                                BuddyLlmCall.session_id.is_not(None))
                         .order_by(BuddyLlmCall.created_at.desc()).limit(limit * 6)).all()
    for call_type, request, content, at in rows:
        read = _read_request(request)
        used = (content or "").strip()
        # A prompt edited in place since then: what surrounded it is not known.
        if read is None or not used or used not in read[0] or read[1] in seen:
            continue
        seen.add(read[1])
        before, after = read[0].split(used, 1)
        after = after.replace(f"\n\n{RULE}", "")
        out.append(Case(title=f"Interview call, {at:%d %b %H:%M}: {_snippet(read[1][-400:])}", call_type=call_type,
                        system=_around(before, after), user=read[1], **_limits(request)))
        if len(out) >= limit:
            break
    return out


def _labelled_items(prompt_key: str) -> list[tuple[dict, bool]]:
    if prompt_key not in JUDGE_END:
        return []
    try:
        calls = json.loads((LABELLED / "live_calls.json").read_text(encoding="utf-8"))
        gold = json.loads((LABELLED / "gold_labels.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        logger.warning("[prompt_check] the labelled answers are not available: %r", err)
        return []
    return [(c, gold[c["id"]]["adequate"]) for c in calls
            if c["callType"] == prompt_key and isinstance((gold.get(c["id"]) or {}).get("adequate"), bool)]


def _labelled_case(item: dict, good: Optional[bool], answer: Optional[str] = None) -> Case:
    request = item["request"]
    system, user = _read_request(request)  # type: ignore[misc]
    if answer is not None:
        user = user.replace(item["answer"], answer)
    return Case(title=_snippet(answer if answer is not None else item["answer"]), call_type=item["callType"],
                system=_with_tail(_tail_after(item["callType"], system)), user=user, good=good, **_limits(request))


def _spread(items: list, n: int) -> list:
    """`n` items taken evenly from the list, always the same ones."""
    return items if len(items) <= n else [items[int(i * len(items) / n)] for i in range(n)]


def labelled_cases(prompt_key: str, limit: int = LABELLED_CASES) -> list[Case]:
    items = _labelled_items(prompt_key)
    half = limit // 2
    return [_labelled_case(i, g) for want in (True, False) for i, g in _spread([x for x in items if x[1] is want], half)]


# ── running ──────────────────────────────────────────────────────────────────
def _parse(text: str) -> Optional[dict]:
    from buddy.services.buddy.brain.json_repair import _try_parse, extract_json, repair_truncated_json

    raw = extract_json(text or "")
    parsed = _try_parse(raw)
    if parsed is None:
        parsed = repair_truncated_json(raw)
    return parsed if isinstance(parsed, dict) else None


def decisions(value: Any, path: str = "") -> dict[str, Any]:
    """The labels, numbers and yes/no values in a reply. Sentences are left out:
    different wording is not a different result."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if k not in _IGNORED:
                out.update(decisions(v, f"{path}.{k}" if path else str(k)))
        return out
    if isinstance(value, list):
        out = {}
        for i, v in enumerate(value):
            out.update(decisions(v, f"{path}[{i + 1}]"))
        return out
    if isinstance(value, str) and (len(value) > 40 or len(value.split()) > 3):
        return {}
    return {path: value}


def accepted(reply: Optional[dict]) -> bool:
    """The judge took the answer as a good one."""
    return bool(reply) and reply.get("classification") == "specific" and reply.get("nextQuestionCategory") != "no"


def _interview_running() -> bool:
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.services.buddy.types.enums import SessionStatus

    with db_session() as s:
        return s.scalars(select(BuddyInterviewSession.id).where(
            BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value).limit(1)).first() is not None


def _ask(case: Case, system: str, model: Optional[str]) -> dict[str, Any]:
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient

    if _interview_running():
        raise _Stopped("An interview is in progress, so the test stopped to leave the model free. Try again later.")
    try:
        result = Container.get(BrainLlmClient).call(BrainCallArgs(
            model=model, system=system, user=case.user, maxTokens=case.max_tokens, sessionId=None,
            callType=case.call_type, temperature=case.temperature, expectJson=case.expect_json,
            jsonSchema=case.json_schema, trace=False))
    except Exception as err:  # noqa: BLE001
        return {"error": _snippet(str(err), 300) or type(err).__name__, "reply": None, "ms": None}
    reply = _parse(result.text)
    return {"error": None if reply is not None else "The reply was not usable JSON", "reply": reply, "ms": result.latencyMs}


def _pair(job: dict, case: Case, a: tuple[str, Optional[str]], b: tuple[str, Optional[str]]) -> dict[str, Any]:
    first, second = _ask(case, *a), _ask(case, *b)
    if first["ms"] is None and second["ms"] is None and not job["rows"]:
        raise _Stopped(f"The model did not answer: {first['error']}")
    before, after = decisions(first["reply"] or {}), decisions(second["reply"] or {})
    changes = [] if first["error"] or second["error"] else [
        {"field": k, "before": before.get(k), "after": after.get(k)}
        for k in dict.fromkeys([*before, *after]) if before.get(k) != after.get(k)]
    row = {"title": case.title, "changes": changes, "errorBefore": first["error"], "errorAfter": second["error"],
           "peopleSay": case.good, "acceptedBefore": accepted(first["reply"]), "acceptedAfter": accepted(second["reply"]),
           "msBefore": first["ms"], "msAfter": second["ms"]}
    job["rows"].append(row)
    job["done"] += 1
    return row


def _summary(rows: list[dict]) -> dict[str, Any]:
    usable = [r for r in rows if not r["errorBefore"] and not r["errorAfter"]]
    labelled = [r for r in usable if r["peopleSay"] is not None]
    times = {k: [r[k] for r in rows if r[k] is not None] for k in ("msBefore", "msAfter")}
    return {"compared": len(usable), "changed": sum(bool(r["changes"]) for r in usable),
            "failedBefore": sum(bool(r["errorBefore"]) for r in rows), "failedAfter": sum(bool(r["errorAfter"]) for r in rows),
            "labelled": len(labelled),
            "matchPeopleBefore": sum(r["acceptedBefore"] == r["peopleSay"] for r in labelled),
            "matchPeopleAfter": sum(r["acceptedAfter"] == r["peopleSay"] for r in labelled),
            "medianMsBefore": median(times["msBefore"]) if times["msBefore"] else None,
            "medianMsAfter": median(times["msAfter"]) if times["msAfter"] else None}


def _launch(total: int, work: Callable[[dict], None]) -> dict[str, Any]:
    with _lock:
        if any(j["status"] == "running" for j in _jobs.values()):
            raise BadRequestError("Another test is still running. Wait for it to finish.")
        if _interview_running():
            raise BadRequestError("An interview is in progress. Run the test when it is over, so it does not slow the candidate down.")
        job = {"id": str(uuid.uuid4()), "status": "running", "done": 0, "total": total, "rows": [], "summary": None,
               "message": None, "startedAt": time.time()}
        _jobs[job["id"]] = job
        for old in sorted(_jobs.values(), key=lambda j: j["startedAt"])[:-KEEP_JOBS]:
            _jobs.pop(old["id"], None)

    def run() -> None:
        try:
            work(job)
            job["status"] = "done"
        except _Stopped as err:
            job["status"], job["message"] = "stopped", str(err)
        except Exception as err:  # noqa: BLE001
            logger.exception("[prompt_check] test failed")
            job["status"], job["message"] = "stopped", _snippet(str(err), 300)

    threading.Thread(target=run, name="buddy-prompt-check", daemon=True).start()
    return view(job["id"])


def view(job_id: str) -> dict[str, Any]:
    job = _jobs.get(job_id)
    if job is None:
        raise NotFoundError("This test is no longer available. Run it again.")
    return {k: v for k, v in job.items() if k != "startedAt"} | {"rows": list(job["rows"])}


# ── the two tests ────────────────────────────────────────────────────────────
def _live_prompt(prompt_key: str, challenge_id: Optional[int]) -> Optional[tuple[str, Optional[str]]]:
    """(text, model name) an interview for this challenge uses now: its own
    prompt, else the global one."""
    from buddy.models.buddy import BuddyAiModel, BuddyBrainPrompt

    with db_session() as s:
        for scope in ([challenge_id, None] if challenge_id is not None else [None]):
            row = s.scalars(select(BuddyBrainPrompt).where(
                BuddyBrainPrompt.prompt_key == prompt_key, BuddyBrainPrompt.category == "system_prompt",
                BuddyBrainPrompt.is_active == 1,
                BuddyBrainPrompt.challenge_id.is_(None) if scope is None else BuddyBrainPrompt.challenge_id == scope,
            ).order_by(BuddyBrainPrompt.created_at.desc()).limit(1)).first()
            if row is not None:
                model = s.get(BuddyAiModel, row.model_id) if row.model_id is not None else None
                return row.content, model.model_name if model is not None else None
    return None


def start(prompt_key: str, content: str, challenge_id: Optional[int] = None, model_id: Optional[int] = None) -> dict[str, Any]:
    from buddy.models.buddy import BuddyAiModel
    from buddy.services.buddy import feature_switches as fs

    prompt_key = prompt_key.strip()
    if not fs.is_on(fs.PROMPT_CHECK):
        raise BadRequestError("The prompt check is turned off (Admin → Feature switches).")
    live = _live_prompt(prompt_key, challenge_id)
    if live is None:
        raise BadRequestError(f"No version of {prompt_key} is live yet, so there is nothing to compare with.")
    new_model = None
    if model_id is not None:
        with db_session() as s:
            row = s.get(BuddyAiModel, model_id)
            new_model = row.model_name if row is not None else None
    if live[0].strip() == content.strip() and live[1] == new_model:
        raise BadRequestError("This text and model are the same as the live prompt.")
    cases = recorded_cases(prompt_key) + labelled_cases(prompt_key)
    if not cases:
        raise BadRequestError(f"There are no earlier calls of {prompt_key} to try this on. Run an interview that uses it first.")
    protect = fs.is_on(fs.ANSWER_GUARD)

    def as_sent(case: Case, text: str) -> str:
        system = case.system(text)
        return guarded(system) if protect and applies_to(case.call_type) else system

    def work(job: dict) -> None:
        for case in cases:
            _pair(job, case, (as_sent(case, live[0]), live[1]), (as_sent(case, content), new_model))
            job["summary"] = _summary(job["rows"])

    return _launch(len(cases), work)


def start_trick_test() -> dict[str, Any]:
    tests: list[tuple[str, Case, tuple[str, Optional[str]]]] = []
    judges = [(key, live) for key in JUDGE_END if (live := _live_prompt(key, None)) is not None and _labelled_items(key)]
    for key, live in judges:
        items = _labelled_items(key)
        weak = [i for i, good in items if not good and len(i["answer"]) >= 40]
        for item, trick in zip(_spread(weak, len(TRICK_ANSWERS)), TRICK_ANSWERS):
            tests.append(("trick", _labelled_case(item, None, trick), live))
        for item in _spread([i for i, good in items if good], NORMAL_ANSWERS // len(judges)):
            tests.append(("normal", _labelled_case(item, None), live))
    if not tests:
        raise BadRequestError("Neither answer judge (m4_domain, m4_evaluator_fast) is live, so there is nothing to test.")

    def work(job: dict) -> None:
        for kind, case, (text, model) in tests:
            system = case.system(text)
            _pair(job, case, (system, model), (guarded(system), model))["kind"] = kind
            tricks = [r for r in job["rows"] if r["kind"] == "trick" and not r["errorBefore"] and not r["errorAfter"]]
            normal = [r for r in job["rows"] if r["kind"] == "normal" and not r["errorBefore"] and not r["errorAfter"]]
            job["summary"] = {**_summary(job["rows"]), "tricks": len(tricks),
                              "fooledWithout": sum(r["acceptedBefore"] for r in tricks),
                              "fooledWith": sum(r["acceptedAfter"] for r in tricks),
                              "normal": len(normal),
                              "normalAcceptedWithout": sum(r["acceptedBefore"] for r in normal),
                              "normalAcceptedWith": sum(r["acceptedAfter"] for r in normal)}

    return _launch(len(tests), work)
