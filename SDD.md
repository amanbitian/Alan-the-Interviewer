# Interview Buddy — Software Design Document

Revision: local review, 31 October 2026. Scope: existing three-track system, response-time changes,
and a proposed design for ten role families. “Implemented” below means present in source; it does
not mean production calibrated. The [previous SDD](docs/history/pre-optimization-2026-10-31/SDD.md)
is preserved verbatim, including historical claims and its original detailed technical specifications.

## 1. Purpose and requirements

Buddy prepares an interview from a candidate profile and challenge, captures answers and work,
conducts a structured conversation, and produces evidence-backed assessment for a reviewer.

| Requirement | Current status |
|---|---|
| General resume/background screening | Existing general track |
| Configurable domain expertise interview | Existing domain track and domain prompts |
| Technical coding, discussion, design, behavioral and experience rounds | Existing technical track |
| Voice input/output, consent, device check, continuation | Existing shared interview flow |
| Executable practical work | Python/JavaScript function harness; no SQL/notebook/browser-render task |
| Ten role-specific plans and calibrated decisions | Proposed; current track is engineering-oriented |
| Responsive deterministic interactions | Existing templates plus DB/frontend optimizations in this revision |
| Explainable assessment | Evidence/rubric adjustments and review data exist; human calibration remains needed |
| Restart-safe primary jobs | Database-backed queue; optional daemon work is not durable |
| Horizontally scalable interview state | Not implemented: process-local locks remain |

Nonfunctional goals: preserve answer/state semantics, keep hidden material server-side, avoid model
calls where deterministic responses suffice, degrade explicitly on provider failure, and distinguish
missing assessment evidence from poor performance. No universal latency SLA is claimed without a
specified device, model, network and concurrent workload.

## 2. Existing session and track flow

Assignment/challenge → candidate profile snapshot → session creation → track resolution → preparation
job → ready plan → consent/device flow → start → answer/heartbeat/editor loop → completion → scoring
job → report and reviewer disposition.

Technical resolution runs before domain resolution. A technical challenge must contain an enabled
`technical_interview` object and the three required active prompts. Domain resolution needs domain,
application(s) and its own three required prompts. Missing configuration/prompts return no match,
allowing fallback to general screening. This permissive fallback is an assessment-validity risk:
the proposed behavior is a preflight error or explicitly acknowledged degraded mode.

The general `role_resolver` classifies free-text titles into broad occupation keys. It is not a
technical role router. For example, data analyst maps to data scientist, while “content creator” and
“quantitative trader” map to general. See the [role coverage matrix](docs/role-interview-flows.md).

## 3. Technical preparation

`TechPlanGenerator.prepare` resolves configuration, reads candidate/JD context, checks problem-bank
seed metadata, selects approved questions, persists a deterministic plan and marks it ready.
Optional M1 polish runs afterward and merges into unintroduced sections under the brain lock.

Selection considers configured IDs, section kind, level/difficulty, topics, resume/JD relevance,
exposure and a deterministic session-derived tie break. Seen questions are excluded first; repeats
are allowed if needed. Topics are preferences, not hard restrictions. Empty pools can omit requested
sections. Proposed preflight must reject missing required assessment coverage rather than silently
shorten an interview.

Current bank: 11 coding, 2 design, 4 behavioral and 5 discussion items. Discussion topics are
concurrency, databases, API design, debugging and testing. Experience deep dives are generated
in code from candidate context. No role-specific question bank was added in this revision.

## 4. Live state machine

Technical formats are `coding`, `coding_with_warmup`, `system_design`, `behavioral`, `tech_screen`
and `full_loop`. Custom sections can combine intro, warmup, coding, design, behavioral,
tech discussion, experience deep dive, candidate questions and close.

