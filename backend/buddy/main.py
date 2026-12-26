"""FastAPI application — replaces the Express app factory (`server/core/index.ts`)
for the Buddy routes, plus the local-only endpoints and the built SPA.

    cd backend && ../.venv/bin/uvicorn buddy.main:app --port 8000

* Error envelope (errorHandler.ts): `buddy.errors.AppError` → its mapped status
  with `{ success: false, error: { code, message }, error_code, message, context }`;
  request validation → 400 (`API_VALIDATION_ERROR` like JoiRequestValidation);
  anything else → 500 `INTERNAL_SERVER_ERROR`.
* Startup: `init_db()`, idempotent seed (`scripts/seed.py`), and the stale
  in-progress session sweeper (`AbandonStaleSessionsService`). In the hosted
  build the sweep runs from the daily cron (`services/cron/daily.ts`
  → `abandonStaleBuddyInterviewSessions`); locally a background thread runs it
  at startup and then every `BUDDY_ABANDON_SWEEP_INTERVAL_SECONDS` (default
  86400 = daily).
* B3: durable job queue — orphaned rows are reset, stranded sessions are
  re-enqueued and the worker threads start (`buddy.queues`); they stop on
  shutdown.
* B6: startup refuses a non-loopback bind unless BUDDY_ALLOW_REMOTE=true, and
  always with BUDDY_AUTH_DISABLED=true (`check_bind_safety`).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from buddy.api import admin_buddy, buddy_interview, buddy_review, buddy_sessions, buddy_tech, local, media
from buddy.api import voice_clone as voice_clone_api
from buddy.api import blueprint as blueprint_api
from buddy.api import coach as coach_api
from buddy.api import coach_review as coach_review_api
from buddy.api import questions as questions_api
from buddy.api import resume as resume_api
from buddy.api import prep as prep_api
from buddy.api import rooms as rooms_api
from buddy.api import test_interviews as test_interviews_api
from buddy.api.common import to_jsonable
from buddy.config import BACKEND_ROOT, PROJECT_ROOT
from buddy.db import init_db
from buddy.errors import AppError
from buddy.old_names import OldPathMiddleware
from buddy.web_files import CompressTextMiddleware, serve_file

logging.basicConfig(
    level=os.environ.get("BUDDY_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("buddy.main")

ABANDON_SWEEP_INTERVAL_SECONDS = int(os.environ.get("BUDDY_ABANDON_SWEEP_INTERVAL_SECONDS", "86400"))
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

_stop_event = threading.Event()


def _abandon_sweeper() -> None:
    """Close expired practice sessions and run the existing daily hiring sweep."""
    next_abandon = 0.0
    while not _stop_event.is_set():
        try:
            from buddy.services.buddy.abandon_stale_sessions_service import AbandonStaleSessionsService

            from buddy.container import Container
            from buddy.services.buddy import reconnect
            from buddy.services.buddy.coach import profiles

            sweeper = Container.get(AbandonStaleSessionsService)
            sweeper.complete_expired_mock_interviews()
            reconnect.expire_paused()
            profiles.clear_old_guests()
            now = time.monotonic()
            if now >= next_abandon:
                count = sweeper.abandon_stale_in_progress_sessions()
                logger.info("[abandon-sweep] abandoned %s stale session(s)", count)
                next_abandon = now + ABANDON_SWEEP_INTERVAL_SECONDS
        except Exception:  # noqa: BLE001 - keep the sweeper alive
            logger.exception("[abandon-sweep] run failed")
        _stop_event.wait(max(1, min(60, ABANDON_SWEEP_INTERVAL_SECONDS)))


def _seed() -> None:
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    try:
        from scripts.seed import seed

        seed()
    except Exception:  # noqa: BLE001 - a seed failure must not stop the API
        logger.exception("[startup] seed failed")


def _flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")


def check_bind_safety() -> None:
    """B6: refuse to serve on a non-loopback address unless
    BUDDY_ALLOW_REMOTE=true, and never with auth disabled. The host comes from
    BUDDY_BIND_HOST (exported by run.sh) or uvicorn's `--host` argument."""
    from buddy.config import get_properties
    from buddy.security import check_bind_host, check_secrets, configured_bind_host

    props = get_properties()
    check_bind_host(
        configured_bind_host(sys.argv), auth_disabled=props.auth_disabled, allow_remote=props.allow_remote
    )
    check_secrets(auth_disabled=props.auth_disabled, jwt_secret=props.jwt_secret)


