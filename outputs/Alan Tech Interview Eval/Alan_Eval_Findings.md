# Alan on the eval dataset: findings (30 Nov 2026)

Setup:
- **Candidates and roles:** all 77 candidates and 20 roles, run in the requested order (FAANG-level, then quant, then data science, then the rest).
- **Hardware and models:** the dual-GPU stack only. Qwen3-8B on the RX 9070 XT does the live judging and follow-ups; Qwen3.8-27B on the R9700 does planning and scoring.
- **Interview length:** full length for everyone.

There were two complete runs:
- **Run 1** is the code as it stood, after the blocking bugs below were fixed.
- **Run 2** is after the optimisations.

Each run also re-graded all 1,215 workbook answers through Alan's judge (the "grader replay").

Workbooks (same layout, in this folder):
- `Alan_Eval_Results_run1.xlsx` holds the before results, and `Alan_Eval_Results_run2.xlsx` the after results.
- **Candidates tab:** candidate_id, jd_id, jd, resume, score, verdict.
- **Interview tab:** candidate_id, jd_id, verdict, score and reason for verdict, then question_k, answer_k and score_k (plus expected_k and live_score_k) for each question.
- **Other tabs:** Transcript, Grader replay and Summary.

## Verdict on the model

| | Run 1 | Run 2 | Length-only baseline |
|---|---|---|---|
| Answer score vs label: Spearman (1,215 answers) | 0.624 | **0.731** | 0.82 |
| Exact / within 1 point | 0.354 / 0.834 | **0.523 / 0.943** | 0.539 / 0.985 |
| Mean abs error | 0.87 | **0.54** | 0.48 |
| Held-out roles (fold 4): Spearman / MAE | 0.670 / 0.80 | **0.746 / 0.60** | |
| Strong answers (4-5) scored 1-2 | 114 of 561 | **27 of 561** | |
| Weak answers (1-2) scored 4-5 | 6 of 272 | 6 of 272 | |
| Live interviews, candidate score: Spearman / within 1 point | 0.717 / 97.4% | **0.759 / 100%** | 0.835 / 100% |
| Server time per turn, p50 / p90 (3 interviews on one GPU) | 6.4 s / 11.0 s | **5.35 s / 7.7 s** | |
| Alan turns per interview | 29.5 | **22.6** | |

## Update 2: weak-candidate overscoring fixed (current rules)

- **The problem.** Weak and middling candidates were scored about 0.4 above their labels.
- **The cause.** The live judge is lenient once it has seen the conversation (+0.44), while the post-session 27B judge was unbiased. Rounding the two-judge mean half up added more.
- **The fix.** The final answer score is now 0.4 × live + 0.6 × 27B, with no rounding.
  - Weak-candidate bias: +0.40 → +0.09.
  - Candidate mean error: 0.30 → 0.19.
  - Rank agreement: 0.855 → 0.875.
  - In five live interviews, weak candidates went from +0.43 to +0.11.
- **The bar.** Strong candidates now read about 0.2 low, so the pass bar is 3.3, with passes below 3.6 going to a recruiter.
  - Routing on run 2: 19 automatic passes (15 labelled pass), 25 borderline to a recruiter, and 25 fails (1 labelled pass).
- **Also done.**
  - Resent or double-sent answers no longer advance the interview twice (verified live).
  - A flaky admin test has a real fix.
  - There is now an evaluation README.
- `Alan_Eval_Results_run2_final.xlsx` holds run 2 scored with these rules.

## Update: per-question scoring and the pass bar (superseded by Update 2)

`Alan_Eval_Results_run2_final.xlsx` is run 2 re-scored with the final rules. No new model calls: it uses the live and 27B scores already stored.

1. **Per-question score.**
   - The answer to the question itself sets the score; a follow-up probe can raise it by at most 1 and never lowers it.
   - Candidate rank agreement rises to 0.844 (from 0.822), and per-question Spearman to 0.712 (from 0.691).
2. **Why live scores ran about 0.27 high.**
   - It wasn't the follow-ups. The live judge scores the same answer **+0.71 higher when it sees the earlier answers in the conversation** (measured on 100 replayed requests).
   - Removing that history makes scores too low and ranking worse (0.844 → 0.783), so it stays. The level is handled by the bar instead.
   - Worth watching with real candidates, because earlier answers can colour later scores (a halo effect).
3. **Bar: 3.5 stays, plus a borderline band.** 3.5 and 3.6 tie (79.7%) under the new scoring. A pass below 3.8 stays PASS but goes to a recruiter to confirm. On the 69 question-bank candidates:

   | Route | Candidates | Labelled pass |
   |---|---|---|
   | Automatic pass | 28 | 22 |
   | Borderline pass → recruiter | 20 | 12 |
   | Fail → recruiter | 21 | 0 |

   No good candidate is failed. The 6 automatic errors are candidates labelled 3.07–3.47, just under the line.
4. **The tool-rubric scorer (M5) no longer runs on question-bank interviews.**
   - It graded Python/SQL proficiency, which these interviews don't test. It put misleading ratings in the report and cost about 30 s of 27B time per interview.
   - The report now shows a card per question and flags answers scored 1–2.