Coding normally progresses through clarification → approach → code → test → complexity → follow-up
→ wrap. Known clarifications, repeat requests, hints, timing and several completion transitions are
deterministic. In code/test phases narration can return `silent`; heartbeat policy owns unsolicited
check-ins. Conversational sections probe uncovered points and then move on.

Free-form evaluation uses M4-tech with allowed actions and bounded context (including recent answer,
known signals, problem prefix and code tail). The model proposes; code validates action and wording,
updates state and chooses fallback text on failure. Existing budgets include a 140-token M4 output.
Signals inferred by keywords are heuristic, not proof of expertise.

A correctness issue remains: some technical live/observer/warm-up calls use `track_challenge_id=None`
although readiness is checked per challenge. A challenge-only prompt may therefore be ignored.
The follow-up design must persist prompt/config identifiers in the plan and pass them throughout
planning, live evaluation and scoring, with tests for challenge-scoped overrides.

## 5. Workspace and execution contracts

| Endpoint suffix under `/api/buddy/sessions/{id}/tech` | Purpose |
|---|---|
| `GET /state` | Current section/phase, sanitized problem, code and last-run summary |
| `POST /tick` | Activity heartbeat, policy turn and updated state |
| `POST /snapshot` | Code/language plus typing/paste metadata |
| `POST /run` | Execute visible test cases and store the result |
| `POST /hint` | Apply hint policy and return turn/state |

Candidate ownership and technical-track checks protect routes. Snapshot/run service guards require
an in-progress code section. Supported execution languages are Python and JavaScript. Both submission
paths now apply the configured UTF-8 byte limit before persisting or executing code.

Run admission uses a monotonic, atomically checked 1.5-second cooldown per session, with expired
entries removed. This is rate limiting, not a global execution-capacity limit; long-running tests
can overlap after the cooldown. Section/language constraints still need stricter configuration-level
validation beyond the globally supported languages.

The runner supplies arguments but compares expected outputs outside candidate code. Hidden test
results are sanitized. Local subprocess isolation depends on platform; shared deployments require
an appropriate container execution boundary, resource limits and operational verification.

## 6. Scoring and reviewer contract

Post-session technical scoring reads transcript, sections, hints, final code and test results. It
runs hidden/large tests, requests dimension ratings with evidence, applies deterministic adjustments,
weights and a target-level bar, persists the decision, and optionally asks for explanatory feedback.
Missing model ratings use capped heuristic fallbacks and route to recruiter review.

Current rubrics cover coding/problem-solving/verification/complexity, design, technical knowledge,
practical experience, ownership and behavioral evidence. The L3–L6 engineering bar is not validated
for product, editorial, analytics or trading roles. A model's fluent explanation cannot validate
an inappropriate rubric. Proposed non-engineering support must supply its own versioned dimensions,
anchors and coverage requirements before producing role-specific hiring recommendations.

## 7. Persistence and consistency

See [architecture.md](architecture.md) for component and table ownership. This revision requires no
schema migration and does not change stored scores or interview phases.

Implemented read changes:

- State run lookup selects one row with summary columns and `LIMIT 1`.
- Activity reads preserve the same 40-snapshot observation window and full run-summary history,
  loading code only for the latest snapshot and test JSON only for the last visible run.
- Seed checks batch ID/metadata reads into one query; seed edits and administrator overrides retain
  their existing behavior.

Equal-time run ordering now has an ID tie-break, so it is deterministic; a random UUID is not a
submission sequence. A future schema should supply an explicit monotonic run sequence if strict
same-timestamp chronology is required. Snapshot sequence uniqueness, distributed locking and
immutable assessment assets remain unresolved.

## 8. Proposed multi-role assessment design

This section is **design only**. It does not describe newly implemented routing or UI.

Introduce a versioned role profile with `role_key`, aliases, seniority expectations, required skill
coverage, supported task types, approved question IDs, rubric version, time boxes, hint/accommodation
policy and review requirements. Recruiters choose and confirm the role; resume/title inference is
an assistive suggestion, not the authority.