def _start_jobs() -> bool:
    """B3: reset orphaned job rows, re-enqueue stranded sessions, start the
    worker threads. BUDDY_DISABLE_JOB_WORKERS=true leaves jobs in the table
    (e.g. a second API process that should not consume them)."""
    from buddy import queues

    try:
        summary = queues.startup()
        logger.info("[startup] job queue recovery %s", summary)
    except Exception:  # noqa: BLE001 - recovery must not stop the API
        logger.exception("[startup] job queue recovery failed")
    if _flag("BUDDY_DISABLE_JOB_WORKERS"):
        return False
    queues.start_workers()
    return True


_background = {"workers": False}


def _configured_port(argv: list[str]) -> int | None:
    env = os.environ.get("BUDDY_BIND_PORT") or os.environ.get("BUDDY_PORT")
    if env and env.isdigit():
        return int(env)
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv) and argv[i + 1].isdigit():
            return int(argv[i + 1])
        if a.startswith("--port=") and a.split("=", 1)[1].isdigit():
            return int(a.split("=", 1)[1])
    return None


def _serving_pid(port: int, timeout_s: float = 120.0) -> int | None:
    """The pid answering /api/local/_pid on our port, or None if none answers."""
    import json as _json
    import time as _time
    import urllib.request

    from buddy.security import configured_bind_host

    host = configured_bind_host(sys.argv) or "127.0.0.1"
    host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    # Our own port: never through a configured HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = _time.time() + timeout_s
    while _time.time() < deadline and not _stop_event.is_set():
        try:
            with opener.open(f"http://{host}:{port}/api/local/_pid", timeout=2) as r:  # noqa: S310 - own port
                body = _json.loads(r.read().decode())
                return int((body.get("data") or body).get("pid"))
        except Exception:  # noqa: BLE001 - not serving yet
            _time.sleep(0.25)
    return None


def _start_background_when_serving() -> None:
    port = _configured_port(sys.argv)
    if port is not None:
        pid = _serving_pid(port)
        if pid is not None and pid != os.getpid():
            logger.error("[startup] another process (pid %s) is serving port %s; this one does not start job "
                         "workers, recovery or the sweeper", pid, port)
            return
    if not _flag("BUDDY_DISABLE_SWEEPER"):
        threading.Thread(target=_abandon_sweeper, name="buddy-abandon-sweeper", daemon=True).start()
    _background["workers"] = _start_jobs()


def _preload_speech_to_text() -> None:
    """Load the local Whisper model now (in a background thread) so the first
    spoken answer is not the one that waits for it. A no-op when server
    speech-to-text is off or `BUDDY_WHISPER_PRELOAD=false`; never raises."""
    try:
        from buddy.config import get_properties

        if not get_properties().speech.whisper_preload:
            return
        from buddy.container import Container
        from buddy.services.buddy.speech_to_text_service import SpeechToTextService

        if Container.get(SpeechToTextService).warm_up():
            logger.info("[startup] loading the local Whisper model in the background")
    except Exception as err:  # noqa: BLE001 - start-up must not fail on this
        logger.warning("[startup] could not start the Whisper preload: %s", err)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    check_bind_safety()
    # Local addition: BUDDY_OFFLINE_STRICT=true — this process may reach only this computer.
    from buddy.assessment.readiness import install_offline_guard, offline_strict

    if offline_strict():
        install_offline_guard()
    from buddy.amd_runtime import check_amd_at_startup
    from buddy.config import get_properties
    from starlette.concurrency import run_in_threadpool

    await run_in_threadpool(check_amd_at_startup, get_properties().llm)
    init_db()
    if not _flag("BUDDY_SKIP_SEED"):
        _seed()
    _stop_event.clear()
    # Local fix: job recovery, job workers and the abandon sweeper start only
    # once THIS process is serving its port. uvicorn runs this start-up before
    # binding, so a second process on a taken port used to recover and claim
    # jobs, then exit on the bind error and leave them "running".
    if _configured_port(sys.argv) is None:
        _start_background_when_serving()  # no port to check (e.g. an in-process test client)
    else:
        threading.Thread(target=_start_background_when_serving, name="buddy-start-background", daemon=True).start()
    _preload_speech_to_text()
    logger.info("[startup] Buddy API ready")
    yield
    _stop_event.set()
    if _background["workers"]:
        from buddy import queues

        queues.stop_workers()


app = FastAPI(title="Interview Buddy", version="0.1.0", lifespan=lifespan)