**Ranking and placing candidates: good enough to use, with a human on the borderline.**
- Every candidate lands within one point of the label. Rank agreement is 0.76.
- Confidently wrong answers are caught. "Multiply F1 by 100", "ship because the short-term metric rose" and "call it causal because everyone engaged" all stay at 1–2.
- Run 1 sank one strong answer in five. Run 2 sinks one in twenty.

**Single answers: still noisy.**
- About half of answers land on the exact label, and 94% are within one point.
- It is weakest on long, high-quality answers, where it struggles to tell a 4 from a 5.

**The length-only baseline still scores higher. That is a property of this dataset, not a skill.**
- In this workbook, word count alone predicts the label at 0.82, because answer length rises with label quality.
- Alan never uses length.
- Within answers of similar length, Alan ranks by content (0.44–0.70 by length band in run 2), where length by definition says nothing.

**Where I disagree with the labels after reading the biggest gaps myself:**
- In 9 of 11 cases the label was right and Alan was wrong. Most of those are fixed in run 2.
- Some labels are generous. "State a primary hypothesis and design a test" answers that never state a hypothesis are labelled 4–5 (AT-061-Q07, AT-065-Q07). Alan gives them 1, and I side with Alan.
- Several 4s are half answers that I would mark 3, for example AT-073-Q06, which names the problem but not the fix.

**Recommendation.** Use the final configuration (`Alan_Eval_Results_run2_final.xlsx`): bar 3.5, and a recruiter confirms passes below 3.8 and all fails.

## Issues found in the code (all fixed)

1. **Plans stuck at "running" for 40 minutes.**
   - On Windows the venv `python.exe` is a launcher, so stopping Alan left the real server alive.
   - Each restart then started a second Alan. It could not bind the port, but it still took queued plan jobs and died.
   - The runner now kills the process tree and anything listening on the port. The plan insert is also idempotent now.
2. **Alan's domain track could not fairly interview these candidates.**
   - It runs a fixed 17-stage tool script ("which capability of Python…").
   - Its verdict requires named Python/SQL artifacts, so every strong case-study candidate failed. AT-067, expected 4.15, got FAIL.
   - The fix is a new **recruiter question bank** (`brain/question_bank.py`). It asks the configured questions verbatim, with Alan's own follow-ups and judging, and builds the plan with no LLM call (plan wait 45–75 s → 0 s). The verdict comes from the per-question scores.
   - This is useful beyond the eval: recruiters can now fix their own questions.
3. **A new answer that reused one sentence counted as a "repeat" and was never scored.**
4. **"Nothing more to add" was not recognised as a don't-know.** Alan re-asked the same follow-up, and non-answers got no score; they now score 1.
5. **Case questions got follow-ups about "your own project", even after a correct answer.** Bank answers scoring 4–5 now move on, and weaker ones are probed on method.
6. **Acknowledgements read the answer back** ("Right — Bayes gives 0.02×0.90/…").
7. **One malformed evidence item from the 27B failed the whole post-session report** (AT-062). Such items are now dropped.

## Optimisations

- **Two-model scoring.**
  - The 8B judges live: about 2.2 s of GPU time per turn, and it decides the next question.
  - After the interview, the 27B re-scores every answer with a short prompt that returns only the scoring parts (about 1.8 s and 50 tokens per answer, run 4 in parallel).
  - The final per-question score is the rounded mean of the two.
  - Tuned on role folds 1–3 and checked on held-out fold 4, where it beat either judge alone.
  - The 27B as the live judge was measured and rejected: about 20 s per turn.
- **When the 8B calls an answer wrong, the 27B gives a second opinion.** It can only raise the verdict. It is skipped for question-bank answers, which are re-scored anyway.
- **Flow.** About 23% fewer turns per interview, and no repeated follow-ups.
- **Latency.** The judge's prompt cache already hits (4.4k of 4.8k tokens). The remaining cost is about 180 output tokens at 87 tok/s. Single-line JSON was tried and saved nothing, because the tokenizer already merges the whitespace.
- **Tried and dropped.** A hand-tuned scoring map: no gain.

## Still open

- **The 6 remaining automatic false passes** are all candidates labelled 3.07–3.47, so they're close calls. Widening the band would catch more, at the cost of more recruiter time.
- **The technical track** scores code, not answers. Its candidate score (coding rubric) agrees less with the workbook's Q&A-based label (Spearman 0.60), as expected for a different construct.
- **The 4-versus-5 distinction** is the weakest spot. Fine-tuning data is ready in `evaluation/finetune/` (not run). The run 2 grader replay adds 1,215 scored examples for it.
- **Speculative decoding for the 8B** could cut live judge time. It needs a small draft model with the same tokenizer, which is not on disk.
- **Interview time.** Within the same 3-interview load, run 2 was 16% faster per turn at the median (30% at p90) with 23% fewer turns. Wall-clock time per interview also includes about 1 minute of post-session 27B re-scoring, which the candidate does not wait on.

Details and every number: `log.md` (Round 6). Data: `data/eval-bank-run1`, `data/eval-bank-run2`, `evaluation/dataset/results/`. The run 1 code is kept in `backups/backend-run1-baseline`.
