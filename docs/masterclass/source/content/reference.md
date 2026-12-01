# How to use this reference

This is a concise implementation reference for engineers working on Alan. The first sections summarise each subsystem: its entry points, data, settings and invariants. The later sections are **generated from the code** when the PDF is built: module index, API routes, tables, settings, LLM call types, prompts and tests. For explanations and theory, see the Engineering Masterclass; the chapter numbers below refer to it.

# Subsystem quick reference

## Process and lifecycle (Ch. 1, 20)

| Item | Value |
|---|---|
| Entry | `backend/alan/main.py` FastAPI app, `lifespan` |
| Background start | only after this process serves its port (`_start_background_when_serving`) |
| Threads | `ALAN_JOB_WORKERS` (2) general + technical-plans + scorecards + résumé + janitor; abandon sweeper (24 h) |
| Startup checks | bind safety (`check_bind_host`), secrets (`check_secrets`), AMD readiness (degraded unless `ALAN_REQUIRE_LLM_AT_STARTUP`) |
| Hands-on instance | 127.0.0.1:18120 with `data/my-interview` (test data) |

## Session lifecycle (Ch. 6)

`created → preparing → consent_pending → device_check → ready → in_progress → processing → completed`; `abandoned` or `failed` from any non-terminal state. `assert_transition` raises 422 for anything else.

## Interview engines (Ch. 11–12)

| Engine | Selected when | Plan | Live call | Verdict |
|---|---|---|---|---|
| General | default | M1 (`m1_plan`) + coverage + ≥ 4 topics | `m4_evaluator_fast` | M5 tiers (max severity) + fraud stack |
| Domain | valid `domain_interview` + prompts | compact 17-stage script or bank | `m4_domain` | 4-dimension rubric, or bank mean ≥ 3.3 |
| Technical | `technical_interview` + m1/m4/m5_tech | deterministic from bank (~1 s) | `m4_tech` (policy-validated) | bar table per level + downgrades |

## Key thresholds

| Constant | Value | Where |
|---|---|---|
| Bank pass / review band | 3.3 / 0.3 | `brain/question_bank.py` |
| Live/background blend | 0.4 / 0.6, unrounded | `brain/answer_rescorer.py` |
| Probe lift | ≤ +1 | `question_bank.FOLLOWUP_LIFT` |
| Repeat answer | 3-gram overlap ≥ 0.6, ≥ 8 words | `brain/conversation_guard.py` |
| Similar question | ≥ 0.8 | `conversation_guard.SIMILAR_QUESTION_THRESHOLD` |
| Follow-up caps | light 1/stage, 6 total; deep 18 total | `brain/interview_tuning.py` |
| Chronology | gap > 6 months, overlap > 1 month | `chronology_engine_service.py` |
| Hint stuck minutes | 4 / 3 / 3 / 2 | `tech/constants.HINT_STUCK_MINUTES` |
| Hint penalties | 0 / 0.25 / 0.75 / 1.5; reveal cap 2.0 | `tech/constants` |
| Hidden-test caps | < 0.5 → 2.0; < 0.9 → 3.0; 0 → 1.0 | `tech/constants.HIDDEN_TEST_CAPS`, `scoring.adjust_section` |
| Run gap / code size | 1.5 s / 60,000 B | `tech/workspace.py`, `tech/config.py` |
| Run timeouts | visible 6 s, hidden 12 s | `tech/config.py` |
| End-of-turn | 0.9 s / 2.2 s / 1.7 s; resume hold 300 ms; onset 150 ms | `frontend/src/lib/endOfTurn.ts`, `answerCapture.ts` |
| Instant acknowledgement | 150 ms | `Room.tsx` |
| Thinking filler | after 1.8 s | `ALAN_THINKING_FILLER_MS` |
| Request size | 25 MB | `main.MAX_REQUEST_BYTES` |
| Audio field | 16,000,000 base64 chars | `api/schemas/alan_sessions.py` |
| Breaker | 5 failures, 30 s | `ALAN_LLM_CB_*` |
| Priority gate | 60 s window, 900 s max | `ALAN_LLM_LIVE_PRIORITY_WINDOW_S`, `…BACKGROUND_MAX_WAIT_S` |
| Job stale reset | 600 s (start), 1,800 s (janitor every 120 s) | `queues.py` |
| PBKDF2 | 260,000 iterations | `security.py` |
| LLM body retention | 30 days | `ALAN_LLM_LOG_RETENTION_DAYS` |
| Plan cache TTL | 168 h | `ALAN_PLAN_CACHE_TTL_HOURS` |
| Résumé limits | 8 MB, 16 pages, 48,000 chars, OCR ≤ 4 pages, coverage ≥ 65 % | `services/resume/*` |
| Voice recording | 10–120 s, guide match ≥ 60 %, 6 decoder steps | `voice_clone.py`, `voice/server.py` |

## Invariants worth protecting

1. One answer advances a session at most once (`answersTurnId` + `session-advance` lease).
2. A job row is claimed by one worker at a time (CAS on `status='waiting'`); final writes check `claim_token`.
3. Answer continuation rewrites only the last exchange (max seq ≤ answer + 1).
4. Verdicts and scores are computed in code from stored facts; model labels never decide alone.
5. Candidate code never runs outside the sandbox; expected outputs never enter it.
6. Résumé inference only on loopback, never retried, never content-logged.
7. Every coding interview uses its pinned problem snapshot and tests version.
8. A streamed TTS clip is stored only when complete.
