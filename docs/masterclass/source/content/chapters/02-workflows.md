---
id: workflows
num: 2
part: "Orientation"
title: "Product workflows: onboarding, challenge configuration and assignment"
labels: "{impl} Admin pages, assignment difficulty layers, coding topics and the coding round are implemented; several are local additions (improved mode)."
summary: "A recruiter creates a candidate, configures a challenge (track, question bank, tuning, coding topics, coding round) and assigns it with optional per-candidate difficulty. Difficulty resolves most-specific-first and is written back into existing configuration keys, so every reader sees the effective values without new code paths."
---

## A. Learning objectives

::: objectives
- Describe every human step from "new candidate" to "reviewer decision" and the API route behind it.
- Explain how a challenge's `alan_configuration` JSON drives the interview, and which keys matter.
- Resolve the effective difficulty for any combination of challenge and assignment settings.
- Explain the design pattern "resolve once, write back into the existing key" and why it avoids changing every reader.
- Infer an interview level from a job description exactly as `infer_level_from_job_description` does.
:::

## B. Prerequisite knowledge

[[ch:system]] (the three engines). Basic JSON. A regular expression reads text left to right and reports matches; `(?<![A-Za-z])` is a *look-behind* that asserts the previous character is not a letter (a word boundary that also works next to punctuation).

## C. First-principles explanation

**Configuration as data.** An interview product has many variants: role, level, length, which skills to probe, whether to include code. Two ways exist to support them. *Code per variant* puts branches in the engine; every new variant is a deploy. *Configuration as data* stores the variant as a document read at run time; the engine interprets it. Alan uses the second: each challenge row carries an `alan_configuration` JSON object. This keeps the engines generic, lets a recruiter change an interview without a release, and makes the variant visible in the database for audits. The cost is validation: a typo in a JSON key is not a compile error. Alan's answer is normalisation functions that accept known spellings and aliases (`"intermidiate"` maps to `intermediate`) and ignore anything else, falling back to the code default.

**Layered settings.** The same knob (difficulty) is legitimately set at two scopes: for every candidate of a role (challenge) and for one candidate (assignment). The general rule for layered configuration is *most specific wins*, as in CSS cascade or Kubernetes overrides. It is predictable as long as each layer has a clear owner and the resolver records **where** the final value came from — Alan's assignment list shows the effective value and its source.

**Write-back resolution.** Instead of teaching every reader about layers, `apply_layers` produces a copy of the challenge configuration with the effective values written into the keys that already existed (`interview_tuning.difficulty`, `technical_interview.target_level`). This is an adapter: old readers keep working, new behaviour appears everywhere at once. Use it when many consumers read one shape; avoid it when consumers need to know the provenance (then pass the source explicitly, as the assignment API does).

## D. Visual explanation

::: fig admin_workflow

::: fig difficulty_layers

Read [[fig:difficulty_layers]] per row. A blue box is a per-candidate setting stored in `alan_assignment_difficulty`; a grey box is a per-challenge setting. The green box is the configuration key the planners actually read.

## E. Mathematical foundations

Level inference is a small decision function over two signals: required years *y* (the largest minimum the text states) and seniority words.

::: eq level
level(JD) = hard if max(y) ≥ 6; easy if max(y) ≤ 2; intermediate if 3 ≤ max(y) ≤ 5; otherwise by words: hard if senior ∧ ¬junior, easy if junior ∧ ¬senior, else intermediate
:::

::: example Worked example
JD text: "Senior Data Scientist. 3-5 years of experience with Python; contract extendable to 2 years."

1. `_YEARS_RE` finds "3-5 years" (a range, so explicit) → 3, and "2 years".
2. For "2 years", the 50-character window has no experience word, and the match is not explicit → ignored. This is the guard against "contract extendable to 2 years".
3. max(y) = 3 → **intermediate**, even though the word "Senior" appears: years decide first.
4. `DEPTH_FOR_DIFFICULTY["intermediate"]` = `standard`, so `auto` depth becomes standard.

Interpretation: the rule prefers a stated number over a title word. Limitation: a title-inflated posting ("Senior … 2+ years") is classed easy.
:::

## F. Algorithms and data structures

The difficulty resolver is a chain-of-responsibility lookup, O(L) for L layers (here 4). Pseudocode:

```text
for layer in (interview, coding):
    for source in CHAIN[layer]:                 # most specific first
        v = normalise(source.value)              # aliases → canonical, junk → None
        if v is not None: effective[layer] = (v, source.name); break
    if effective[layer].value == "auto":
        effective[layer].value = infer_level_from_job_description(jd)
write effective values into a deep copy of alan_configuration
```

