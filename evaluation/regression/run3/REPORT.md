# Alan live test, run 3: transcripts, gaps and model performance

Run 30 Nov 2026 after all three rounds of fixes (see `log.md` in the project root).

- **Models:** Qwen3-8B Q4_K_M on the RX 9070 XT (live replies) and Qwen3.8-27B Q4_K_M on the R9700 (plans and scoring), llama.cpp b11699 ROCm, thinking off.
- **Interviews:** 15 synthetic interviews (5 roles × strong, vague, repeater), run three at a time.
- **Model calls:** 296, with no errors.

Files in this folder:

- `all-transcripts.txt`: all 15 transcripts, with Alan's per-turn label for each answer and the verdict.
- `analysis.json`: per-interview checks and reply times, plus model calls by type.
- Earlier runs for comparison are in `../alan-quality-live-2026-11-29/` (run 1, before the fixes) and `../alan-quality-live-2026-11-29-fixes/` (run 2).

## 1. Verdicts

| Role (track) | Strong | Vague | Repeater |
|---|---|---|---|
| Software developer (technical) | Hire, proceed | No hire, review | Hire, proceed |
| Data scientist (domain) | **Fail**, review ¹ | Fail (never used the tools) | Fail (3 stages insufficient) |
| Business analyst (domain) | **Pass, proceed** | Fail (never used the tools) | Fail (3 stages insufficient) |
| Product manager (general) | Real, proceed | **Fake, fraud review** ² | Real, proceed |
| HR business partner (general) | Real, proceed | Uncertain, review | Real, proceed |

How this compares across the three runs:

| | Run 1 | Run 2 (rescored) | Run 3 |
|---|---|---|---|
| Strong candidates proceeding | 3 of 5 | 4 of 5 | 4 of 5 |
| Vague candidates proceeding | 1 of 5 (HR) | 0 | 0 |
| Vague candidates sent to fraud review | 1 (PM) | 0 | 1 (PM, see note 2) |

1. **Strong data scientist.** My synthetic candidate answered three questions with unrelated answers (turns 8, 10 and 14), and the live 8B labelled two good direct answers "generic" (turns 18 and 20). The 27B scorer then judged the hands-on evidence insufficient. Part harness, part gap 1 below.
2. **Vague PM.** This isn't the "vague means fraud" problem fixed in round 2. The 27B scorer marked one claim as a **WRONG_CLAIM**, a contradiction: the résumé says "drove product strategy", while the candidate said "my manager handled most of the decisions". By the rules, a contradiction plus a second concern is FAKE. Whether that should go to fraud review or to the recruiter is a policy decision for you.

## 2. Conversation quality across the three runs

| Check (all 15 interviews) | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| Questions asked again | 39 | 19 | **16**, nearly all the one intended re-ask |
| Prompt example read aloud ("…dashboard numbers are actually correct?") | 9 | 0 | **0** |
| Planned question replaced by "Could you walk me through that in a bit more detail?" | 7 | 5 | **0** |
| "The candidate" / "Fictional" spoken | 0 | 0 | **0** |
| New interview question after the candidate's questions | 0 | 0 | **0** |
| Turns for the vague data scientist / analyst | 30 / 31 | 20 / 20 | **21 / 20** |
| Alan turns in general-track interviews (PM, HR) | 8–10 | 8–10 | **11–13** |
| General plans topped up to four topics by code | — | — | **6 of 6** |
| Domain plans that fell back to the slow full prompt | 1 | 1 | **0 of 6** |

Behaviour seen working in the transcripts:

- **City question:** asked again once when the opening reply didn't name a place.
- **Recycled answer:** named once, then Alan moves on.
- **"I'm not sure":** accepted without a false "you told me earlier".
- **Candidate questions:** answered from the FAQ or job description.
- **Weak code:** "your last run passed 2 of 3 tests" offered once, then Alan moves on.
- **Weak interview:** the close is neutral.

## 3. Model performance

### Live replies (RX 9070 XT, Qwen3-8B, three interviews at once)

