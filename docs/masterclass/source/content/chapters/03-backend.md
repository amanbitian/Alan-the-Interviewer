---
id: backend
num: 3
part: "Backend and data foundations"
part_blurb: "HTTP APIs, storage, concurrency and state machines — the classic backend toolkit, each seen through Alan's code."
title: "Backend and API engineering: routes, validation, errors and idempotency"
labels: "{impl} FastAPI app, middleware, DTO validation, error envelope, auth dependencies, idempotent answers, admission limits. {theory} REST semantics, event loops. {alt} API versioning, token buckets."
summary: "Every request passes a size limit, CORS, routing, an auth dependency and pydantic validation before a synchronous handler runs on a worker thread. Errors become one envelope. Answer submission is idempotent through answersTurnId plus a lease lock; code runs and the resume queue are admission-limited."
---

## A. Learning objectives

::: objectives
- Explain the request lifecycle in an ASGI framework and where Alan rejects bad input.
- State why synchronous handlers on a thread pool are the right choice for Alan's blocking work.
- Design an idempotent "submit answer" endpoint and explain the two mechanisms Alan combines.
- Distinguish rate limiting, admission control and backpressure, with Alan's three examples.
- Read a pydantic DTO and predict the HTTP status for invalid input.
:::

## B. Prerequisite knowledge

HTTP methods and status codes; JSON. A **coroutine** is a function that can pause (`await`) and let another run on the same thread. An **event loop** is the scheduler that resumes coroutines when their I/O is ready. A **thread pool** is a fixed set of OS threads that run blocking functions. [[ch:system]] gives the module map.

## C. First-principles explanation

**What an API layer is for.** It converts untrusted bytes into trusted, typed calls and back. Concretely it must (1) refuse oversized or malformed input early, (2) authenticate and authorise, (3) validate shape and ranges, (4) map domain failures to stable HTTP codes, (5) keep slow work off the request path. Doing these in one place keeps services free of HTTP concerns, which is why Alan's interview engines can be tested without a web server.

**Why ASGI with sync handlers.** An ASGI server (Uvicorn) runs an asyncio event loop. Pure `async` code is efficient for many idle connections, but Alan's handlers block: SQLAlchemy sessions, `httpx` calls to a model, `subprocess` for Docker, Whisper inference. Calling a blocking function inside a coroutine freezes every other request. FastAPI therefore runs plain `def` handlers in a thread pool ([[fig:event_loop_threads]]). The event loop stays responsive; blocking happens on threads. When *not* to do this: if you have thousands of concurrent long-polling clients, threads become the limit and an async database driver and HTTP client pay off.

**Idempotency.** An operation is idempotent if doing it twice has the same effect as doing it once. Networks retry, users double-click, browsers reload. "Submit answer" is naturally *not* idempotent: each call advances the interview. Making it idempotent needs a way to recognise a repeat. Alan uses a *natural idempotency key* — the id of the question being answered (`answersTurnId`) — rather than a random client key, and checks it while holding a lock so two concurrent copies cannot both pass the check.

**Rate limiting vs admission control vs backpressure.** *Rate limiting* bounds how often a client may act (Alan: one visible code run per session per 1.5 s). *Admission control* refuses new work when a resource is full (Alan: at most 30 live resume jobs). *Backpressure* slows producers by making them wait (Alan: LLM semaphores and the live-priority gate, [[ch:llm-serving]]). All three protect a scarce resource; they differ in who absorbs the cost — the client (429), the queue (refusal) or the caller (waiting).

## D. Visual explanation

::: fig request_pipeline

::: fig event_loop_threads

::: fig idempotent_answer

## E. Mathematical foundations

**Rate limit as a ceiling.** A minimum gap *g* between runs gives a per-session ceiling

::: eq ratelimit
r<sub>max</sub> = 1 / g
:::

With `MIN_RUN_GAP_S` *g* = 1.5 s, r<sub>max</sub> ≈ 0.67 runs/s per session. With *n* active coding sessions the sandbox may see up to 0.67·n runs/s. Each visible run has a 6 s timeout (`ALAN_TECH_RUN_TIMEOUT_S`), so by Little's law ([[ch:performance]]) the worst-case number of concurrent containers is L = λ·W ≈ 0.67·n·6 ≈ 4n {E}. The limiter is process-local and does **not** cap the total number of containers, which `architecture.md` lists as a known gap.

