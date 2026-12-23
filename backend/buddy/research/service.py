"""One live research run, start to finish, and the stored question library.

    start_run(company, role, live=True)  →  run id (work continues in a thread)

A run: open the live window → start SearXNG (or fall back to ddgs) → search a
few phrasings → read the top public pages → extract grounded questions with the
local model → merge them into `alan_trending_questions` → stop SearXNG → close
the window. Nothing here runs on a timer: only an operator's "Go live" starts it.
"""
from __future__ import annotations

import logging
import threading
from datetime import timedelta
from typing import Any, Callable, Optional

from sqlalchemy import select

from buddy.config import get_properties
from buddy.db import db_session
from buddy.errors import BadRequestError, TooManyRequestsError
from buddy.research import live
from buddy.research.extract import extract_questions, question_key
from buddy.research.fetch import FetchRefused, fetch_text, skip_reason
from buddy.research.models import BuddyResearchRun, BuddyTrendingQuestion
from buddy.research.search import SearchHit, SearchUnavailable, SearxngContainer, ddgs_available, ddgs_search
from buddy.timeutil import utc_now

logger = logging.getLogger("buddy.research")

MAX_PAGES = 8
RESULTS_PER_QUERY = 8
STALE_RUN_MINUTES = 30


def norm_key(text: str) -> str:
    return " ".join(text.lower().split())[:120]


def queries_for(company: str, role: str) -> list[str]:
    year = utc_now().year
    return [
        f"{company} {role} interview questions {year}",
        f"{company} {role} interview experience questions asked",
        f"{company} {role} interview process rounds questions reddit",
    ]


def _log(run_id: str, message: str) -> None:
    logger.info("[research %s] %s", run_id[:8], message)
    with db_session() as s:
        run = s.get(BuddyResearchRun, run_id)
        if run is not None:
            run.log = [*(run.log or []), {"at": utc_now().isoformat(), "msg": message}][-60:]


def _update(run_id: str, **values: Any) -> None:
    with db_session() as s:
        run = s.get(BuddyResearchRun, run_id)
        if run is not None:
            for k, v in values.items():
                setattr(run, k, v)


def recover_stale_runs() -> int:
    """Runs left 'running' by a restart can never finish; mark them failed."""
    cutoff = utc_now() - timedelta(minutes=STALE_RUN_MINUTES)
    n = 0
    with db_session() as s:
        for run in s.scalars(select(BuddyResearchRun).where(BuddyResearchRun.status.in_(("queued", "running")))):
            started = run.started_at or run.created_at
            if started is not None and started.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
                run.status, run.error, run.finished_at = "failed", "Interrupted (Buddy was restarted).", utc_now()
                n += 1
    return n


def start_run(company: str, role: str, *, live_requested: bool, count: int = 20,
              user_id: Optional[int] = None, runner: Optional[Callable[[str], None]] = None) -> dict[str, Any]:
    company, role = " ".join((company or "").split())[:120], " ".join((role or "").split())[:120]
    if not company or not role:
        raise BadRequestError("Enter a company and a role.")
    if not live_requested:
        raise BadRequestError("Buddy is offline. Choose 'Go live' to search the internet for questions.")
    if not live.live_research_enabled():
        raise BadRequestError("Live research is switched off on this server (BUDDY_LIVE_RESEARCH=false).")
    recover_stale_runs()
    if not live.try_claim_run():
        raise TooManyRequestsError("A live search is already running. Wait for it to finish.")
    try:
        with db_session() as s:
            run = BuddyResearchRun(company=company, role=role, company_key=norm_key(company), role_key=norm_key(role),
                                  status="queued", requested_count=max(5, min(int(count or 20), 60)),
                                  requested_by=user_id, log=[])
            s.add(run)
            s.flush()
            run_id = run.id
    except Exception:
        live.release_run()
        raise
    worker = runner or (lambda rid: threading.Thread(target=_run_and_release, args=(rid,),
                                                     name="buddy-research", daemon=True).start())
    worker(run_id)
    return get_run(run_id)


def _run_and_release(run_id: str) -> None:
    try:
        execute_run(run_id)
    finally:
        live.release_run()