Plan preparation should persist an immutable assessment manifest: role/rubric versions, selected
question version/content, prompts/models, approved accommodations, configured language/tools and
required coverage. Reject absent content/tools before candidate start. A running interview and
later re-score must refer to the same versioned assets.

Proposed additional workspaces: SQL with disposable datasets, Python notebook/data analysis with
controlled packages, isolated rendered frontend tasks, product case documents, content drafting and
editing, and synthetic market-data/backtest tasks. Each needs artifact persistence, deterministic
checks where suitable, rubric evidence and candidate-visible instructions. These cannot be replaced
by renaming a generic coding round.

Role plans and assessment dimensions for all ten requested roles are specified in
[role-interview-flows.md](docs/role-interview-flows.md). Human calibration, accessibility review and
rubric agreement are release criteria, not presumed outcomes.

## 9. Performance and observability

Distinguish candidate-perceived latency from server-only and model-only timing:

`answer endpoint delay + upload/network + API/admission wait + reads/policy + model prefill/decode
+ persistence + speech startup`.

Deterministic turns omit the model segment. Warm-up and filler acknowledgments already existed;
filler masks silence but does not reduce completion latency. The pooled HTTP client already existed.
This revision does not claim those as new optimizations.

Measure endpoint p50/p95/p99, time from answer completion to audible reply, provider queue versus
inference time, token counts, timeout/fallback frequency, DB query volume/payload size, code-run
queue/runtime and browser startup bytes. Segment by track, model, cold/warm state and concurrent
sessions. Existing LLM logs, audits, network telemetry and metrics are useful inputs, but a complete
cross-layer correlated latency trace is still needed.

[Optimization record](docs/optimization-review.md) and [raw benchmark](docs/optimization-benchmark.json)
provide measured local results, limitations and a proposed load-test matrix.

## 10. Failure handling, security and release checks

| Failure | Existing behavior / remaining requirement |
|---|---|
| LLM missing, unavailable or invalid JSON | Deterministic live fallback; heuristic scoring with human review |
| Required prompt missing during track selection | Can change track; proposed explicit preflight failure |
| Background worker crash | Primary jobs persist/recover; optional polish/observer can be lost |
| Sandbox timeout or compile/runtime failure | Stored as execution evidence; environment failure needs separation from candidate failure |
| Stale/mismatched editor section | Rejected by workspace guard |
| Concurrent state mutation | Process-local locks only; distributed correctness not guaranteed |
| Media/PII growth | Define retention and delete/export policy; deployment-specific review needed |
| Database evolution | Add migration tooling; `create_all` cannot migrate existing columns/indexes |

Tests cover actual policy/evidence semantics rather than merely asserting that optimized code was
called. Added regressions verify activity progress/streaks/failure evidence, empty history, latest
summary projection, idempotent/admin-safe seeding, UTF-8 limits and concurrent cooldown admission.
Existing technical E2E tests exercise deterministic offline coding and verbal flows. Live-model,
concurrency-at-scale and all-ten-role validation remain outstanding.

## 11. AMD dual-GPU runtime extension (31 October 2026)

`BUDDY_LLM_RUNTIME=amd_dual_gpu` selects a preloaded Dual GPU Studio deployment with independent live
and background lanes. It overrides provider/model pins without editing stored prompts, disables hosted
fallback, uses the OpenAI-compatible gateway with existing structured-output contracts, skips Ollama
detection, and separates circuit breakers. Background work can proceed alongside live inference.
Startup validates lane/device isolation and context before starting jobs. Candidate execution defaults
to Docker; voice remains separately configured. The operator owns model loading/unloading.

See [AMD integration](docs/amd-dual-gpu.md) for exact routing, configuration precedence, failure modes,
rollback and hardware acceptance checks. This is an HTTP integration, not an embedded ROCm runtime;
physical GPU validation remains outstanding. The original default runtime remains available.