**Payload limit.** Audio is sent as base64, which encodes 3 bytes as 4 characters. The DTO cap `MAX_AUDIO_BASE64_CHARS = 16,000,000` therefore allows 16 M × 3/4 = 12 MB of audio. WebM/Opus speech at about 32 kbit/s (an assumed typical rate) is 4 kB/s, so 12 MB is roughly 50 minutes {E} — far above one answer, which is the point: the cap only stops abuse.

## F. Algorithms and data structures

The answer-submission check is a guarded compare:

```text
with lease_lock("session-advance:" + session_id, wait=120s, lease=300s):
    if request.answersTurnId and not request.continuation:
        open = latest interviewer turn among the 4 most recent turns
        if open.id != request.answersTurnId:
            return {nextTurn: open, duplicate: true}      # no state change
    return advance_once(session, request)
```

Correctness argument: the lock makes check-then-act atomic with respect to other submissions for the same session; inside it, an advance creates a new interviewer turn, so a second request naming the old turn fails the comparison. Time O(1) database reads (bounded to 4 turns). The continuation path bypasses the check on purpose: it replaces the previous answer ([[ch:state]]).

The run limiter is a dictionary `session → last_run_time` pruned on every call to entries younger than *g*, so its size is bounded by the number of sessions that ran in the last 1.5 s.

## G. Actual repository implementation

**Middleware and errors.** The size limit reads only `Content-Length`; it never touches the body:

::: excerpt backend/alan/main.py | 220-232 | MAX_REQUEST_BYTES