def execute_run(run_id: str, *, llm: Optional[Callable[[str, str], str]] = None,
                searx: Optional[SearxngContainer] = None) -> None:
    with db_session() as s:
        run = s.get(BuddyResearchRun, run_id)
        company, role, wanted = run.company, run.role, run.requested_count
    _update(run_id, status="running", started_at=utc_now())
    container = searx or SearxngContainer(get_properties().data_dir)
    try:
        with live.live_window():
            _log(run_id, "Online: live window opened.")
            search_fn, backend = _pick_backend(run_id, container)
            _update(run_id, backend=backend)
            hits = _collect_hits(run_id, search_fn, company, role)
            found = _read_pages(run_id, hits, company, role, llm)
            new, total = _store(run_id, company, role, found)
            _update(run_id, status="done", questions_found=total, questions_new=new, finished_at=utc_now())
            _log(run_id, f"Saved {total} questions ({new} new).")
    except Exception as err:  # noqa: BLE001 - recorded on the run for the operator
        logger.exception("[research] run %s failed", run_id)
        _update(run_id, status="failed", error=str(err)[:500] or type(err).__name__, finished_at=utc_now())
    finally:
        container.stop()
        _log(run_id, "Offline: live window closed, search container stopped.")


def _pick_backend(run_id: str, container: SearxngContainer):
    try:
        _log(run_id, "Starting SearXNG (the first time downloads its image).")
        container.start()
        _log(run_id, "SearXNG ready.")
        return container.search, "searxng"
    except (SearchUnavailable, OSError, Exception) as err:  # noqa: BLE001
        _log(run_id, f"SearXNG unavailable ({str(err)[:160]}); trying DuckDuckGo.")
        container.stop()
    if ddgs_available():
        return ddgs_search, "ddgs"
    raise SearchUnavailable("No search available: SearXNG did not start and the ddgs package is not installed.")


def _collect_hits(run_id: str, search_fn, company: str, role: str) -> list[SearchHit]:
    seen: set[str] = set()
    hits: list[SearchHit] = []
    for q in queries_for(company, role):
        try:
            results = search_fn(q, RESULTS_PER_QUERY)
        except Exception as err:  # noqa: BLE001
            _log(run_id, f"Search failed for '{q}': {type(err).__name__}")
            continue
        for h in results:
            key = h.url.split("#")[0].rstrip("/")
            if key in seen or skip_reason(h.url):
                continue
            seen.add(key)
            hits.append(h)
    _log(run_id, f"{len(hits)} pages found.")
    if not hits:
        raise SearchUnavailable("The search returned no readable pages.")
    return hits


def _read_pages(run_id: str, hits: list[SearchHit], company: str, role: str, llm) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    pages = 0
    for h in hits:
        if pages >= MAX_PAGES:
            break
        try:
            url, title, text = fetch_text(h.url)
        except (FetchRefused, Exception) as err:  # noqa: BLE001
            _log(run_id, f"Skipped {h.url[:90]}: {str(err)[:80] or type(err).__name__}")
            continue
        if len(text) < 400:
            continue
        pages += 1
        qs = extract_questions(company, role, url, title or h.title, text, llm=llm)
        _log(run_id, f"Read {url[:90]}: {len(qs)} questions.")
        for q in qs:
            found.append({**q, "source": {"url": url, "title": (title or h.title)[:200],
                                          "fetchedAt": utc_now().isoformat()}})
        _update(run_id, pages_read=pages)
    return found


def _store(run_id: str, company: str, role: str, found: list[dict[str, Any]]) -> tuple[int, int]:
    ck, rk = norm_key(company), norm_key(role)
    by_key: dict[str, dict[str, Any]] = {}
    for q in found:
        item = by_key.setdefault(q["key"], {**q, "sources": []})
        if q["source"]["url"] not in {s["url"] for s in item["sources"]}:
            item["sources"].append(q["source"])
    new = 0
    now = utc_now()
    with db_session() as s:
        for key, q in by_key.items():
            row = s.scalars(select(BuddyTrendingQuestion).where(
                BuddyTrendingQuestion.company_key == ck, BuddyTrendingQuestion.role_key == rk,
                BuddyTrendingQuestion.question_key == key)).first()
            if row is None:
                s.add(BuddyTrendingQuestion(
                    company=company, role=role, company_key=ck, role_key=rk, question=q["question"],
                    question_key=key, round_type=q["round_type"], topic=q["topic"], difficulty=q["difficulty"],
                    mentions=len(q["sources"]), sources=q["sources"], first_run_id=run_id, last_seen_at=now,
                ))
                new += 1
            else:
                known = {src.get("url") for src in row.sources or []}
                added = [src for src in q["sources"] if src["url"] not in known]
                row.sources = [*(row.sources or []), *added][-20:]
                row.mentions = (row.mentions or 0) + len(added)
                row.last_seen_at = now
    return new, len(by_key)


# ── reads (offline) ──────────────────────────────────────────────────────────
def _run_view(run: BuddyResearchRun) -> dict[str, Any]:
    return {
        "runId": run.id, "company": run.company, "role": run.role, "status": run.status, "backend": run.backend,
        "pagesRead": run.pages_read, "questionsFound": run.questions_found, "questionsNew": run.questions_new,
        "error": run.error, "log": run.log or [],
        "startedAt": run.started_at.isoformat() if run.started_at else None,
        "finishedAt": run.finished_at.isoformat() if run.finished_at else None,
        "createdAt": run.created_at.isoformat() if run.created_at else None,
    }