Edge cases handled in code: `easy/intermediate/hard` given for the coding layer map to `L3/L4/L5` (`LEVEL_FOR_DIFFICULTY`); nothing set anywhere leaves the configuration unchanged, so old challenges behave as before.

## G. Actual repository implementation

| Step | UI page | Route | Code |
|---|---|---|---|
| Create candidate, upload résumé, photo | Candidates | `POST /api/local/candidates`, `…/{userId}/resume`, `…/avatar` | [[src:backend/alan/api/local.py]] |
| Read text from a résumé or JD file | (shared) | `POST /api/local/documents/extract_text` | [[src:backend/alan/api/document_text.py]] |
| Configure challenge | Challenges | `POST/PUT /api/local/challenges` | `alan_configuration` JSON |
| Pick coding topics | Challenges, Assignments | `GET /api/local/coding-topics` | [[src:backend/alan/tech/constants.py#CODING_TOPICS]] |
| Assign with difficulty | Assignments | `POST /api/local/assignments`, `PUT …/{id}/difficulty` | [[src:backend/alan/services/alan/difficulty_layers.py#apply_layers]] |
| Start as candidate | Start interview | session create + consent + device check | [[src:backend/alan/services/alan/session_service.py#SessionService]] |
| Manage prompts | AI prompts (admin) | `/api/admin/get_alan_ai_prompts` … | [[src:backend/alan/services/admin/alan_ai_prompt_service/__init__.py]] |
| Record a voice | Voice clone | `/api/local/voice/...` | [[src:backend/alan/api/voice_clone.py]] |
| Diagnose | Health | `GET /api/local/health` | [[src:frontend/src/pages/local/HealthPage.tsx]] |

The configuration keys the engines read (all optional):

::: tcap cfg_keys | Keys of alan_configuration read by the engines
| Key | Effect | Reader |
|---|---|---|
| `technical_interview` {format, target_level, languages, sections, coding_topics, role_family} | technical track | `tech/resolver.py`, `tech/plan.py` |
| `domain_interview` {domain, application, …} | domain track | `domain_track_resolver.py` |
| `question_bank` (list or `"auto"`) + `question_bank_count` | bank plan, verdict = mean answer score | `brain/question_bank.py` |
| `interview_tuning` {difficulty, depth} | follow-up depth, optional stages | `brain/interview_tuning.py` |
| `difficulty.overall` | challenge-wide default layer | `difficulty_layers.py` |
| `coding_round` {enabled, minutes, topics} | spoken role + short coding round | `services/alan/coding_round.py` |
| `company_faq` | answers to candidate questions | brain orchestrator |

`apply_layers` runs inside `PromptStore.get_challenge_alan_configuration`, so it is the only lookup the planners, the question-bank cache and Alan Tech use:

::: excerpt backend/alan/services/alan/difficulty_layers.py | 1-26 | most specific

Depth is enforced in code, not only in the prompt: light depth caps follow-ups at `LIGHT_MAX_FOLLOWUPS_PER_STAGE = 1` and `LIGHT_MAX_FOLLOWUPS_TOTAL = 6`; deep allows `DEEP_MAX_FOLLOWUPS_TOTAL = 18` ([[src:backend/alan/services/alan/brain/interview_tuning.py#DEEP_MAX_FOLLOWUPS_TOTAL]]).

**Candidate side.** The candidate sees only assigned challenges, without the interview configuration (Round 7 security fix). `InterviewFlow.tsx` walks consent → device check (microphone level, camera, optional speech check) → room. Consent is recorded server-side (`POST /alan/sessions/{id}/consent`) and the session state machine refuses to skip it ([[ch:state]]).

## H. End-to-end worked example

A recruiter wants a Platform Engineer coding interview that is hard overall but gentle in conversation for one junior-sounding candidate.

1. Challenge: `technical_interview` with `format: tech_screen`, `difficulty.overall: hard`, coding topics `["graphs", "heaps"]`.
2. Assignment for candidate C: `interview: easy`, others unset.
3. Resolution: interview layer → `assignment.interview = easy` (first in chain). Coding layer → assignment coding unset, assignment overall unset, challenge `target_level` unset → challenge overall `hard` → `L5`.
4. Written back: `interview_tuning.difficulty = easy` (depth follows: light), `technical_interview.target_level = L5`.
5. Planner: spoken parts at L3 wording (`interviewLevel`), coding problem chosen for topic graphs first, then L5 difficulty, then role family *platform* ([[ch:tech-engine]]). Log.md records this exact combination live: "Platform overall hard + interview easy → coding L5 critical_path, spoken L3" {M}.
6. The hire bar stays at the coding level (L5), as Round 9 states.

## I. Architecture and design rationale

::: tcap diff_alts | Ways to add per-candidate difficulty
| Option | Change size | Risk | Chosen? |
|---|---|---|---|
| Teach each reader about layers | every planner and scorer | missed reader = inconsistent interview | no |
| Separate "effective config" table | migration + sync | stale copies | no |
| Resolve at the single lookup and write back {impl} | one function | readers cannot see provenance | yes |

{INF} The single-lookup choice is cheap only because `get_challenge_alan_configuration` was already the one path every reader used; the Round 9 log says so explicitly.

## J. Failure scenarios and edge cases

- **Unknown spelling** ("very hard"): normalised to None → falls through to the next layer; no error is shown. Weakness: a recruiter may believe a value took effect. Mitigation: the assignment list displays effective values and their source.
- **`auto` with no job description**: inference returns None → defaults (`intermediate`, `standard`).
- **Topic with no problem near the level**: selection falls back to difficulty and role ranking; Round 11 added problems so every topic has one within one step of every level.
- **Coding round on a technical challenge**: ignored; it applies to spoken-only roles.

## K. Performance analysis

Resolution is microseconds of dictionary work per lookup; it does not appear in any measured latency. The cost that matters is indirect: a `question_bank: "auto"` challenge triggers a background bank write when saved (`_warm_auto_question_bank`), {{fact:bank_bar}} applies at scoring time, and a bank plan needs no LLM plan call (plan wait 45–75 s → 0 for fixed banks, log.md Round 6 {M}).

## L. Testing and verification

`test_interview_tuning.py` covers aliases, depth enforcement and JD inference; `test_role_coding_bank.py` includes layer resolution cases; `test_question_bank.py` covers bank plans. A useful missing test: a property-based check that for random layer assignments the resolver always returns the most specific non-null value (the rule is simple enough to state as an invariant).

## M. Improvements and production considerations

{PROP} Validate `alan_configuration` against a JSON Schema when a challenge is saved and show unknown keys as warnings. {PROP} Store the effective configuration snapshot on the session row, so a later edit of the challenge never changes how a finished interview is interpreted (coding problems are already pinned this way, Round 13).

## N. Common misconceptions

::: myth
**"Hard difficulty means a harder hire bar."** No: the bar table depends on the coding level (`target_level`); interview difficulty changes wording and depth.
:::

::: myth
**"Years in the JD are counted wherever they appear."** Only with an explicit marker ("5+", "3-5", "at least") or an experience word within 50 characters; "under 3 years" is an upper bound and is skipped.
:::

## O. Key takeaways

::: takeaway
1. Challenges are configuration-as-data; `alan_configuration` drives track, bank, tuning, topics and coding round.
2. Difficulty has three layers (overall, interview, coding) at two scopes; most specific wins.
3. Effective values are written back into existing keys at the one configuration lookup.
4. `auto` uses stated years first, then seniority words.
5. Depth limits are enforced in code, not just requested in the prompt.
6. Candidates never see the interview configuration.
:::

## P. Interview preparation

::: interview
**Q. Why resolve layered settings at read time rather than when the assignment is saved?** Because the challenge can change after the assignment; read-time resolution always reflects the current layers. The trade-off is that a running interview could see a changed challenge — pinning a snapshot per session fixes that. Related deep dive: [[q:Q03]].
:::

## Q. Practical laboratory

::: lab Lab 2 — predict, then verify, an effective difficulty
1. In `.venv-win\Scripts\python.exe`, run:

```text
from alan.services.alan.brain.interview_tuning import infer_level_from_job_description as f
print(f("Senior engineer, 3-5 years experience"))      # expect intermediate
print(f("Graduate developer role"))                      # expect easy
print(f("Staff platform engineer"))                      # expect hard
```

2. Expected output: `intermediate`, `easy`, `hard`.
3. Verify the write-back: assign a test candidate with `interview: easy` on the hands-on Alan and read the assignment list; the source column shows "assignment".
4. Troubleshooting: run from the `backend` folder (or set `PYTHONPATH=backend`) so `alan` imports.
:::
