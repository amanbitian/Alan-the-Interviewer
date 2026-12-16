# Optimisation log: interview quality, verdicts, speed and local-only running

Work done 29–30 Nov 2026. Every behaviour change below is active only in **improved fidelity mode**
(`ALAN_FIDELITY_MODE=improved`, the default). **Production mode** keeps the ported behaviour exactly,
so the parity tests still pass.

- **Backup:** the code before any of this is in `backups/before-interview-quality-2026-11-29/`
  (backend code, prompts, tests and frontend source).
- **Git:** the project isn't a git repository, so that backup is the only way back.

## How each round was checked

| Check | Result |
|---|---|
| Full test suite before any change (baseline) | 1,246 passed, 20 failed, 14 errors. The failures and errors come from tests that need Docker (code-runner and coding end-to-end tests), two model-client tests and two audio tests. |
| Full test suite after the last change | 1,276 passed, and exactly the same 20 failures and 14 errors as the baseline. The 30 new tests are in `backend/tests/test_interview_quality.py`. |
| Live run 1 (`data/alan-quality-live-2026-11-29/`) | 15 synthetic interviews on the dual GPUs, before the verdict fixes |
| Live run 2 (`data/alan-quality-live-2026-11-29-fixes/`) | Same 15 interviews after rounds 1–2, then rescored with the round 2 rules |
| Live run 3 (`data/alan-quality-live-2026-11-30/`) | Same 15 interviews after round 3 |

Live setup for all three runs: Qwen3-8B Q4_K_M on the RX 9070 XT (live replies) and Qwen3.8-27B Q4_K_M on
the R9700 (plans and scoring), both on llama.cpp b11699 ROCm through a private Dual GPU gateway on port
18090, with Alan on port 18100 and its own test database. Model thinking was off for every call.

---

## Round 1: question and answer behaviour, local-only speech, speed

### New module: `backend/alan/services/alan/brain/conversation_guard.py`
All pure functions, with no database or model calls.
- `clean_spoken_line`: the last check before Alan speaks.
  - It turns third-person wording into second person ("How does the candidate use…" → "How do you use…").
  - It turns instructions into questions ("Ask the candidate to describe…" → "Could you describe…?").
  - It drops the "Fictional" test-data prefix.
  - It rejects any line containing plan internals (stage ids, JSON keys, braces).
- `find_repeated_answer`: spots an answer that repeats an earlier one, by word-sequence overlap.
- `count_similar_questions`: spots a question Alan already asked, ignoring the acknowledgement in front of it.
- `duration_already_given`: spots "how many years" when the candidate already said it.
- `keep_acknowledgement`: an acknowledgement is spoken only after an answer that met the bar.
- `interview_format_line` / `with_interview_format`: the "Here's how this will go" opening.
- Candidate-question detection, and the honest reply ("I'll pass it to the recruiting team").

### General and domain interview logic (`brain_orchestrator.py`)
- **Interview memory:** every question and answer so far is read once per turn.
- **Recycled answer:** named once and the question re-asked; the second time, Alan records a non-answer and moves on.
- **No repeat questions:** a follow-up or planned question already asked this session is skipped. A planned "how many years" question is skipped when the years are already known.
- **Phase order:** the domain script's candidate-questions stage is moved to the end, and nothing new is asked after it. (In the original script, `final_approach` came after the candidate's questions.)
- **Opening:** the general and domain tracks say what the interview covers before the first question.
- **Candidate questions:** answered honestly, at most twice, then the close.
- **Off-topic answers:** two off-topic answers in a row move on, instead of a third re-ask.
- **Fewer echoes:** a new acknowledgement rotation for the domain track (`domain_ack_planner.py`) with fewer "Right — <your answer>" echoes and no "That helps".

### Every track
- `orchestrator_service.py` runs `clean_spoken_line` on every turn Alan creates.
- Plan time (`plan_generator.py`): the same repair is applied to every planned question, and quiz-style or two-part questions are logged.

### Technical track (`tech/brain.py`, `tech/profile.py`, `tech/bank/conversational.py`)
- **Memory across sections:** a recycled answer is named once; after that Alan stops probing.
- **Covered follow-ups skipped:** a prepared follow-up the candidate already answered is skipped (the new `coveredIf` phrases). For example, "what breaks at 10× load?" is skipped after the candidate covered it.
- **Re-ask wording:** the full open question is re-asked, including a "Walk me through…" instruction.
- **Varied lead-ins:** they rotate instead of "Okay." every time.

### Prompts
- **The fast domain planner** (`compact_domain_plan.py`) produced most of the bad questions. Its stage goals said "the candidate", "how long" and "which built-in capability", and the model copied them. The goals were rewritten, and question rules were added: speak to "you", one ask per question, no trivia, no years questions after the opening, scenario questions, the job's scope.
- **`m1_domain.md`, `m1_plan.md` and `dynamic_followup.md`:** the same question rules.
- **`m4_domain.md`:** the two fields the code threw away (`chosenShape`, `ackReasoning`) were removed, and the others shortened. The live evaluator output dropped from about 170 to about 128 tokens per turn.
- **Version lock:** the fast domain planner only runs when the `m1_domain` prompt version equals `STOCK_COMPACT_PLAN_VERSION`. The two were bumped together, and a test guards it. (Bumping one alone would silently move every domain plan to the slow prompt: about 130 s instead of about 40 s.)

### Local-only speech and speed (frontend and backend)
- **Browser recognizer off by default:** Chrome's online speech recognizer isn't started while the server transcribes with Whisper, in the interview or in the device check. It's controlled by `ALAN_BROWSER_SPEECH_RECOGNITION=auto|on|off`, with auto as the default.
- **What the candidate sees:** the server's transcript after each answer, instead of live captions.
- **End of answer from the microphone alone:** 1.7 s of quiet after at least 1.5 s of speech, instead of 2.4 s. Answer continuation still catches a candidate who resumes.
- **Thinking filler on every track:** "Mm-hm." when a reply takes longer than 1.8 s (`ALAN_THINKING_FILLER`, `ALAN_THINKING_FILLER_MS`).
- **Files:** `realtime_token_service.py`, `session_service.py`, `speech_to_text_service.py`, `api/schemas/alan_sessions.py`, `frontend/src/lib/answerCapture.ts`, `Room.tsx`, `InterviewFlow.tsx`, `api/types.ts`. The production UI was rebuilt (`frontend/dist`).
- **Checked, no change needed:** hosted voices, hosted models and the voice-analysis service need keys `.env` doesn't set, and the "Dyte" meeting service is a local stub.

---

## Round 2: verdicts and the problems live run 1 found

### Verdict rules
- **Five-year rule** (`domain_interview.py`, `domain_scoring_pipeline.py`): the domain track's "under five years experience" auto-fail is off unless the job description states a minimum, which is then used as the bar. A challenge that sets the rule itself keeps its own setting.
- **"Insufficient" counted per stage** (`types/domain_score.py`): a stage counts only if it never got a specific answer, instead of once per turn. Before, a strong candidate probed three times on one stage reached the threshold on that single stage.
- **Vague is not fraud** (`scoring/m5_tiered_rules.py`, rule `HL1V`): concerns that are only "no knowledge" cap at UNCERTAIN / recruiter review. Wrong claims and impersonation still reach FAKE.
- **Proceed needs evidence** (rule `EV1`): REAL / proceed needs at least one SUPPORTED claim. Before, the vague HR candidate was told "proceed".
- **Missing city** (`scoring/location_v2.py`): not stating a city is no longer a location problem when the device and browser timezone match the profile country.

### Conversation
- **One re-ask at most:** a question the evaluator held as "not an answer" (vague or off topic) is re-asked once, then Alan moves on. An explicit "can you repeat that" or "give me a moment" still works.
- **Re-asks from code:** the re-ask is the open question, written by code. The prompt example "Sure — how would you check that the dashboard numbers are actually correct?" had been spoken 9 times in run 1. The example was also removed from `m4_domain.md`.
- **"I don't know" handling:** an "I'm not sure" answer is recorded and Alan moves on. There's no "you told me earlier" (that had happened 7 times per vague interview). After three in a row, the optional stages are dropped.
- **Neutral close:** after four or more weak answers the sign-off is neutral rather than the planned "really useful".
- **Answer relevance:** both evaluator prompts now return `answeredQuestion: yes | partly | no`. A concrete answer to a different question is re-asked instead of graded as good.
- **City question:** code checks whether a place was named, and re-asks once with "Which city are you joining from today?".
- **Candidate questions:**
  - Answered from the challenge's FAQ entries (`company_faq`) or the job description's summary.
  - Otherwise Alan promises a follow-up, and the second time says "I'll pass that on too".
  - These turns are not graded.
- **Technical track:**
  - No "Makes sense." before the next question after a weak answer.
  - "I'm done" with failing visible tests gets one offer: "your last run passed 2 of 3 tests, want another look?". If the candidate declines, Alan moves on without the extension questions.
  - Alan never repeats its previous line in the coding and testing phases.
- **Hidden tests:** four trap cases added to the balanced-brackets problem. A count-only solution passed 7 of 10 before.
- **Wording:**
  - The opening names every tool and keeps the domain lowercase.
  - Tool-irrelevant stages no longer get a forced "In Python, …" prefix.
  - The general-track planner prompt asks for at least four topics.

### Second fixes after live run 2
- The evidence rule counts a supported claim on any stage. The job-fit stage had been skipped, which made the strong PM and HR candidates UNCERTAIN.
- When the 27B scorer rates application proficiency or workflow execution **Strong**, the counting rules based on the live 8B model's per-turn labels no longer force a fail. The conflict is recorded instead. This fixed the strong business analyst, whose complete workflow the 8B labelled "generic".
- The practical-workflow rule no longer fails a stage that later got a complete answer.

---

## Round 3: remaining gaps from live run 2