def get_run(run_id: str) -> dict[str, Any]:
    with db_session() as s:
        run = s.get(BuddyResearchRun, run_id)
        if run is None:
            from buddy.errors import NotFoundError

            raise NotFoundError("Research run not found")
        return _run_view(run)


def list_runs(limit: int = 20) -> list[dict[str, Any]]:
    recover_stale_runs()
    with db_session() as s:
        rows = s.scalars(select(BuddyResearchRun).order_by(BuddyResearchRun.created_at.desc()).limit(limit)).all()
        return [_run_view(r) for r in rows]


def _question_view(q: BuddyTrendingQuestion) -> dict[str, Any]:
    return {
        "id": q.id, "company": q.company, "role": q.role, "question": q.question, "roundType": q.round_type,
        "topic": q.topic, "difficulty": q.difficulty, "mentions": q.mentions, "sources": q.sources or [],
        "hidden": bool(q.hidden), "lastSeenAt": q.last_seen_at.isoformat() if q.last_seen_at else None,
    }


def list_questions(company: Optional[str] = None, role: Optional[str] = None, *, include_hidden: bool = True,
                   round_types: Optional[list[str]] = None, limit: int = 200) -> list[dict[str, Any]]:
    with db_session() as s:
        stmt = select(BuddyTrendingQuestion)
        if company:
            stmt = stmt.where(BuddyTrendingQuestion.company_key == norm_key(company))
        if role:
            stmt = stmt.where(BuddyTrendingQuestion.role_key == norm_key(role))
        if not include_hidden:
            stmt = stmt.where(BuddyTrendingQuestion.hidden == 0)
        if round_types:
            stmt = stmt.where(BuddyTrendingQuestion.round_type.in_(round_types))
        stmt = stmt.order_by(BuddyTrendingQuestion.mentions.desc(), BuddyTrendingQuestion.last_seen_at.desc()).limit(limit)
        return [_question_view(q) for q in s.scalars(stmt).all()]


def set_hidden(question_id: str, hidden: bool) -> dict[str, Any]:
    with db_session() as s:
        q = s.get(BuddyTrendingQuestion, question_id)
        if q is None:
            from buddy.errors import NotFoundError

            raise NotFoundError("Question not found")
        q.hidden = 1 if hidden else 0
        return _question_view(q)


def known_targets() -> list[dict[str, Any]]:
    """Company / role pairs that have stored questions (for the challenge editor)."""
    from sqlalchemy import func

    with db_session() as s:
        rows = s.execute(
            select(func.max(BuddyTrendingQuestion.company), func.max(BuddyTrendingQuestion.role), func.count(),
                   func.max(BuddyTrendingQuestion.last_seen_at))
            .where(BuddyTrendingQuestion.hidden == 0)
            .group_by(BuddyTrendingQuestion.company_key, BuddyTrendingQuestion.role_key)
        ).all()
    return [{"company": c, "role": r, "questions": n, "lastSeenAt": t.isoformat() if t else None} for c, r, n, t in rows]


def bank_for(company: str, role: str, count: int = 10,
             round_types: Optional[list[str]] = None) -> list[dict[str, str]]:
    """Stored questions in question-bank shape, most-mentioned first. Offline."""
    rows = list_questions(company, role, include_hidden=False, round_types=round_types, limit=max(1, min(count, 40)))
    return [{"id": f"T{i + 1:02d}", "question": r["question"], "competency": r["topic"] or r["roundType"]}
            for i, r in enumerate(rows)]



def bank_from_spec(spec: Any) -> list[dict[str, str]]:
    """`{"company": ..., "role": ..., "count": 10, "round_types": [...]}` →
    stored questions in question-bank shape (empty when none or invalid).
    Used by `question_bank: "trending"` (domain track) and a tech_discussion
    section's `questions: "trending"`. Reads the database only."""
    if not isinstance(spec, dict):
        return []
    company, role = str(spec.get("company") or "").strip(), str(spec.get("role") or "").strip()
    if not company or not role:
        return []
    count = spec.get("count") if type(spec.get("count")) is int else 10
    kinds = spec.get("round_types") if isinstance(spec.get("round_types"), list) else None
    try:
        return bank_for(company, role, count=count, round_types=[str(k) for k in kinds] if kinds else None)
    except Exception:  # noqa: BLE001 - a missing table must not break planning
        logger.exception("[research] could not read stored questions for %s / %s", company, role)
        return []