| Call | Calls | Median | 95th percentile | Output tokens (median) | Decode speed |
|---|---|---|---|---|---|
| `m4_domain`, domain answer evaluation | 128 | 2.09 s | 3.40 s | 120 | about 71 tok/s |
| `m4_evaluator_fast`, general answer evaluation | 68 | 1.85 s | 2.76 s | 136 | about 74 tok/s |
| `dynamic_followup`, follow-up question writing | 18 | 0.72 s | 2.21 s | 21 | — |
| `m4_tech`, technical probes | 11 | 1.21 s | 1.77 s | 58 | — |

Time for Alan's reply after an answer arrives (median per interview):

- **Domain:** 1.6–3.3 s, slowest 6.8 s.
- **General:** 1.7–2.1 s, slowest 4.0 s.
- **Technical:** under 0.1 s, since code decides most turns, and slowest 2.1 s.

The candidate also waits about 1.7 s for the end of their answer to be detected, plus the start of speech. No live call waited in a queue.

### Background work (R9700, Qwen3.8-27B)

| Call | Calls | Median | Time queued (median) | Output tokens (median) |
|---|---|---|---|---|
| `m1_domain_compact`, domain plan | 6 | 36.6 s | 33.5 s | 1,120 |
| `m1_plan`, general plan | 6 | 36.3 s | 39.5 s | 1,104 |
| `m5_scorer_summary`, reviewer summary | 6 | 68.2 s | 5.0 s | 1,882 |
| `m5_scorer`, general scoring | 6 | 45.0 s | 10.7 s | 1,279 |
| `m5_scorer_domain`, domain scoring | 6 | 30.2 s | 18.5 s | 730 |
| `m5_tech`, technical rubric | 6 | 21.1 s | 16.3 s | 611 |
| `evidence_extractor` | 12 | 10.7 s | 10.6 s | 254 |
| `tech_observer`, live code observer | 2 | 2.3 s | **588 s** | 52 |

The 27B decodes at about 22–31 tok/s.

- **Plans:** ready 42 s to 7.5 min after session creation, with all 15 created at once. Run 2 took up to 10.2 min; due plans now run before scoring.
- **Scoring:** about 1–3 min per domain or general interview, and about 9–10 min per technical one.

## 4. Gaps that remain, with suggested fixes

| # | Gap | Evidence | Suggested fix |
|---|---|---|---|
| 1 | **The live 8B still labels good answers "generic"** | Strong data scientist, turns 18 and 20; this decides which follow-up is asked | Try a bigger live model on the 9070 XT (for example a 14B at Q4, about 9 GB, which fits in its 16 GB), or thinking on for `m4_domain` on the hands-on stages only (costs about 1 s per turn). Measure both against these 15 transcripts. |
| 2 | **The code observer is stale.** It runs on the background GPU and waited about 10 min behind plans and scoring. | `tech_observer` queued a median of 588 s | Run it on the live 9070 XT lane (it is short, about 50 tokens), or skip it when the background queue is busy. |
| 3 | **A WRONG_CLAIM with one more concern means FAKE / fraud review** | Vague PM | Decide the policy: keep, or send "one contradiction plus vague answers" to the recruiter instead of fraud review. |
| 4 | **Off-topic answers labelled "generic" aren't re-asked.** Only off-topic answers labelled "specific" are caught. | Strong data scientist, turns 10 and 14 (harness answers) | Re-ask once whenever the evaluator says `answeredQuestion: no`, whatever the label. |
| 5 | **Technical scoring takes 9–10 min** | Several 20–70 s 27B calls in sequence | Fine while nobody waits. To shorten it, run the reviewer summary after the verdict is shown (the domain track already shows the decision first). |
| 6 | **Plans still queue on one GPU** (about 38 s each) | Up to 7.5 min when 15 sessions start together | Write the plan when the interview is assigned, not when the candidate opens the link. |
| 7 | **Recycled answers barely affect the verdict** | The developer, PM and HR repeaters proceed after recycling two answers | They're recorded as non-answers and shown to the reviewer as a concern. Decide whether two recycled answers should cap the verdict at "review". |
| 8 | **"Okay." / "Got it." openers** | 5–8 per long interview | Low priority: rotate or drop more lead-ins on the domain track, as already done on the technical track. |

## 5. Caveats

- The synthetic candidates answer by keyword matching, so some answers don't fit the question. That affects some results (note 1).
- Only each interview's first answer was spoken, as synthesised audio. No real microphone or browser was used.
- Thinking was off for every model call, as in the earlier runs.