Exception handlers produce one envelope `{success: false, error: {code, message}, error_code, message, context?}`. `AppError` subclasses fix the status (`BadRequestError` 400, `UnauthorizedError` 401, `ConflictError` 409, `UnprocessableEntityError` 422, `TooManyRequestsError` 429 …) in [[src:backend/alan/errors.py#AppError]]. Request-validation errors return 400 with `error_code: API_VALIDATION_ERROR` for compatibility with the hosted build; very long `input` echoes are removed so a 12 MB audio string is never reflected back.

**DTOs.** Pydantic models in `api/schemas/*` mirror the hosted Joi validators (`joi_string(guid=True)`, `max=`). Responses pass through `respond(Model, data)` in [[src:backend/alan/api/common.py#respond]], which validates the handler's return value and strips unknown keys, so an internal field cannot leak into a response by accident.

**Auth.** [[src:backend/alan/api/auth.py#get_current_user]] decodes an HS256 JWT `{uid, role_id, admin}`; `require_admin` rejects non-admins. With `ALAN_AUTH_DISABLED=true` a request without a token acts as `{userId: 1, admin: true}` — a local convenience guarded by the bind check in [[ch:security]].

**Idempotent answers.** [[src:backend/alan/services/alan/orchestrator_service.py#_advance_turn]]:

::: excerpt backend/alan/services/alan/orchestrator_service.py | 1052-1069 | answersTurnId

**Admission and rate limits.**

| Mechanism | Where | Limit | Response |
|---|---|---|---|
| Request size | `main._limit_request_size` | 25 MB (`ALAN_MAX_REQUEST_BYTES`) | 413 |
| Audio field | `MAX_AUDIO_BASE64_CHARS` | 16 M chars | 400 |
| Code size | `tech_config().max_code_bytes` | 60,000 bytes UTF-8 | 400 |
| Visible run gap | [[src:backend/alan/tech/workspace.py#MIN_RUN_GAP_S]] | 1.5 s per session | 429 |
| Resume jobs | [[src:backend/alan/services/resume/workspace.py#start_run]] | 30 live jobs | 429 |

**API versioning.** {alt} There is none: routes keep the hosted build's paths, and `test_route_parity.py` checks the Python route table against the TypeScript one. Parity, not versioning, is the compatibility contract.

## H. End-to-end worked example

A candidate's browser loses Wi-Fi just after sending an answer and retries.

1. Request 1 `POST /api/alan/sessions/S/utterance` with `answersTurnId = T7` and 400 kB of base64 audio. Size check: 400 kB < 25 MB → continue. Auth: candidate token → user 42; the service later checks the session belongs to user 42.
2. Pydantic validates `answersTurnId` as a GUID and the audio length.
3. The handler runs on a pool thread, transcribes, takes `session-advance:S`, advances: answer stored, question T8 created. Response lost on the network.
4. Request 2, identical, arrives 2 s later. Lock free → check: open turn is T8 ≠ T7 → returns `{nextTurn: T8, duplicate: true}` without storing a second answer.
5. The browser plays T8. Log.md Round 6d records the live check: "a resend and a simultaneous double send each advanced once; 2 answers stored, not 4" {M}.

## I. Architecture and design rationale

::: tcap idem_alts | Idempotency designs for "submit answer"
| Design | Needs | Handles concurrent duplicates? | Alan |
|---|---|---|---|
| Client idempotency key + response cache {alt} | key store with TTL | only with a lock or unique insert | no |
| Natural key (question id) + lock {impl} | id of the open question | yes (lock) | yes |
| Unique constraint on (session, question) {alt} | schema change | yes, by the database | no; continuation replaces answers |

{INF} The natural key fits because each interviewer turn has exactly one valid answer slot; a unique constraint would fight the continuation feature, which legitimately replaces an answer.

## J. Failure scenarios and edge cases

- **Lock wait exceeds 120 s** → `UnprocessableEntityError` "Another answer … still being processed" (422). The candidate UI shows an error rather than hanging.
- **Large declared body with chunked encoding** (no `Content-Length`): the middleware cannot see the size; pydantic field caps and Starlette's form limits remain. {INF} Acceptable on loopback; a reverse proxy limit is the production answer.
- **Response DTO mismatch**: `respond` raises `RESPONSE_VALIDATION_ERROR` (500) — fail closed rather than leak.
- **Handler thread pool exhaustion**: many slow handlers (e.g. Whisper on CPU) occupy all pool threads; new sync requests queue. Not measured in this repository.

## K. Performance analysis

The measured API-side improvements are in `docs/optimization-review.md`: compact reads on polling paths cut the state run lookup {{fact:bench_reads}} in a synthetic benchmark. These exclude network, transcription and model time, which dominate a turn (seconds vs milliseconds). The general lesson: optimise the polled endpoints (tech state every few seconds) for database work, and the answer endpoint for model latency.

## L. Testing and verification

- `test_api_smoke.py` — app boots, key routes respond.
- `test_route_parity.py` — route table equals the TypeScript build's.
- `test_hardening.py`, `test_gap_security.py` — size limits, signed URLs, admin checks.
- `test_live_room_fixes.py`, `idempotency_check.py` (evaluation) — duplicate submissions advance once.

Missing: a load test of the thread pool under slow handlers; a fuzz test of DTOs (a property-based generator of random JSON would exercise the 400 path).

## M. Improvements and production considerations

{PROP} Put a reverse proxy in front with body limits and TLS; add per-user rate limits for login; make the run limiter global (a semaphore on concurrent containers) instead of per session; return `Retry-After` on 429.

## N. Common misconceptions

::: myth
**"async is always faster."** Only if every call inside is non-blocking. One blocking call in an `async def` handler stalls the whole loop; Alan deliberately uses `def` handlers.
:::

::: myth
**"A retry-safe client makes the server idempotent."** The server must recognise repeats; Alan does it with the question id under a lock.
:::

## O. Key takeaways

::: takeaway
1. Reject early: size by header, shape by pydantic, identity by an auth dependency.
2. Blocking work runs in `def` handlers on a thread pool; the event loop stays free.
3. One error envelope with stable codes; validation input echoes are trimmed.
4. Idempotent answers = natural key (`answersTurnId`) + lease lock.
5. Rate limit (1.5 s per session), admission (30 resume jobs) and backpressure (LLM gates) solve different problems.
6. Compatibility is enforced by a route-parity test, not by API versions.
:::

## P. Interview preparation

::: interview
**Q. Why does the duplicate check need the lock if it already compares ids?** Without it two copies can both read "T7 is open" before either writes T8 — a check-then-act race. Full answer with a timeline: [[q:Q05]].

**Q. How would you rate-limit code runs across processes?** A shared token bucket in Redis or a database row with a lease; see [[q:Q06]].
:::

## Q. Practical laboratory

::: lab Lab 3 — watch the error envelope and the run limiter
1. Send an oversized declared body: `curl -i -X POST -H "Content-Length: 30000000" http://127.0.0.1:18120/api/local/documents/extract_text` → expect `413` and `{"error_code":"PAYLOAD_TOO_LARGE"}`.
2. Send an invalid GUID: post `{"answersTurnId":"x"}` to a session's `/turns` → expect `400` with `API_VALIDATION_ERROR`.
3. In a coding session, click Run twice within a second → the second returns 429 "Please wait a moment before running again."
4. Verify in the browser's network tab; troubleshooting: 401 means you need a token (auth on).
:::
