"""The role form's view of a job's questions (improved mode, domain track): the
question list, written from the job description or the recruiter's own, with the
expected points and follow-ups of each (bank_probes.py).

Writing them takes the background model a minute or two, so a request only
starts the work on a thread and reports what is ready; the form asks again
until the status is no longer "writing". Nothing is saved here: the recruiter's
edits are saved with the role, as its own `question_bank` list.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from typing import Any, Optional

from buddy.services.buddy.brain import bank_probes, what_if
from buddy.services.buddy.brain.question_bank import question_bank

logger = logging.getLogger("buddy.question_review")

_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}  # request -> {"running": bool, "bank": [...]}


def _unavailable(reason: str) -> dict[str, Any]:
    return {"status": "unavailable", "reason": reason, "questions": []}


def review(buddy_config: dict[str, Any], job_description: Optional[str], *, start: bool) -> dict[str, Any]:
    """{"status": "idle" | "writing" | "ready" | "failed" | "unavailable",
    "questions": [{"question", "competency", "points": [...] | null, "whatIf": str | null}]}."""
    from buddy.config import get_properties
    from buddy.services.buddy.brain.plan_generator import PlanGenerator

    if not get_properties().improved:
        return _unavailable("mode")
    domain = buddy_config.get("domain_interview")
    if not isinstance(domain, dict) or not str(domain.get("domain") or "").strip():
        return _unavailable("domain")
    auto = buddy_config.get("question_bank") == "auto"
    own = question_bank(buddy_config)
    if auto and not (job_description or "").strip():
        return _unavailable("jobDescription")
    if not auto and not own:
        return _unavailable("questions")

    field = str(domain.get("domain"))
    request = {"auto": auto, "domain": field, "own": [q["question"] for q in own], "jd": (job_description or "").strip() if auto else "",
               "count": buddy_config.get("question_bank_count"), "tuning": buddy_config.get("interview_tuning")}
    job_id = hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    with _lock:
        job = dict(_jobs.get(job_id) or {})
    planner = PlanGenerator()
    bank = own or job.get("bank") or ([] if job.get("running") else planner.cached_auto_bank(
        job_description, domain, buddy_config))

    def points(question: str) -> Optional[list[dict[str, str]]]:
        return bank_probes.edited_points(buddy_config, question) or bank_probes.points_for(question, field)

    def condition(question: str) -> Optional[str]:
        own_text = what_if.edited(buddy_config, question)
        return own_text if own_text is not None else what_if.for_question(question, field)

    questions = [{"question": q["question"], "competency": q.get("competency") or "", "points": points(q["question"]),
                  "whatIf": condition(q["question"])} for q in bank]
    complete = bool(bank) and (not bank_probes.enabled() or all(q["points"] is not None for q in questions)
                                   and (not what_if.enabled() or all(q["whatIf"] is not None for q in questions)))
    # A save of this role may be writing the same points on its own thread.
    busy = job.get("running") or any(
        bank_probes.being_written(q["question"], field) or what_if.being_written(q["question"], field) for q in bank)
    status = "ready" if complete and not job.get("running") else "writing" if busy else "failed" if job else "idle"

    if start and status in ("idle", "failed"):
        with _lock:
            if len(_jobs) > 200:
                for key in [k for k, v in _jobs.items() if not v.get("running")]:
                    del _jobs[key]
            begin = not (_jobs.get(job_id) or {}).get("running")
            if begin:
                _jobs[job_id] = {"running": True, "bank": bank}
        if begin:
            threading.Thread(target=_write, args=(job_id, planner, buddy_config, domain, job_description, bank),
                             daemon=True).start()
        status = "writing"
    return {"status": status, "questions": questions}


def _write(job_id: str, planner: Any, buddy_config: dict, domain: dict, job_description: Optional[str],
           bank: list[dict[str, str]]) -> None:
    try:
        if not bank:
            bank = planner._auto_question_bank({"jobDescription": (job_description or "").strip(), "claims": {}}, domain,
                                               buddy_config, "question-review")
            with _lock:
                _jobs[job_id]["bank"] = bank
        if bank and bank_probes.enabled():
            what_if.prepare_role(planner.brain, [q["question"] for q in bank], buddy_config,
                                 str(domain.get("domain")), "question-review")
    except Exception as err:  # noqa: BLE001 - reported to the form as "failed"
        logger.warning("[question_review] writing failed %s", {"error": type(err).__name__})
    finally:
        with _lock:
            _jobs[job_id]["running"] = False