- **The verifying-correctness question was lost in 5 of 6 domain interviews.**
  - *Cause:* the planner goal said "proves", the model wrote "prove", and the tone filter replaced the whole question with "Could you walk me through that in a bit more detail?".
  - *Fix:* the goal now says "shows", and accusatory words are softened in every planned and live question ("prove" → "show", "did you really" → "did you") instead of the question being thrown away.
- **Quiz-style follow-ups:**
  - The compact planner's fixed follow-ups were rewritten as situation questions.
  - Any recall question not tied to the candidate's own work gets turned into one, live and at plan time. For example, "What SQL window function would you use…?" → "From your own work: what SQL window function did you use…?".
- **Short general track:** code now adds standard topics (project focus, role credibility, something that didn't go to plan) until there are at least four, because the planner ignored the prompt rule.
- **Role summary once:** the job-description summary is given once per interview.
- **Live evaluator:** `m4_domain.md` now says a short, in-order workflow with named artifacts is "specific".
- **Planning speed:**
  - Due plan jobs now run before scoring jobs (`queues.py`).
  - The compact domain planner repairs small slips (two questions in one, a bad tool index, a tool marker on a non-tool stage) instead of falling back to the slow prompt.
  - It also logs the reason when it does give up.
- **Speech recognition:**
  - *Test:* the Whisper vocabulary hint was tried on the 15 recorded answers. It fixed "PowerBuy" → "Power BI" and "scikit learn" → "scikit-learn", and never added a word.
  - *Name list cleaned up:* plan field names, "Fictional" and ordinary capitalised words are gone (they had pushed Whisper into Title Case), and languages are properly capitalised.
  - *Now on by default* in improved mode (`ALAN_WHISPER_VOCABULARY`).

---

## Results of live run 3 (after all rounds)

Full report: `data/alan-quality-live-2026-11-30/REPORT.md`.

| | Run 1 | Run 2 (rescored) | Run 3 |
|---|---|---|---|
| Strong candidates proceeding | 3 of 5 | 4 of 5 | 4 of 5 |
| Vague candidates proceeding | 1 of 5 | 0 | 0 |
| Questions asked again (15 interviews) | 39 | 19 | 16 |
| Prompt example read aloud | 9 | 0 | 0 |
| Planned question replaced by the generic fallback | 7 | 5 | 0 |
| General-track Alan turns | 8–10 | 8–10 | 11–13 |
| Slowest plan with 15 sessions created at once | 10.2 min | 10.2 min | 7.5 min |
| Live evaluator, median / 95th percentile | 2.3 s / — | 2.0 s / — | 2.1 s / 3.4 s (domain), 1.9 s / 2.8 s (general) |
| Model errors | 0 | 0 | 0 of 296 calls |

## New and changed settings

| Setting | Default | What it does |
|---|---|---|
| `ALAN_BROWSER_SPEECH_RECOGNITION` | `auto` | `auto`: the browser's recognizer is off while the server's Whisper is available. `on` / `off` force it. |
| `ALAN_THINKING_FILLER` | on | Spoken "Mm-hm." while a slow reply is written (general and domain tracks) |
| `ALAN_THINKING_FILLER_MS` | 1800 | How slow a reply must be for the filler |
| `ALAN_WHISPER_VOCABULARY` | on in improved mode | Tool names from the plan are passed to Whisper as a hint |

All are documented in `.env.example`. `toDo.md` section 3 is updated.

## Known limits

- The synthetic candidates answer by keyword matching, so some answers don't fit the question. Some
  strong-candidate results are affected by that, not by Alan.
- No real microphone, voice or browser was used. Only each interview's first answer was spoken audio
  (synthesised).
- Thinking stayed off for every model call in all three live runs.
- The live 8B evaluator still decides which follow-up to ask. The verdict no longer depends on its
  per-turn labels when the 27B scorer disagrees.

## Model benchmark (30 Nov 2026): Qwen3 vs Gemma 4

Full report: `data/model-benchmark-2026-11-30/REPORT.md`. No Alan code was changed.

- **Method:** the recorded run-3 requests were replayed on the gateway. That covered 214 live calls and 12 plans. All 15 interviews were also rescored with each large model.
- **Live lane (9070 XT):**
  - Qwen3-8B: 87.8% agreement with hand labels, 1.5 s per judgement.
  - Gemma 4 12B QAT: 92.1% agreement, but 8.6 s per judgement on the 9070 XT. The desktop uses about 7.4 GB of that card. On an empty card it takes 3.3 s.
  - Both models score about 93% on the domain track. The gap is on the general track: 75% for Qwen vs 87.5% for Gemma.
- **Background lane (R9700):**
  - Qwen3.8-27B: 12 of 15 expected verdicts on rescore. Live run 3 gave 13 of 15.
  - Gemma 4 31B QAT: 14 of 15, but about 25% slower.
  - Gemma also writes `[TOOL 0]` placeholders into 16 of 102 domain questions, which would be spoken.
  - Rescoring with the same model changed 2 of 15 verdicts, so a one-interview difference is noise.
- **Decision so far:** keep both Qwen models. Suggested next fixes, all numbered as in the report's gaps table:
  - Fix 1: re-ask when the judge says "partly" answered.
  - Fix 2(c): add general-track examples to the judge prompt.
  - Fix 5: handle `[TOOL n]` in plan questions.
  - Fix 7: steadier scoring.

## Round 4 (30 Nov 2026): production-readiness items (in progress)

Improved mode only; production mode unchanged. No live or GPU run after these changes: you will check them with your eval dataset.
Full backend suite: 1 failure before the last test fix (fixed), from 20 failures + 14 errors at baseline.

- **Repeatable outcomes:** temperature 0 + fixed seed on every local model call (`ALAN_LLM_REPEATABLE`, `ALAN_LLM_SEED`). Run 4 rescored twice: 15/15 identical verdicts and scores.
- **Answer judgement in parts:** the judges return `dims` (relevance, specificity, completeness, evidence, intent, contradiction); `brain/answer_assessment.py` decides the final label and follow-up focus. Prompts `m4_domain` local-1.5, `m4_evaluator_fast` local-1.4.
- **Evidence ledger:** per-stage list of established parts, so follow-ups never ask for them again.
- **Off-target answers:** re-asked once when "no" or "partly" answered (`off_target_reask`).
- **Follow-ups:** typed by the missing part (ownership, implementation, verification, trade-off, experience), one ask only, no quiz or hypothetical (`followup_directive`, `one_ask`).
- **Plan coverage:** `brain/plan_coverage.py` adds missing must-cover domain stages and uncovered high-importance claims; `[TOOL n]` placeholders fixed and blocked.
- **Claims vs integrity:** contradicted claims alone go to recruiter review (rule HL1C, `ALAN_FRAUD_NEEDS_INTEGRITY_SIGNAL`); impersonation, identity, liveness and outside help still mean fraud review.
- **Closing:** "No more questions" always closes; leaving or the sweeper after Alan's sign-off now completes and scores the session.
- **Speed:**
  - Plan cache keyed on every planner input (`brain/plan_cache.py`, `ALAN_PLAN_CACHE`).
  - Job priority: plan, then verdict, then narrative summary.
  - The "re-run at temperature 0" retry now differs from the first call.
  - A re-entry no longer re-queues a ready plan.
- **Test fixes:**
  - `m1_domain_compact` call type.
  - A stale `m5_tech` think test.
  - Windows clip-path refusal and `file:///C:` handling.
  - The sandbox defaults to Docker off macOS.
  - `.env` `ALAN_TECH_SANDBOX=docker` (the inline comment had broken it).
- **Evaluation kit `evaluation/`:**
  - A question-aware synthetic candidate with 8 personas.
  - 15 regression scenarios plus 120 held-out ones.
  - Tools: `run_live.py`, `analyze.py`, `rescore.py`, `scorecard.py`, `latency_report.py` (p50/p95/p99 per part), `load_test.py` (1/3/5/10 at once), `compare_labels.py` (human labels, kappa) and `regression/replay_judge.py`.

Not done yet:
- Plan at assignment: needs a decision, either a pre-consent "prepared" session or a session-free planner.
- `offline_plan.md` UI rows.
- Duplicate-answer idempotency (row 1.5).
- Retry when the judge's JSON cannot be parsed (`toDo.md` 4.3).
- A recycled-answers verdict cap (policy decision).
- Spoken-text clean-up.
- `evaluation/README.md`.
- A run of the new code.

## Round 5 (30 Nov 2026): eval-dataset gaps (dry tests only, no GPU)

- **Correctness gap closed in logic:** the judges now also return `correctness` (sound / flawed / wrong / unclear) and `verification` (yes / no).
  - A concrete but wrong or flawed answer is never accepted as good. The follow-up asks how they would check it, without hinting at the answer.
  - Prompts: `m4_domain` local-1.6, `m4_evaluator_fast` local-1.5. Both have a worked "confident but wrong" example and a rule not to reward length or fluency.
- **1-5 answer score** (`answer_assessment.answer_score`): computed from the parts on the dataset's rubric anchors, never from length. It is stored per answer as `answerScore`.
- **Eval workbook adapter** (`evaluation/dataset/`):
  - `import_workbook.py` writes visible answers apart from hidden labels and maps the 20 roles to tracks (42 domain, 27 general, 8 technical).
  - Domain tools come from the job description. Résumé roles are parsed. Role folds are for held-out splits.
  - `grade_answers.py` grades all 1,215 answers through Alan's real ResponseEvaluator and assessment code. It reports against the length-only baseline and within length bins.
  - `dry_setup_check.py` covers all 77 scenarios through Alan's API.
  - A `DatasetCandidate` lets live runs answer Alan's own questions with the candidate's dataset answers.
- **Fine-tuning prepared, not run** (`evaluation/finetune/`): `build_sft.py` builds 304 length-balanced training rows and 215 held-out-role rows in Alan's exact request format; `README.md` has the LoRA recipe and acceptance checks.
- **Dry results:**
  - Structure mode: 1,215 of 1,215 answers through the real code path, 0 failures.
  - Oracle mode: the scoring maths reproduces the expected scores exactly.
  - Scenario setup: 77 of 77 on the intended track.
  - Answer matching: 1,215 of 1,215.
  - Full backend suite: 1,318 passed, 0 failed.
- **Not measured yet:** how the real Qwen3-8B fills the new parts. That needs `grade_answers.py --mode real` on the GPUs (about 45-50 min) and must beat the length-only baseline (Spearman 0.82).

## Round 6 (30 Nov 2026): full eval-dataset run on the dual GPUs, then optimisation and a re-run

### What the first live run showed (and what was fixed before measuring)
- **Runner bug:** on Windows the venv `python.exe` is a launcher, so `terminate()` left the old Alan serving. Each "restart" started a second Alan that could not bind, claimed queued plan jobs and died, leaving plans "running" for 40 min (AT-066/067). `run_all.py` now kills the process tree and anything listening on the port.
- **Alan's domain track cannot interview these candidates fairly:** its plan is a fixed 17-stage tool script ("which capability of Python…") and its verdict needs named Python/SQL artifacts. The workbook asks case questions, so every strong candidate failed on "missing hands-on artifacts" (AT-067, expected 4.15 -> FAIL).
- **New: recruiter question bank** (`brain/question_bank.py`, improved mode): `alan_configuration.question_bank` lists the questions; the plan is built from them without an LLM call (plan wait 45-75 s -> 0), Alan asks them verbatim with its own follow-ups and judging, and the verdict is the mean per-question score (pass at 3.5). All 69 non-technical candidates ran this way; the 8 technical ones kept the deep dive + coding round.
- Also fixed: plan insert race (`claim_extraction_service`), a scoring crash in the new code, verdict reasons describing the tool rubric.

### Run 1 (baseline code, question bank) - all 77 candidates, 0 failures
- Live interviews: candidate score MAE 0.30, Spearman 0.717, 97.4% within 1 point; verdict accuracy at 3.5: 77.9%.
- Grader replay, 1,215 answers (live 8B judge): Spearman 0.624, exact 0.354, within-1 0.834, MAE 0.87, mean 2.84 vs 3.38 expected (harsh). Length-only baseline: 0.82 (the workbook's length leak). Within similar-length bins Alan still ranks by content (0.34-0.62).
- Latency: per-turn server time p50 6.4 s / p95 15.2 s; judge GPU time 2.2 s (181 output tokens, prompt cache hits); 29.5 Alan turns per interview.
- Personal review of the biggest disagreements: the workbook label was right in 9 of 11. Alan's two failure modes: correct, terse expert answers called "wrong"/"off-topic" (scored 1-2 vs 4-5), and confidently wrong answers called "sound" (F1 x 100, "payroll is the truth", one TWFE coefficient) scored 4 vs 1-2.

### Optimisations (backend_opt, tuned on role folds 1-3, checked on held-out fold 4)
1. Repeated-answer check measures overlap against the new answer (one shared sentence no longer makes a new answer a "repeat" that is never scored).
2. "Nothing more to add" / "I don't have a concrete method" count as don't-know; non-answers score 1 instead of nothing.
3. Bank questions: an answer scored 4-5 moves on; a weaker one is probed on method, never on "your own project".
4. Acknowledgements that read the answer back are dropped.
5. Correctness second opinion on the 27B when the 8B says wrong/flawed - may only raise the verdict (off for bank stages, which are re-scored).
6. Post-session re-scoring (`brain/answer_rescorer.py`): every bank answer is scored again on the 27B with a short parts-only prompt (~1.8 s, 50 tokens, after the interview); the final per-question score is the rounded mean of the live and background scores.
- Sample comparison (147 answers folds 1-3 / 113 answers held-out fold 4, Spearman): 8B 0.71 / 0.675; 8B+review 0.746 / 0.677; 27B as live judge ~20 s per answer (rejected on latency); 27B re-scorer v2 0.827 / 0.742; final rounded mean: exact 0.565 / 0.513, MAE 0.49 / 0.58 (8B: 0.77 / 0.79).
- A hand-tuned dims->score mapping and single-line JSON output were tried and dropped (no gain).
- Tests: 1,331 passed on backend_opt.

### Run 2 (optimised code) - all 77 candidates, 0 failures after one fix
- One new bug found and fixed: the evidence extractor (27B) returned an item with a null `strength`; the insert failed and took the whole post-session report down (AT-062, 3 attempts). Malformed items are now dropped (improved mode) and AT-062 completed.
- Grader replay, 1,215 answers (run 1 -> run 2): Spearman 0.624 -> 0.731; exact 0.354 -> 0.523; within-1 0.834 -> 0.943; MAE 0.87 -> 0.54; good-vs-weak 0.741 -> 0.807; mean 2.84 -> 3.24 (expected 3.38); candidate Spearman 0.647 -> 0.782, MAE 0.56 -> 0.27.
- Held-out fold 4 (215 answers): Spearman 0.670 -> 0.746, MAE 0.80 -> 0.60, within-1 0.842 -> 0.944.
- Strong answers (expected 4-5) scored 1-2: 114/561 -> 27/561. Weak answers (expected 1-2) scored 4-5: 6/272 in both.
- Live interviews (final per-question score): Spearman 0.604 -> 0.691, MAE 0.69 -> 0.63, within-1 0.906 -> 0.934; candidates Spearman 0.717 -> 0.759, within 1 point 97.4% -> 100%.
- Flow and latency at the same load (3 interviews on one 8B): Alan turns per interview 29.5 -> 22.6; server time per turn p50 6.4 -> 5.35 s, p90 11.0 -> 7.7 s.
- Verdict accuracy at the 3.5 bar 77.9% -> 75.3%; live scores run ~0.2 high (best answer per question counts), 3.6 would give 82.6% (69 candidates; recommended, not changed).
- backend_opt promoted into backend (baseline kept in backups/backend-run1-baseline); 1,331 tests pass.

### Round 6b: per-question scoring, pass bar, and two more gaps
- **Per-question score anchored** (`question_bank.question_score`): the answer to the bank question sets the score (the first answer, or the same question asked again); a follow-up probe can lift it by at most 1 and never lowers it. Was: best answer in the stage. Each answer's live, background and final score is now stored in the report (`questionBank.questions[].answers`), so verdicts can be recomputed without model calls (`evaluation/dataset/rescore_offline.py`).
- Run 2 re-scored offline with the anchored rule: per-question Spearman 0.691 -> 0.712, candidate Spearman 0.822 -> 0.844; false fails at 3.5: 1 -> 0. The ~0.27 upward bias did not come from follow-ups.
- **Its real source, measured** (`context_probe.py`, 100 live judge requests replayed): the same answer scores +0.71 higher when the judge sees the earlier turns (44 of 100 changed). Removing them makes scores 0.4 low and candidate ranking worse (0.844 -> 0.783), so the history stays; the level is handled by the bar. Watch for order/halo effects with real candidates.
- **Bar decision:** 3.5 and 3.6 tie (79.7%) under the anchored rule, so the bar stays 3.5, plus a **borderline band**: a pass below 3.8 stays PASS but routes to a recruiter (`BANK_REVIEW_BAND = 0.3`). On run 2: 28 auto-passes (22 labelled pass), 20 borderline to a recruiter (12 labelled pass), 21 fails (0 labelled pass) - no good candidate failed, 6 auto-pass errors left (labelled 3.07-3.47).
- **M5 tool rubric skipped on question-bank interviews** (`_bank_m5_stub`, `ALAN_BANK_SKIP_M5`): it graded application proficiency / workflow, which a bank interview does not test, put misleading tool ratings in the report and cost ~30 s of the 27B per interview. The report now carries a card per question and flags answers scored 1-2.
- Checked and left: repeatable decoding is already on in improved mode; trimming the judge's JSON (~0.3 s) would change a shared, validated prompt; the follow-up prompt-cache miss (~0.4 s on ~7 follow-ups) and speculative decoding (no matching draft model) are not worth it now.
- Live check on the final code (AT-067 4.05 PASS -> next stage; AT-066 2.9 FAIL; AT-022 3.53 borderline PASS -> recruiter, labelled 2.93). 1,332 tests pass.

### Round 6c: gaps from the run-2 logs and transcripts, checked live
- Follow-ups on question-bank (case) questions asked about "your past work" (~70 in run 2): the follow-up instruction told the writer to ask about past work. Bank stages now get a case-specific instruction, and `conversation_guard.stay_on_case` rewrites any leftover ("How did you … in a real project?" -> "How would you …?") or drops an "example of a time you…" probe so the interview moves on.
- Technical deep-dive opener: "you're Staff Software Engineer at Fictional Current Employer" -> "you're a Staff Software Engineer" (`tech/profile._spoken_role`: article, sentence-case titles, acronyms, no dangling "at", placeholder employers such as "Confidential" not read out).
- Candidate's "what does the team do?" was answered by reading the JD header and headings aloud; it now reads two sentences of prose from the matching section (`_jd_prose_for`).
- The "M5 decision differs" warning is no longer logged for bank interviews (47 in run 2).
- Live re-run on the final code, one interview at a time (AT-067, AT-074 technical, AT-022, AT-013, AT-062): all completed, no warnings or errors, every verdict matches the label, 0 past-work probes on bank questions, reports ready 38-50 s after the interview. 1,335 tests pass.

### Round 6d: weak-candidate overscoring fixed; remaining items
- **Cause, measured on run 2's stored scores:** weak and middling candidates were scored +0.4 above the labels (strong: +0.1).
  - The live 8B judge was +0.44 on them (it sees the conversation; see Round 6b), while the context-free 27B was unbiased (0.00).
  - Rounding the two-judge mean half up added the rest. Answers labelled 3 ended at 3.74, above both judges' average.
- **Fix (`answer_rescorer.combine`):** final answer score = 0.4 x live + 0.6 x 27B, not rounded. The weight was chosen on folds 1-3 (`combine_search.py`).
  - Candidate mean error: 0.30 -> 0.19 (all), 0.31 -> 0.26 (fold 4). Spearman 0.855 -> 0.875.
  - Weak-candidate bias: +0.40 -> +0.09.
- **Strong candidates now read ~0.2 low,** so the pass bar is recalibrated to 3.3, with the 0.3 recruiter band. On run 2: 19 automatic passes (15 labelled pass), 25 borderline to a recruiter (18), 25 fails (1). Before: 28 (22) / 20 (12) / 21 (0).
- **Live check (5 interviews), weak candidates before -> after (label):** AT-022 3.40 -> 3.12 (2.93); AT-013 3.40 -> 2.85 (2.87); AT-062 3.33 -> 3.11 (2.80); AT-066 2.90 -> 2.64 (2.70). Average bias +0.43 -> +0.11. AT-067 4.10 -> 3.78 (4.15), still an automatic pass.
- **Duplicate answers (offline_plan 1.5), done:**
  - Both answer routes take `answersTurnId`. Advances for a session run one at a time.
  - An answer to a question that was already answered returns the open question instead of advancing. The continuation path is untouched.
  - The frontend sends the id (Room.tsx); dist rebuilt.
  - Live check (`idempotency_check.py`): a resend and a simultaneous double send each advanced once; 2 answers stored, not 4.
- **Flaky `test_policy_versioning` fixed:** the policy list had no tie-breaker for rows created in the same instant (`created_at DESC, version DESC`).
- Wrote `evaluation/README.md`; removed the obsolete `start_run2.sh`. 1,335 tests pass.

### Round 6e: open issues from the issue table
- **#21 latency, done: speculative decoding without a draft model** (llama.cpp b11699 `--spec-type`, measured on stored calls first: `spec_bench.py`).
  - 8B judge: `ngram-mod`, 87 -> 200 tok/s; judgement fields unchanged on 38/40.
  - 27B: the GGUF's embedded MTP head (`draft-mtp`), 32 -> 68 tok/s; output unchanged on 24/25. `ngram-simple` gave nothing; n-gram did nothing for the 27B's short outputs.
  - Set in `data/model-benchmark-2026-11-30/gateway.toml` (backup `gateway.toml.bak-before-spec`). `start_gateway.py` now prefers the configured model entries.
  - Live, one interview at a time: server time per turn p50 2.4 -> 1.49 s (p95 3.5 -> 2.5 s); judge 2.41 -> 1.37 s; 27B re-score 1.86 -> 1.02 s per answer; simulated interview 108-123 s -> 69-70 s.
- **#20 technical track, done:**
  - A `tech_discussion` section can carry `questions` (resolver). Each is asked as written, as its own inline discussion section with one neutral "how would you check it?" probe (tech/plan.py).
  - Each answer is scored by the 27B re-scorer into `report.questionBank`, the same 1-5 scale as the domain track (tech/scoring.py). The hire level still comes from the technical rubric.
  - Importer: technical candidates get their workbook questions between the deep dive and coding.
  - Live: AT-074 bank 2.35 (label 2.70; rubric alone 1.88), AT-070 2.65 (2.80); per-question MAE 0.45 / 0.65.
- **#1 default interview, done as an opt-in:** `question_bank: "auto"` (+ `question_bank_count`).
  - The 27B writes practical case questions from the job description (`AUTO_BANK_SYSTEM`; checks drop trivia, two-ask and over-long questions), run through the same bank flow.
  - One bank per job: the payload has no candidate data and is cached by plan_cache, with a per-key lock so concurrent sessions wait.
  - Live: 10 job-specific questions in ~17 s (HR and DS checked by hand); the second session for the job read it from cache.
- **#22 plans at assignment, done for question banks:** saving a challenge with `question_bank: "auto"` writes its bank in the background (`api/local._warm_auto_question_bank`). Fixed banks need no LLM plan at all. Résumé-based plans still generate at session start (plan cache covers re-entry).
- **#2 halo, monitored:** `questionBank.liveLean` = mean (live - 27B) per interview (run 2: median +0.43, top tenth above +0.8). Above +0.8 the report flags it for the reviewer.
- **#5/#6 4-vs-5, tried and not adopted:** an "implication" part in the 27B re-scorer lifted 4s and 5s on folds 1-3 (MAE 0.53 -> 0.46) but not on held-out fold 4 (0.59 -> 0.60, Spearman 0.742 -> 0.718); reverted. Fine-tuning needs a training stack (no torch/peft in this environment); data is ready in `evaluation/finetune/`.
- Harness: run_live allows 150 turns before coding (bank questions come first). 1,338 tests pass.

### Round 7 (1 Dec 2026): code review fixes (all 21 items)
- Security:
  - `/api/local` candidate, assignment, jobs and audio-timing routes now check admin or "own record"; candidates see only their assigned challenges, without the interview configuration.
  - With auth on, Alan refuses to start with the default or a short JWT_SECRET; media and audio links have their own signing key (`ALAN_MEDIA_SECRET`, else derived).
  - Audio capped at 16M base64 chars; a 25 MB global request limit (413 before reading); the network probe answers 413 instead of reading and 500.
  - TTS and local audio URLs are signed (no login token in URLs; the frontend skips the token on signed URLs; the unused token helper is removed).
  - Metrics need an admin token or `ALAN_METRICS_TOKEN` when auth is on. The `local` code runner is refused outside macOS unless `ALAN_TECH_ALLOW_UNJAILED`.
- Data:
  - LLM call log: one writer thread with a bounded queue, the request as actually sent, and prompt/response bodies cleared after `ALAN_LLM_LOG_RETENTION_DAYS` (default 30; metadata kept).
- Reliability:
  - Job recovery, workers and the abandon sweeper start only once this process serves its port (a second process on a taken port no longer claims jobs; checked live).
  - A janitor re-queues orphaned jobs every 2 minutes and runs the daily log purge.
  - Cross-process lease locks (`alan.locks`, table `alan_locks`) for answer submits and job question banks.
- Both fidelity modes now get the crash and security fixes: evidence item drop, plan-insert race, duplicate answers, probe 413, signed audio links.
- Code:
  - `_advance` 1,378 -> 1,136 lines (`_handle_meta_request`, `_compose_spoken_question` moved out unchanged, names checked with the AST).
  - The 34 `datetime.utcnow()` calls -> `timeutil.utc_now()`; test warnings went from 583 to 12.
  - Logging on the silent handlers that hid real failures; the domain retry uses `m1_domain`; the plan cache is capped (`ALAN_PLAN_CACHE_MAX_ENTRIES`); `/jobs` adds `maxAttempts`; and `.env.example` documents all new settings, including the PostgreSQL/MySQL note (dialect-aware code; driver not installed).
- Not done: Pillow (13 skipped tests) needs a package install; the ~220 parity tests need the original TypeScript repository.
- Live: AT-067 PASS 3.82 in 69 s (plan 1.35 s), AT-074 technical 2.35, AT-013 auto-bank completed, idempotency PASS; no errors in Alan's logs. 1,345 tests pass.
- Pillow 13.0.0 installed in `.venv-win` (the `face` extra's image library): the 13 face-check tests now run and pass. 1,358 passed, 379 skipped (the rest need the original TypeScript repository).

## Round 8: end-of-speech detection and instant acknowledgement

- End of turn (`frontend/src/lib/endOfTurn.ts`, used by `answerCapture.ts`): with a browser transcript the last words decide the wait. A finished sentence waits 0.9 s (was 1.5 s). An answer that trails off on "and", "um", "the" and similar waits 2.2 s. With no transcript (server Whisper), the original 1.7 s stays: a 1.2 s wait cut 221 of 412 thinking pauses in the benchmark, against 41 at 1.7 s.
- Instant acknowledgement: after a clearly finished answer a neutral "Mm-hm."/"Okay." plays at 150 ms. The submit carries `clientAcknowledged`, and Alan drops its own spoken acknowledgement (mark `ackDroppedClientAcknowledged`). It never plays after a trailing answer, a timeout, a continuation, or on the technical track.
- Settings: `ALAN_ADAPTIVE_ENDPOINTING`, `ALAN_END_COMPLETE_MS`, `ALAN_END_TRAILING_MS`, `ALAN_END_MIC_ONLY_MS`, `ALAN_INSTANT_ACK` (all on by default, improved mode only).
- Benchmark `evaluation/latency/endpointing_bench.mjs`: 1,215 simulated answers through the real rule, with server times from the 24 live turns. Corrected after review: a recognizer result counts as voice, so with a transcript the wait runs from the final result (about 0.4 s after speech). Browser transcript: wait 1,900 -> 1,300 ms, first sound 3,441 -> 1,600 ms, question 3,441 -> 2,841 ms, thinking pauses cut 0 -> 57 of 412 (all of them shorter than 1.8 s, so the candidate resumes before the reply and answer continuation merges it). Server transcription: wait 1,700 ms unchanged, first sound 3,241 -> 2,000 ms, question unchanged. `sweep_complete.mjs`: finished-sentence wait 900/1,100/1,300 ms cuts 14%/8%/3% of thinking pauses.
- Review fixes: the continuation listener reuses the answer's measured noise level instead of calibrating after the filler, when the candidate may already be talking; `clientAcknowledged` is sent only when the browser can speak. A noise floor that followed the room during the answer was added and then removed (no measured gain; it was the only capture difference between the two rules).
- Live room test `evaluation/latency/live_endpointing.py`: Chromium plays the real interview room against two Alan servers on the dual-GPU gateway (before = both switches off), with Windows speech over a faint hiss as the microphone and a timed stand-in for the browser voice. Server transcription (this machine).
  - Acknowledgement after a finished answer: ~3.6 s -> ~1.9 s after the candidate stops. Wait after a finished answer ~1.8 s in both. Alan's question: unchanged apart from server time. Server dropped its own acknowledgement on flagged turns (`ackDroppedClientAcknowledged`).
  - A 2.2 s pause followed by more speech: the turn ends and the rest is merged, both rules, every run.
  - Found live (both rules, existing behaviour): a 1.3 s mid-sentence pause was cut about half the time once 1.5 s of voice had been heard, because a soft restart ("then compare…") takes 400 ms or more to pass the 150 ms onset. Fix: a sound above the voice threshold in the last 300 ms, after the last confirmed voice, holds the end. 12 of 41 tries cut before the fix (3 of 16 with the old rule, 9 of 25 with the new; the same 2 of 4 each once logged side by side), 0 of 10 after; the 2.2 s pause still ends the turn.
  - Also found live (both rules): `/alan_interview/{id}/test_status` failed validation for a challenge without a description (the candidate saw "Could not load interview details"): description is now optional. A turn-timing insert lost a race with the browser's timing for the same question (unique key): `_upsert` retries once and updates. Tests in `backend/tests/test_live_room_fixes.py`.
  - Test hook: `window.__alanCaptureDebug`, when a test page defines it, gets the end-of-turn decision at each silence over 1 s.
- tsc and the frontend build pass; 1,360 backend tests pass, 379 skipped.

## Round 9: per-candidate difficulty in three layers, role-aware coding round

- Difficulty layers (`services/alan/difficulty_layers.py`, table `alan_assignment_difficulty`): overall, interview and coding can be set per assignment (Assignments page: three dropdowns when assigning, and an edit button per row), and overall per challenge (`alan_configuration.difficulty.overall`). Most specific wins: candidate interview/coding → candidate overall → challenge setting → challenge overall. `auto` reads the job description. Applied inside `PromptStore.get_challenge_alan_configuration`, so the interview planner, the question-bank cache and Alan Tech all read the effective values. The interview layer drives `interview_tuning` (depth follows the difficulty unless the challenge set one) and, on coding interviews, the spoken parts (`interviewLevel`); the coding layer drives `target_level`. The hire bar stays at the coding level. API: `POST /api/local/assignments` takes `difficulty`, `PUT /api/local/assignments/{id}/difficulty`, and the list shows the effective values and where they came from.
- Coding round by role: before, all 8 coding roles pinned the same entry-level problem (`valid_brackets`, difficulty 1, even for Staff and Senior Quant), and the bank was 11 general algorithm problems ranked by difficulty first, so roles at one level got the same problem.
  - 20 role-specific problems (`tech/bank/role_coding.py`): quant (vwap, max_drawdown, match_orders), frontend (debounce_times, parse_query, edit_text_history, visible_range), backend (worst_endpoint, sliding_rate_limit, idempotent_payments), platform (token_bucket, ring_owners, critical_path), data (daily_totals, count_sessions, validate_rows, funnel_counts), ML (mean_recall_at_k, best_f1_threshold, dynamic_batches). Each has hints, clarifications, follow-ups, tests and a Python and JavaScript reference; both references pass every test in the Docker sandbox.
  - Problems carry `roles`; 7 general problems are tagged too ("general" first). Role family comes from the challenge's `role_family` or is inferred from the job title and description (`profile.infer_role_families`, title weighted 3×). Selection ranks a problem written for the role, within one step of the target difficulty, first; the adaptive main problem stays in the role. Pinned problems still win.
  - The hands-on database's 8 coding challenges were unpinned (`data/my-interview/add_roles.py` does this); the evaluation dataset keeps its pin so earlier runs stay comparable.
- Live (hands-on Alan, real sessions): Senior Quant default → L5 match_orders; overall easy → L3 vwap; Frontend coding L6 → visible_range; Platform overall hard + interview easy → coding L5 critical_path, spoken L3; Application Developer → inferred data → validate_rows; Experimentation Data Scientist interview hard → plan tuning hard.
- Tests: `backend/tests/test_role_coding_bank.py` (131: bank validity, both references in the sandbox, a problem per family at every level, selection, inference, layer resolution). 1,491 passed, 379 skipped; frontend build clean.

## Round 10: Alan speaks in a recorded (cloned) voice

- Voice page (admin menu "Voice clone", `/admin/voice`): record yourself reading a ~30 s guide (it ends with a spoken consent sentence) or upload a recording, tick the consent box, save. Checks: length 10-120 s, loudness, clipping, and Whisper must hear at least 60% of the guide. Then preview any text, "Use for Alan", stop using, or delete.
- Engine: Chatterbox (Resemble AI, MIT; inaudible Perth watermark on every clip) in a separate voice server (`voice/server.py`, 127.0.0.1:18095) so Alan's packages are untouched. `voice/.venv-rocm` uses AMD's ROCm PyTorch (copied from the AI Bundle's ComfyUI install) on the R9700; `voice/.venv` is a CPU fallback. Start with `voice\start_voice.ps1`.
- Speed (R9700): Chatterbox's final audio stage runs 6 refinement steps instead of 10 (same speaker similarity 0.94 and Whisper word accuracy at 3-10 steps) and MIOpen FAST find mode (otherwise every new sentence length re-tunes kernels: 7.4 s of speech took 10.8 s, 3.7 s with FAST). Result: speech made in 0.53-0.64 of its spoken length (16-word question 2.9 s, 17 s greeting 13 s, fillers ~1 s). CPU only: 2.3-3.6× slower than real time.
- Alan side (`services/alan/voice_clone.py`, table `alan_voice_profiles`): an active voice replaces the default browser voice (`CloneTextToSpeechService`); the question audio is made when the room asks for it; any failure → 204 → the room speaks with the browser voice. "Okay." / "Mm-hm." / "Right." are pre-made in the same voice and sent with the room token.
- Live end to end: consent enforced (422 without it); a Windows voice reading the guide saved with 100% guide match; preview; activation; a real interview's first question returned as cloned audio; test voice removed. 12 tests (`test_voice_clone.py`).
- Not done: sentence-by-sentence streaming (the long opening greeting still takes ~13 s before Alan speaks).

## Round 11: coding topics, more problems, and a short coding round for spoken-only roles

- Coding topics (`tech.constants.CODING_TOPICS`, 19 topics: arrays, strings, hashing, two pointers, sliding window, stack & queue, linked lists, trees, graphs, heaps, sorting, binary search, dynamic programming, backtracking, greedy, intervals, design, simulation, maths). Choose them per challenge (`technical_interview.coding_topics`, Challenges page) or per candidate (Assignments page, stored with the difficulty layers; the candidate's replace the challenge's). With topics, a problem on a chosen topic comes first (the first listed first; a warm-up and the main problem rotate through them), then difficulty, then role. None chosen = the standard choice. `GET /api/local/coding-topics` lists them with problem counts.
- 18 new general problems (`tech/bank/topic_coding.py`): DP (min_cost_stairs, fewest_coins, longest_increasing_subsequence, edit_distance, max_profit_k_trades), backtracking (all_subsets, combination_sum, word_search, n_queens_count), trees (tree_max_depth, tree_level_order, lowest_common_ancestor), greedy (can_reach_end, min_interval_removals), two pointers (three_sum_zero, trapped_rain_water), binary search (first_position, min_ship_capacity). Python and JavaScript references pass every test in the Docker sandbox. Every topic now has a problem within one step of every level.
- Short coding round (`services/alan/coding_round.py`): `alan_configuration.coding_round = {"enabled": true, "minutes": 15, "topics": [...]}` on a spoken-only role (Challenges page switch, off by default) runs the interview on the Alan Tech engine: the role's own question bank as a spoken technical screen (as many as fit the duration, spread across the bank), then one coding problem for the role and level; it adds the minutes. Per-candidate difficulty and topics apply on top.
- Live (hands-on Alan, test copies): Data Scientist + coding round + DP → L5, 12 spoken questions, critical_path; with a candidate's strings topic and coding L3 → validate_rows; Backend Developer with backtracking → combination_sum; no topic → idempotent_payments.
- Tests: 1,597 passed, 379 skipped (`test_topic_coding_bank.py` added); frontend build clean.

## Round 12: the cloned voice is streamed sentence by sentence

- Voice server `POST /synthesize_stream`: raw PCM sent piece by piece; the first sentence goes alone (cut at a comma when long) so it is ready first. Generation runs in its own thread (PyTorch inference mode and the model lock stay on one thread).
- Alan `/tts` route: for the cloned voice, a WAV stream (header with unknown length, then PCM as it arrives) goes straight to the browser; the complete file (correct header) is stored and the turn row patched only when the stream finishes, so reviewers can replay it and an interrupted stream is made again next time. Failure before any audio → 204 → browser voice.
- Room (`lib/tts.ts` `playPcmStream`): an <audio> element waited ~6.6 s more for an open-ended stream (first bytes reached the client at 2.3 s, sound at 8.9 s), so streamed turns (`ttsAudioStream`) are played with Web Audio as the bytes arrive.
- Measured (58-word opening greeting, Windows test voice, R9700): not streamed — first sound 11.1 s; streamed, voice server called directly — first audio 2.2-2.9 s (4 runs); streamed, real interview room in Chromium on the same PC — 2.1-2.2 s in 2 runs, 6.5-7.3 s in 3 runs. The slow runs are inside generation with no other GPU work from Alan; most likely CPU load from the test browser recording camera and screen on the same machine. The stored copy replays at once (17.8 s).
- Also: the voice server logs per-piece timings and runs above normal priority on Windows (no measured change). 4 more tests; 1,601 passed, 379 skipped.

## Round 13: fixes from the external audit, and Resume Scorer accuracy

- Backups (`scripts/backup.py`): the media archive also holds `resume-originals/`; a restored original matches the upload's hash.
- Voice streaming: a generation failure mid-stream now aborts the response (verified with a real server: the client sees an error), so Alan never stores a cut-off clip.
- Coding track prompt scope (`tech/llm.py`): six model calls passed no challenge, so challenge-specific prompts were ignored; `call_json`/`warm_up` now use the session's challenge when none is given.
- Startup without the GPU gateway (`amd_runtime.check_amd_at_startup`): Alan starts, logs the problem, Health shows the models as unavailable; `ALAN_REQUIRE_LLM_AT_STARTUP=true` restores the strict refusal.
- Resume Scorer partial reports: a report whose model checks failed is marked `partial` (with the missing checks) and redone on the next request instead of being reused; finished checks come from the cache. The page shows a warning.
- Resume section headings (`assessment.heading_section`): short lines in capitals, ending with ":", or Title Case phrases starting/ending with a section word are headings; job titles ("PROJECT MANAGER") are not. Evaluation set: résumés with no scorable lines 60 → 0 of 77.
- Job matching: denied skills ("Never used Kubernetes") are not evidence; "Docker or Kubernetes" / "Python, Java or Go" / "AWS/GCP" need one alternative; competency requirements match on word stems (partial at ≥3 shared stems and a third of the requirement's, the best of the settings swept); the model reviews up to 24 unclear requirements in batches of 12 (was 14). Rules only on 77 résumés: own vs unrelated job 3 vs 0 → 12 vs 3, own higher in 15 → 57 of 77. With the 27B (8 résumés): own 39 → 45, unrelated 14 → 19, gap 25 → 26 — the model is generous with related-but-not-equivalent lines; a stricter review prompt is the next lever. Repeat scoring stays identical; a résumé takes ~35-40 s plus 8-18 s per job match.
- Coding problems pinned per interview: a plan stores a snapshot of each problem and its tests version; tests are versioned (an edit adds a version, older ones stay), and runs, hidden tests, the observer and polishing use the pinned version.
- Not changed (by decision): a missing technical prompt still falls back to the general track (a warning is the planned follow-up); candidate upload and Resume Scorer still use different readers; resume jobs can still hold the background model while an interview plan waits; the resume detail page's 13 queries were left as is.
- Tests: 1,633 passed, 379 skipped (new tests for each fix). Alan and the voice server restarted; the Resume Scorer is now live on the hands-on Alan.

## Round 14: a more natural cloned voice, and tone sliders

- Runaway length: Chatterbox let every sentence run to 1,000 speech tokens and sometimes kept going ("Today is Monday." came back as 13 s). Each piece is now capped at about twice its expected length (3.5 tokens per character + 25, at least 40); the same text is now 1.5-1.7 s.
- Robotic sound, causes found: the final audio stage ran 6 refinement steps (default 10) and the recording has almost no energy above 8 kHz (phone-quality microphone). Steps are back to 10 (with MIOpen FAST mode it costs ~0.3 s per sentence: 5 s of audio in 3.5 s vs 3.2 s). The model learns the voice from only the first 10 s, so the reference is now cleaned first (`clean_reference`: pauses over 0.25 s cut to 0.2 s, DC removed, about -20 dBFS); speech in that window 68% → 76%. Re-recording on a wired or built-in microphone is still the biggest remaining gain.
- The voice server warms up at start (prepares every voice, one short generation): the first sentence after a restart starts in 1.9 s instead of 10 s.
- Tone per voice: `alan_voice_profiles.tone` = {exaggeration, cfgWeight}; Voice page "Try your voice" has Expressiveness (0.25-1.0) and Pace (0.2-0.8) sliders, tries a tone without saving, and "Save tone" makes interviews, live streaming and the filler clips use it (fillers are remade when the tone changes). `PUT /api/local/voice/profiles/{id}/tone`; preview takes an optional `tone`.
- `evaluation/voice/ab_voice.py` renders the same sentences under several settings into `listen.html` for comparison by ear.

## Round 15: Assessment V2-lite (from the V2 PRD review)

- Finding first: the coding round already routed incomplete grading to review before its floor check ran, so the `get(d, 5)` default was latent, not live. Hardened anyway: an unscored core dimension now fires `core_dimension_not_assessed`.
- `alan/assessment/outcome.py`: after every track's own scoring, an `assessment` block in the final report — status complete / incomplete / review; required parts (tech: problem sections; general and domain: substantive plan stages, answered = a candidate answer while that stage was current, from the turn state snapshots) with what was not assessed and why; reliability notes (runner down, missing ratings, model errors, unstable network, typed answers); one ordered, versioned policy (`v2-lite-1`: required_evidence_missing → grading_incomplete → track_decision). Missing evidence moves the recommendation to recruiter review and is never a low score; review and fraud actions are never weakened; the track's own action and rule are kept beside it.
- `alan/assessment/manifest.py`: `alan_interview_sessions.assessment_manifest` — at start (written once): challenge config digest, plan prompt version and digest, stages / sections with pinned test versions, runtime (LLM runtime, Whisper model and device, TTS, strict offline), cloned voice and tone, scoring-policy digest, version columns; at scoring: models and prompt ids per call type with error counts, spoken vs typed answers.
- SQL workspace: a `sql` language that runs one query on a fresh in-memory SQLite database per test case in the Python runner (no new image; read-only via `query_only`); expected results come from the reference query through the same code. 5 problems (`tech/bank/sql_coding.py`: top customers, monthly active users, conversion by channel, second salary per department, 7-day retention), role families `analyst` (new) and `data`, coding topic "SQL". The editor offers only SQL for a SQL problem and refuses other languages; no time/space complexity question or rating for SQL. Minimal SQL highlighting without a new package.
- Typed answers: "Type instead" in the interview room (both layouts) sends the answer through the transcript route with `inputMode: "typed"`; the turn records `input_mode`, the report notes typed answers, scoring is unchanged.
- Readiness: a first start is refused (clear 503) when the local model gateway is not ready or `ALAN_MAX_CONCURRENT_INTERVIEWS` interviews are active (default 2 on the dual-GPU runtime, unlimited elsewhere); a returning candidate is never refused. `ALAN_OFFLINE_STRICT=true` makes the Alan process refuse every non-local connection and name lookup (on in the hands-on start script). Health shows both.
- Reviewer page: an Assessment card above the tabs (status, assessed x of y, deciding rule, not-assessed list, reliability notes, manifest).
- Verified live (hands-on Alan, both GPUs, strict offline on): a Data Analyst interview got a SQL problem, SQL-only editor, reference query 2/2 in the Docker runner, Python refused (400), an SQL follow-up instead of a complexity question, 5 typed answers recorded, status complete; the same interview cut short before the problem → incomplete, `required_evidence_missing`, the problem listed as not assessed. Tests: 1,666 passed, 379 skipped (21 new).

## Round 16: per-candidate coding round on/off and interview length

- Assignments page: two new per-candidate settings next to the difficulty layers — Coding round (Challenge default / On / Off) and Length (Challenge default / 15, 20, 30, 45, 60, 75, 90, 120 min); in the assign form and the edit dialog; the row shows the length and a candidate-set coding round. Stored on `alan_assignment_difficulty` (`coding_round`, `duration_minutes`); unset = exactly the old behaviour. Also: the challenge picker is grouped by role (`frontend/src/lib/roleGroups.ts`), and the "set for this candidate" tag no longer shows on every row.
- `services/alan/assignment_options.py`, applied in `PromptStore.get_challenge_alan_configuration` before the coding round and the difficulty layers: Off drops a spoken role's coding round, or turns an Alan Tech interview into a spoken screen (coding sections removed, a résumé deep dive when nothing spoken is left); On adds the short coding round to a spoken-only role. Length rescales an Alan Tech interview's sections to the exact total (frame sections written out at 2/2/1 min when ≤ 20 min, coding never under 10 min, spoken sections dropped first when it is very short, question banks thinned to fit); the room timer (the assignment's submit row) follows it.
- Spoken interviews (`brain/interview_time.py`): the length becomes a turn budget (about 1.4 min per question and answer) stamped on the plan (`maxTotalTurns`, `globalFollowupCap`, `minutes`); when more required stages exist than fit, the lowest-weight ones (later first) become optional — never the opening question or the candidate's questions — and the planner is told the length. While running, once the length is used up (less a minute) no new question stage is started and the follow-up valve moves to the close. Optional and candidate-question stages are not counted as required by the assessment.
- Plan cache: timed plans carry `TIME_BUDGET_VERSION` in their key, so changing the sizing rules rebuilds them (a stale cached plan was found in the live check).
- Found by the end-to-end test: SQL problems could be picked for any coding interview. They now go only to analyst / data roles or when SQL is a chosen topic.
- Verified live (test candidate): coding interview + Off + 15 min → intro 2 · deep dive 10 · questions 2 · close 1 = 15, room timer 15; spoken analyst + On + 30 min → spoken questions + 14-min coding = 30; spoken data scientist + 15 min → 10-turn budget, bank questions 7–14 optional, intro and candidate questions kept. 12 new tests.

## Round 17: the PRD's P0 gaps

- PRD written as a shared doc ("Alan — Product Requirements Document"): 16 sections, requirement tables marked Built / Partial / Missing, architecture diagram, 17 gaps ranked P0–P2.
- Report history (gap 2): `alan_report_versions`; both rescore paths (`PostSessionPipelineService.reset_derived_artifacts`, Alan Tech `_reset`) archive the report and the recommendation it carried before deleting; the assessment block carries `reportVersion` / `earlierVersions`; `GET /api/local/sessions/{id}/report_versions`; the Assessment card lists earlier reports.
- Retention and deletion (gap 3, `alan/privacy.py`): `POST /api/local/candidates/{id}/delete` (type the name to confirm) removes the profile, résumé file, avatar, assignments and their settings, invite links, every interview (all `session_id` tables found from the schema, media folders) and cached plans that name them; `alan_deletion_log` records kind, ids and counts — no names. Daily `purge_expired` in the queue janitor: `ALAN_RETENTION_MEDIA_DAYS` (recordings, audio, snapshots) and `ALAN_RETENTION_INTERVIEW_DAYS` (whole interviews); off until set; running interviews never touched. Candidates page: delete button and a retention notice; `GET /api/local/privacy`.
- Invite links (gap 4, `alan/invites.py`): `POST/DELETE /api/local/assignments/{id}/invite`, public `POST /api/local/invite/redeem`; 32-byte secret, SHA-256 stored, candidate-only JWT, 7-day expiry (`ALAN_INVITE_DAYS`), a new link revokes the old, reopen to resume, open count; route `/interview/invite/:token`; Assignments page shows state, Revoke, and the link once. Not done: Alan still listens on this PC only, and admin login stays off on the hands-on install.
- Expert agreement and fairness (gaps 1 and 5, `alan/assessment/calibration.py`, page "Expert ratings"): blind rating (transcript and final code, no Alan result) with recommendation, overall 1–5, transcript quality and notes; report: agreement with the raters' majority, confusion matrix, false do-not-advance rate, score difference, rater-to-rater agreement and Cohen's kappa, and the same by spoken/typed, transcript quality and track; targets 85% / 5% on ≥ 20 interviews.
- Speech check (`evaluation/speech/speech_check.py`, offline, Alan's own decoder): on the 5 stored answers base.en differs from large-v3-turbo on 54% of words and garbles technical terms; small.en 5% at 0.05 s per audio second on the CPU; distil-small.en 44%. Recommendation: switch to small.en (not switched yet).
- Verified live: invite link → candidate-only login → the interview's welcome page (test candidate; link revoked after); delete refused on a wrong name (400), a throwaway candidate deleted and logged; rating queue and report served. 7 new tests.

## Round 18: which Whisper model? (study, no change made)

- `evaluation/speech/whisper_study.py`: 7 cached models run exactly as live Alan runs them (CPU, int8, greedy, VAD, no conditioning), with and without the vocabulary hint, on 38 clips / 9 min: 2 real guide recordings (known text; the reading was not word-perfect, so every model scores 14–21% there), 14 technical answers in the cloned voice (known text), the same 14 with noise at 10 dB SNR, 5 real interview answers (reference = large-v3 with hint), room noise.
- Word error, technical answers (no hint → with hint): tiny.en 17.6 → 9.4%, base.en 13.3 → 8.6%, small.en 9.8 → 5.9%, distil-small.en 14.9 → 14.9%, medium 7.1 → 5.1%, large-v3-turbo 9.0 → 5.1%, large-v3 7.8 → 5.1%. Technical-term recall with hint: base.en 87%, small.en 93%, medium 93%, large-v3 90%. Noisy, with hint: base.en 8.6%, small.en 8.6%, medium 5.9%.
- Real answers vs large-v3 (with hint): base.en 50%, small.en 25%, medium 19%, turbo 21%. base.en garbled "LLMs / ML / NLP" and invented a sentence on an unclear 3 s clip; no model invented words on pure room noise (VAD).
- Speed on this CPU while Alan and the voice server run (seconds per second of audio): tiny.en 0.014, base.en 0.030, small.en 0.079, distil 0.064, medium 0.205, turbo 0.242, large-v3 0.385 — a 20 s answer adds 0.6 s (base), 1.6 s (small), 4.1 s (medium), 7.7 s (large-v3) before Alan can reply. Two answers at once share the CPU: each takes about twice as long. Disk: 141 MB base.en, 464 MB small.en, 1.5 GB medium, 2.9 GB large-v3.
- Found: the live vocabulary hint comes from the interview plan only; in a coding interview it held coding words (Python, BFS, p99) and none of the candidate's own tools, so "LLMs" and "NLP" had no help. Hints are the cheapest gain measured (base.en term recall 70 → 87%).

## Round 19: one command to run everything (`main.py`)

- `python main.py` at the project root starts the whole stack in order and checks each part is ready before the next: Dual GPU gateway on 18090 (Qwen3-8B on the 9070 XT, Qwen3.8-27B on the R9700, loaded through `/api/deploy` as the old `start_gateway.py` did), voice server on 18095, Docker Desktop (started if needed, for coding rounds), Alan on 18120 (interface rebuilt when `frontend/src` is newer than `dist`; database seeded if missing), then opens the browser. Same settings as `data/my-interview/start_alan.sh`: own database in `data/my-interview`, strict offline, loopback, no login, gateway project name `alan-my-interview` (keeps the token-usage history).
- Stopping: Ctrl+C (or Ctrl+Break / closing the window) stops Alan, then the voice server, then the gateway (`/api/service/stop` unloads the llama.cpp servers first). On Windows each started part goes into a job object that closes with the launcher, so killing the launcher also stops everything. Parts that were already running are reused and never stopped. If a part dies, the launcher prints its log tail and stops the rest.
- `--check`, `--status`, `--stop`, `--no-gateway [--llm-url …]`, `--no-voice`, `--no-docker`, `--no-browser`, `--rebuild-ui`, `--allow-internet`, ports, model files, data folder and gateway paths as flags. Standard library only. Logs: `data/logs/{gateway,voice,alan}.log`.
- Verified live: cold start to "Alan is ready" in 30–80 s; Alan's health showed both lanes (8B live on ROCm1, 27B background on ROCm0), Docker runner, strict offline, the existing data (20 candidates, 86 challenges). Ctrl+Break → orderly stop in 7 s; launcher killed outright → all services stopped; `--stop` on a running stack → stopped; no port or llama-server left in every case.

## Round 18: VoiceStudio as a second voice engine

- VoiceStudio (github.com/debpalash/VoiceStudio, AGPL-3.0, release 0.5.8) runs in Docker beside Alan: `F:/Interview bots/new/alan/voicestudio-local/` holds the start script (`start_voicestudio.sh`), the API key (`api_key.txt`) and a Dockerfile that adds VoxCPM2 (`voxcpm==2.0.3`) to the official image. Container `voicestudio`, `127.0.0.1:3900` only, analytics off, restarts with Docker Desktop; data in the `voicestudio-data` volume.
- Model choice: VoiceStudio's default OmniVoice has non-commercial weights (CC-BY-NC), so it is not used. VoxCPM2 (OpenBMB) is Apache-2.0 for code and weights, "free for commercial use" per its model card, which also forbids impersonation and asks for AI audio to be labelled. VoiceStudio adds an AudioSeal watermark.
- AMD: VoiceStudio's Windows ROCm support covers only RX 6000 cards, so VoxCPM2 runs on the CPU: 5.3 s of speech in 17 s after warm-up; the first request downloads the weights (about 6 min). Fine for voiceovers and previews; too slow for live interviews (Chatterbox on the R9700: first sound about 2 s).
- Fixes on the way: Git Bash rewrote Docker's `/app/...` paths into `C:/Program Files/Git/app/...` (start script sets `MSYS_NO_PATHCONV=1`); the release build has no ElevenLabs-style routes, so Alan uses VoiceStudio's own `POST /profiles` (with the guide transcript) and `DELETE /profiles/{id}`.
- Alan: `services/alan/voicestudio.py` (health, clone, speak, stream 24 kHz PCM); each voice has an `engine` (`chatterbox` | `voicestudio`) and `engine_voice_id`; `PUT /api/local/voice/profiles/{id}/engine` clones the same recording in VoiceStudio and remakes the fillers; preview, live streaming and fillers follow the voice's engine; pace maps to VoiceStudio speed. Voice page: engine picker per voice, VoiceStudio status with a link. `main.py` passes `ALAN_VOICESTUDIO_*` to Alan.
- Verified live: your "Aman" voice switched to VoiceStudio through Alan, two previews made (1.0 s and 4.3 s of speech), switched back to the GPU engine. 2 new tests; 23 voice tests pass.
- Cloning method chosen when the voice is saved: "Record a new voice" has a method choice (Alan voice server · Chatterbox GPU, or VoiceStudio · VoxCPM2); `POST /api/local/voice/profiles` takes `engine`; the voice is always saved, and a VoiceStudio failure comes back as `engineError` instead of losing the recording. Verified live: saved with VoiceStudio (cloned in 11.6 s), previewed, deleted — the delete also removed it from VoiceStudio.

## Round 20: one voice store, nothing lost
- Why: voices lived in whichever database a launch used (`data/alan.db`, or `data/my-interview/alan.db` from `start_alan.sh`), so the 4 voices of Dec 1–2 (Aman, My voice, kitty sharma, kitty sharma 2) vanished from the Voice page when Alan was started the default way.
- Now every launch uses one store, `services/alan/voice_store.py`: `data/voices/voices.db` (table `alan_voice_profiles`) and `data/voices/recordings/<id>.wav`, in the main checkout even from a git worktree (`ALAN_VOICE_STORE_DIR` overrides). The media folder only holds copies for playback.
- Delete marks the voice deleted (`deleted_at`): record and recording stay; the Voice page lists "Deleted voices" with Restore (`POST /api/local/voice/profiles/{id}/restore`). The page shows where the store is.
- At start: voices.db is copied to `data/voices/backups/` (newest 50 kept), then voices found in older databases (the app's own, `data/alan.db`, `data/*/alan.db`) are imported once, with their recordings.
- Verified on the real data: all six voices imported with recordings, Laddu still in use. 6 new tests; 67 voice tests pass. The 30 failures in `test_tech_e2e.py` / `test_tech_units.py` fail the same way without this change.

## Round 21: originals and kept clips in the voice store
- New voices keep the recording exactly as uploaded: `data/voices/originals/<id>.<ext>` (column `original_path`), next to the cleaned 24 kHz copy used for cloning. Voices saved earlier have no original (it was not kept then).
- "Keep this clip" on each preview saves the exact audio heard to `data/voices/clips/<clip id>.wav` with its text, tone, engine and length (table `alan_voice_clips`). Each voice lists its kept clips; removing one only hides it (`deleted_at`), the file stays.
- API: `POST /api/local/voice/profiles/{id}/clips`, `DELETE /api/local/voice/clips/{clipId}`; voices now carry `originalUrl` and `clips`.
- 4 new tests.

## Round 22: safe reconnect (offline_plan 1.3)
- Before: reloading or closing the tab abandoned the interview at once, and coming back started a new one from the first question.
- Now the page-close signal (`POST /leave` with `reason: "disconnected"`) pauses it: `services/alan/reconnect.py`, columns `paused_at`, `resume_by`, `paused_seconds`. The candidate has `ALAN_RECONNECT_GRACE_SECONDS` (300; 0 = old behaviour) to come back, plus 5 minutes once for the device check. They see "Welcome back", skip the consent page, redo the device check and get the same question.
- The clocks stop while away: the room timer, the spoken interviews' time limit, technical section, hint and idle timing, and the reported duration. After a browser crash (no signal) the time away counts from the last turn or presence check.
- Not back in time: the minute sweep abandons it (`reconnect_timeout`). The Leave button still ends it at once. Practice interviews and production fidelity mode are unchanged.
- Reviewers: pauses and returns are in the audit log; the session page has a Reconnects tile with the time away.
- Recording: the browser now names one file per visit to the room. Before, every 15-second chunk became its own file.
- Checked in Chromium (fake camera and microphone, no model): reload, return to the same question, 27 s away not counted, tab closed, abandoned after the grace. 13 new tests. Not checked: a coding round in the browser (Docker was off), a real camera and microphone.

## Round 23: shorter waits, better listening, better questions
- Measured first. In the one timed real interview the candidate waited 3.8 s (median): 2.2 s to decide they had finished, then transcription, then the model. Recognition started only after the silence ended. base.en disagreed with large-v3 on 33% of the words of the real answers; small.en with the hint 16%.
- Early transcript (`services/alan/early_transcript.py`, `POST /early_transcript`): the room sends the answer so far at each 0.3 s pause. Answers over 20 s are kept in parts (107 s answer: 5.7 -> 0.9 s, same error). Cutting at every short pause raised the error from 16% to 24% and was dropped. Any mismatch transcribes the full audio again.
- End of turn reads that text: a finished sentence waits 1.2 s (was 1.7 s), one with no full stop or a trailing word 2.2 s. On 70 cuts inside a sentence the text gave away 55 (last word alone: 13), 1 false alarm in 14 finished answers. With no punctuation at all in a longer text it falls back to 1.7 s.
- Default model small.en in improved mode, 8 threads on 16+ logical CPUs. The vocabulary hint ends with a full stop: without it small.en left out full stops.
- Live, real models, same four spoken answers (`live_endpointing.py` setup, 2 runs each): answer end -> next question 4.7 s (4.2 s without the first, colder run) -> 3.4 s; first sound 1.9 s -> 1.6 s.
- Alan no longer reads answers back: the old check let through 247 of 255 recorded read-backs, `plain_ack` leaves the nod ("Right."). No second "Thanks for joining". A follow-up that only turns the answer into a question is replaced (`replace_echo`). A missed answer in a technical interview repeats only the question.
- Role form: switch "Questions written for this job" (`question_bank: "auto"`, existed but had no control). Compared on three jobs: the standard script for a Learning and Development role asks mostly about Excel. On by default for new roles only; existing roles keep their setting because it also changes scoring to per-question.
- Not checked: real candidates' voices in the live room, two interviews at once.

## Round 24: follow-ups that ask about what is missing, and fair scores in short interviews

- **Scoring fix.** In a question-bank interview, a question Alan left out himself (no time left, already covered, or made optional by a shorter interview length) scored 1 out of 5. A candidate with 4.5 on 7 answered questions of 12 failed at 3.04. Such questions are now left out of the mean (`question_bank.dropped_stages`, marked `leftOut` in the report). Questions not reached because the candidate left early, or dropped after a run of "I don't know", still score 1. A pass that rests on fewer than half of the questions goes to a recruiter.
- **Prepared follow-ups** (`brain/bank_probes.py`). When a role is saved, and again at plan time if needed, the background model writes 3-4 expected points per bank question with one follow-up each. Follow-ups that give the point away, need facts the candidate was not given, or only ask "how would you check that?" are rewritten once, then dropped. In the interview the fast model says which points the answer made and Alan asks about the first missing one.
- The live writer still asks when nothing is prepared, the answer was to a different question, or a call fails. Questions about the candidate's own project are always left to it.
- The points only choose the follow-up. They do not change scores, are not in the plan, and are not sent to the candidate. Stored in `<ALAN_DATA_DIR>/bank-probes/`. Off with `ALAN_PREPARED_FOLLOWUPS=false`.
- Measured on 24 recorded weak answers not used for tuning, real models: generic "how would you check" follow-ups 15 -> 3; 18 of 24 used a prepared follow-up (4 of the other 6 were about the candidate's own work); choosing takes 0.47 s against 0.69 s for writing one live. Preparing takes about 7.4 s per question, in the background.
- Known limits: a few prepared follow-ups are still weak, and some expected points are debatable. Recruiters can correct them in the role form (Round 25).

## Round 25: review and edit a role's questions

- The role form has a **Review the questions** panel (`QuestionReview.tsx`, `POST /api/local/question_review`, admin only, `brain/question_review.py`). It shows each question with its expected points and follow-ups, also for a role that is not saved yet. Writing a new set took 16 s for the questions and about 2 minutes for all points (real models, 12 questions); later it is read back at once.
- **Edit these questions** turns Alan's list into the role's own fixed `question_bank` list. Questions, skills, points and follow-ups can be changed, added and removed; Alan can rewrite the points of one question. **Use questions written by Alan** goes back to automatic.
- Edited points are stored as `question_bank[].points: [{point, probe}]` and win over prepared ones. A recruiter's follow-up is asked as written. A question without points keeps the prepared ones.
- An automatic list can change when the job description, domain or difficulty changes, or when its 7-day cache expires. A list that was edited or taken over does not.

## Round 26: prepared follow-ups in Mock Interview

- Mock Interview keeps its own questions (a role's questions stay out of practice), but now prepares 3-4 expected points and follow-ups per question with the same writer and checks as real interviews (`mock_interview._prepare_followups`). This runs after the plan is ready, so the session starts as before; about 8 s per question.
- The points live in the session's own plan and are deleted with it. They are not used for the coaching feedback and not sent to the candidate.
- The one evaluator call also names the first missing point, so there is no second model call (tried: a second call, also in parallel, took 0.9 s because the model server runs one request at a time). If a live follow-up uses an expected point's own words, that point's prepared follow-up is asked instead.
- Measured on 20 weak answers written by the model, 5 topics, real models: 16 used a prepared follow-up; 0.65 s against 0.53 s for a live one. Live mock follow-ups were not generic to begin with, so the gain is smaller than in real interviews. A live follow-up can still hint at the answer.
- Needs improved mode; off with `ALAN_PREPARED_FOLLOWUPS=false`.

## Round 27: good answers are tested with a "what if"

- Gap: an answer Alan judged good ended the question (932 of 1,465 answers in the 72 recorded bank interviews), so a rehearsed one was never tested.
- `brain/what_if.py`: per bank question the background model writes a follow-up that changes one condition; a second call and code checks drop weak ones. Stored in `bank-probes/`, about 10 s per question, written after the expected points. Nothing for questions about the candidate's own project.
- Live: after a good first answer (score 4+), one per 4 questions, at most 3, spread over the interview, only with follow-ups and time to spare. No model call. After the reply Alan always moves on.
- The reply never changes the score. The report says on how many the candidate adapted (`questionBank.whatIfs` and a verdict bullet).
- The normal 1-5 score could not judge the reply: on 22 recorded answers "held up" was 18 for replies that repeated the first answer and 13 for replies that adapted. A separate check ("did it deal with the new condition?") got 45 of 45 pairs right. Both replies were written by the same model and are clear-cut, so real ones will be harder.
- Role form: the "what if" is shown, editable, and can be left empty for none.
- Off with `ALAN_STRONG_FOLLOWUPS=false`. Not in Mock Interview, the general track or the coding interview.

## Round 28: the answer rubric and scorer, tuned

- Checked against the 1,215 graded workbook answers. Method: tuned on role folds 1-2, checked on folds 3-4 without any question or answer that also appears in 1-2. (Earlier rounds had tuned the old scorer on folds 1-3.)
- Found: the background model graded every question with one generic idea of "complete", so plainly worded full answers were marked 3-4 and single correct steps 3.
- Now it grades each answer twice and the mean counts (`brain/answer_rescorer.py`): the old parts rubric, plus a checklist it writes from the question alone (two items of core approach, two of the check, limit or decision it turns on), marked yes/partly/no. Live judge weight 0.4 -> 0.2. Pass bar unchanged at 3.3.
- Results, old -> new:

| | Tuning roles | Unseen roles |
|---|---|---|
| Error per answer | 0.545 -> 0.491 | 0.598 -> 0.546 (reduction 0.053, 95% range 0.024 to 0.081) |
| Error per candidate | 0.191 -> 0.159 (43) | 0.184 -> 0.165 (26; range includes zero) |

- Verdicts, 69 candidates: automatic passes 19 (15 right) -> 24 (21 right); recruiter 25 -> 22; good candidates failed 1 -> 0. Agreement with the reviewers' bar is unchanged at 82.6%.
- Better inside every answer-length group, so it is not the workbook's "longer is better".
- Tried and dropped: asking for a 1-5 score directly (error 0.84 against 0.52 for the old scorer, same answers); marking against the points prepared for the follow-ups (0.62; strong answers often take another valid route); the checklist alone (good on tuning roles, no better for candidates on unseen ones).
- The report stores the checklist per answer and lists what the first answer did not cover.
- Cost: about 3.5 s per answer after the interview instead of 1 s (15 answers: 51 s). Nothing changes during the interview.
- Limits: the candidate answers and grades are the workbook's, many from a template, and some 5s went to generic answers; follow-up replies kept their old stored scores in this measurement. No real candidates graded by people yet. The general-track, coding and Mock Interview rubrics have no graded answers and were not changed.