MAX_REQUEST_BYTES = int(os.environ.get("BUDDY_MAX_REQUEST_BYTES", str(25 * 1024 * 1024)))


@app.middleware("http")
async def _limit_request_size(request, call_next):
    """Local fix: refuse a request whose declared body is over the limit before
    anything reads it (the largest legitimate upload, a résumé or audio clip,
    is well under 25 MB)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
        return JSONResponse(status_code=413, content={"error_code": "PAYLOAD_TOO_LARGE", "message": "Payload Too Large"})
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CompressTextMiddleware)
app.add_middleware(OldPathMiddleware)


# ── error handlers ───────────────────────────────────────────────────────────
def _error_body(code: str, message: str, context: object | None = None, **extra: object) -> dict:
    body = {
        "success": False,
        "error": {"code": code, "message": message},
        "error_code": code,
        "message": message,
    }
    if context is not None:
        body["context"] = to_jsonable(context)
    body.update(extra)
    return body


@app.exception_handler(AppError)
async def _app_error_handler(request: Request, err: AppError):
    if err.status_code >= 500:
        logger.error("[%s] %s %s: %s", err.code, request.method, request.url.path, err.message)
    return JSONResponse(status_code=err.status_code, content=_error_body(err.code, err.message, err.details))


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, err: RequestValidationError):
    message = "There was an error with the format submitted to the server"
    body = _error_body("BAD_REQUEST", message, errors=to_jsonable(_clean_errors(err.errors())))
    # JoiRequestValidation's own code, kept for callers that read it.
    body["error_code"] = "API_VALIDATION_ERROR"
    return JSONResponse(status_code=400, content=body)


def _clean_errors(errors: list) -> list:
    out = []
    for e in errors:
        e = dict(e)
        e.pop("ctx", None)
        e.pop("url", None)
        if isinstance(e.get("input"), (bytes, bytearray)) or len(str(e.get("input", ""))) > 500:
            e.pop("input", None)
        out.append(e)
    return out


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, err: StarletteHTTPException):
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED_ERROR", 401: "UNAUTHORIZED", 403: "FORBIDDEN"}.get(
        err.status_code, "INTERNAL_SERVER_ERROR" if err.status_code >= 500 else "BAD_REQUEST"
    )
    return JSONResponse(status_code=err.status_code, content=_error_body(code, str(err.detail)))


@app.exception_handler(Exception)
async def _unhandled_error_handler(request: Request, err: Exception):
    logger.exception("[CatchAllError] %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content=_error_body(
            "INTERNAL_SERVER_ERROR",
            str(err) or "Something unexpected happened, we are investigating this issue right now",
        ),
    )


# ── routers ──────────────────────────────────────────────────────────────────
app.include_router(local.router)
app.include_router(media.router)
app.include_router(media.prometheus_router)
app.include_router(buddy_sessions.router)
app.include_router(blueprint_api.router)
app.include_router(coach_api.router)
app.include_router(coach_review_api.router)
app.include_router(rooms_api.router)
app.include_router(test_interviews_api.router)
app.include_router(prep_api.router)
app.include_router(questions_api.router)
app.include_router(buddy_review.router)
app.include_router(buddy_interview.router)
app.include_router(admin_buddy.router)
app.include_router(buddy_tech.router)
app.include_router(voice_clone_api.router)
app.include_router(resume_api.router)
from buddy.api import calibration as calibration_api  # noqa: E402 - local addition
from buddy.api import features as features_api  # noqa: E402 - local addition

app.include_router(calibration_api.router)
app.include_router(features_api.router)
from buddy.api import sql_practice as sql_practice_api  # noqa: E402 - local addition

app.include_router(sql_practice_api.router)

from buddy.api import research as research_api  # noqa: E402 - local addition (live question research)

app.include_router(research_api.router)


# ── SPA (frontend/dist) with fallback for non-/api paths ─────────────────────
@app.get("/{full_path:path}", include_in_schema=False)
def _spa(request: Request, full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        return JSONResponse(status_code=404, content=_error_body("NOT_FOUND", f"Route /{full_path} not found"))
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        return JSONResponse(
            status_code=404,
            content=_error_body("NOT_FOUND", "Frontend not built — run `npm run build` in frontend/"),
        )
    if full_path:
        root = FRONTEND_DIST.resolve()
        candidate = (root / full_path).resolve()
        if (candidate == root or root in candidate.parents) and candidate.is_file():
            return serve_file(request, candidate, immutable=root / "assets" in candidate.parents)
    return serve_file(request, index, immutable=False)


