---
id: evaluation
num: 10
part: "AI and LLM engineering"
title: "Evaluation science: datasets, metrics, held-out folds and honest numbers"
labels: "{impl} Evaluation kit (evaluation/): workbook importer, grader replay, live runner, offline rescoring, weight search on folds, context probe, latency benchmarks, label comparison with Cohen's kappa. {theory} MAE, Spearman, kappa, precision/recall/F1, calibration, leakage."
summary: "Alan was measured on a 77-candidate, 1,215-answer labelled workbook and on 15 synthetic live interviews. Metrics: MAE, Spearman, exact and within-1 agreement, verdict accuracy, kappa. Changes were tuned on role folds 1–3 and checked on held-out fold 4. A length-only baseline (Spearman 0.82) exposes label leakage, so agreement within length bins is reported too."
---

## A. Learning objectives

::: objectives
- Choose the right metric for ordinal scores, verdicts and labels, and compute each by hand.
- Explain held-out folds, leakage and why a baseline must be beaten honestly.
- Read Alan's measured results and say exactly what they do and do not show.
- Explain the halo (context) effect measured in Round 6b and how the weighted blend corrects it.
- Design a regression check for a prompt or code change.
:::

## B. Prerequisite knowledge

Mean, median, ranks and correlation; [[ch:model-stages]] for what the judge outputs.

## C. First-principles explanation

**What evaluation answers.** Not "is the model good?" but "does this *system* make the decisions we want, on inputs like the ones it will see, better than the alternative?" That needs (1) a dataset with trusted labels, (2) metrics that match the decision, (3) a baseline, (4) a protocol that prevents fitting to the test set, and (5) a record of conditions (models, settings, dates).

**Metrics for an ordinal 1–5 score.** *Mean absolute error* (MAE) says how far scores are on average. *Exact* and *within-1* agreement are intuitive rates. *Spearman's ρ* measures whether the ranking is right, ignoring a constant shift — useful because a judge that is uniformly harsh still ranks candidates correctly. *Signed error* (bias) shows systematic leniency or harshness.

**Metrics for verdicts.** A pass/fail decision is a classifier: a confusion matrix gives precision (of predicted passes, how many deserved it), recall (of deserving candidates, how many passed) and F1 (their harmonic mean). Which error matters depends on cost: a false fail loses a good candidate silently; a false pass costs a later interview. Alan's borderline band routes uncertain passes to a human, trading recruiter time for fewer silent errors.

**Agreement between labellers.** *Cohen's κ* corrects raw agreement for chance: two raters who always say "pass" agree 100 % but carry no information.

**Leakage and baselines.** If a trivial feature predicts the label, a model can look good by learning it. In this workbook, longer answers were labelled higher: length alone reaches Spearman 0.82. Alan never uses length, so its honest test is agreement *within* bins of similar length (0.34–0.62 in run 1) plus candidate-level results.

**Held-out folds.** Tuning a threshold or weight on the same data you report on overstates quality. Alan's protocol: tune on role folds 1–3, check on fold 4 (different roles). Several attempted changes improved folds 1–3 and failed on fold 4 and were reverted (Round 6e "implication" part: MAE 0.53 → 0.46 on 1–3 but 0.59 → 0.60 on fold 4).

**Noise floor.** Rescoring the same interviews with the same model changed {{fact:bench_rescore_noise}} {M} before repeatable decoding; so a one-interview difference between two configurations is noise. After temperature 0 + seed, two rescoring runs gave identical verdicts (Round 4).

**Calibration.** A score is calibrated if, among answers scored 4, the labels average 4. A judge can rank perfectly and still be mis-calibrated (shifted). Alan handles level shifts with the blend weight and the pass bar rather than with a learned calibration curve.

## D. Visual explanation

::: fig chart_eval_runs

::: fig chart_combine

::: fig conf_matrix

::: fig chart_bank_bar

## E. Mathematical foundations

::: eq mae
MAE = (1/n) Σ |ŷ<sub>i</sub> − y<sub>i</sub>|,   bias = (1/n) Σ (ŷ<sub>i</sub> − y<sub>i</sub>)
:::

::: eq spearman
ρ = Pearson correlation of rank(ŷ) and rank(y); with no ties ρ = 1 − 6 Σ d<sub>i</sub>² / (n(n² − 1))
:::

::: eq kappa
κ = (p<sub>o</sub> − p<sub>e</sub>) / (1 − p<sub>e</sub>),   p<sub>e</sub> = Σ<sub>k</sub> (n<sub>A,k</sub> · n<sub>B,k</sub>) / n²
:::

::: eq prf
precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = 2PR/(P+R)
:::

::: example Worked example: four answers
Labels y = (5, 2, 4, 3); Alan's scores ŷ = (4.6, 3.0, 3.8, 3.2).
MAE = (0.4 + 1.0 + 0.2 + 0.2)/4 = 0.45. Bias = (−0.4 + 1.0 − 0.2 + 0.2)/4 = +0.15 (slightly lenient).
Ranks: y → (4, 1, 3, 2); ŷ → (4, 1, 3, 2) → d = 0 → ρ = 1.0. The ranking is perfect even though the weak answer was over-scored by a full point — exactly why both metrics are reported.
Confusion matrix of [[fig:conf_matrix]]: P = 33/44 = 0.75, R = 33/34 = 0.971, F1 = 2·0.75·0.971/(0.75+0.971) = 0.846.
:::

**Kappa example.** Two raters label 10 answers pass/fail: both say pass on 5, both say fail on 3, and they disagree on 2 (one each way), so p<sub>o</sub> = 0.8 and each rater says pass 6 times. p<sub>e</sub> = (6·6 + 4·4)/100 = 0.52 → κ = (0.8 − 0.52)/0.48 = 0.58 ("moderate").

**Blend weight.** Final answer score f = w·live + (1−w)·background. Choose w on folds 1–3 to minimise candidate-level error; Alan's search chose w = 0.4 (`LIVE_WEIGHT`). With live bias +0.44 and background bias 0.00 on weak candidates, the expected blend bias is 0.4·0.44 = 0.18 for a linear blend of the two biases (ignoring the old round-half-up step); the measured result was +0.09 {M}. {INF} The extra reduction most likely comes from dropping the old round-half-up step, which the log identifies as a source of upward bias.

## F. Algorithms and data structures

**Spearman with ties** (`build_excel.spearman`): sort indices by value, give tied runs their average rank, then compute Pearson on ranks. O(n log n).

**Weight search** (`combine_search.py`): grid over w, compute per-candidate mean scores on folds 1–3, pick the w with the lowest error, then report fold 4. O(|grid| · n).

**Offline rescoring** (`rescore_offline.py`): every report stores each answer's live, background and final score (`questionBank.questions[].answers`), so a new scoring rule or pass bar can be evaluated on a finished run *without any model calls* — the key enabler for fast, honest iteration.

**Context probe** (`context_probe.py`): replay 100 stored live judge requests with and without the conversation history; compare scores. Measured {{fact:halo_context}}; removing history made scores 0.4 low and ranking worse (0.844 → 0.783), so the history stays and the level is handled by the bar.

## G. Actual repository implementation

| Tool | Purpose |
|---|---|
| [[src:evaluation/dataset/import_workbook.py]] | workbook → candidates, visible answers, hidden labels, role folds |
| [[src:evaluation/dataset/grade_answers.py]] | grader replay of all 1,215 answers through the real evaluator code, plus length baseline and length bins |
| [[src:evaluation/dataset/run_all.py]] | full live run, three interviews at a time; kills stray Alan processes first (Round 6 runner bug) |
| [[src:evaluation/dataset/analyze_run.py]] | agreement, bias by band, verdicts, latency |
| [[src:evaluation/dataset/rescore_offline.py]] | new rules on stored scores, no model calls |
| [[src:evaluation/dataset/combine_search.py]] | live/background weight search on folds |
| [[src:evaluation/dataset/context_probe.py]] | halo effect of conversation history |
| [[src:evaluation/dataset/spec_bench.py]] | speculative decoding agreement and speed |
| [[src:evaluation/compare_labels.py#kappa]] | human labels vs Alan, agreement, κ, confusion |
| [[src:evaluation/regression/replay_judge.py]] | replay stored judge calls after a prompt change |
| [[src:evaluation/harness/candidate.py]] | question-aware synthetic candidate with personas |
| [[src:evaluation/finetune/build_sft.py]] | 304 length-balanced training rows + 215 held-out rows (prepared; not run: no torch/peft) |
| [[src:evaluation/resume/bench_resume_scorer.py]] | Resume Scorer benchmark on 77 résumés |
| `evaluation/dataset/results/` | stored grader outputs: `grade-dry-structure.json`, `grade-dry-oracle.json`, `grade-dry-oracle2.json`, `grade-dry-bank.json`, `grade-dry-check.json` (dry runs, no GPU), `grade-live-qwen3-8b.json` (run 1 judge), `grade-run2-optimised.json` (run 2), plus `answers_text.json` and `live_server_ms.json` (empty placeholders in this snapshot) |
| `evaluation/latency/bench-result.json` | endpointing benchmark output used in Chapter 15 |
| `evaluation/regression/run3/` | live run 3 report, gold labels, sessions and recorded live calls for replay |

## H. End-to-end worked example

Evaluating the "anchored per-question score" change (Round 6b) without any GPU time:

1. Hypothesis: the stage score should come from the answer to the bank question, with a follow-up lifting it by at most 1, instead of the best answer in the stage.
2. Implement `question_score` and run `rescore_offline.py` on run 2's stored reports.
3. Result {M}: per-question Spearman 0.691 → 0.712, candidate Spearman 0.822 → 0.844, false fails at 3.5: 1 → 0.
4. Check whether follow-ups explained the ~0.27 upward bias: they did not → look elsewhere → the context probe found the halo effect.
5. Fix the level with the blend weight (Round 6d), re-tune the bar to 3.3 with a 0.3 recruiter band, verify live on five interviews: weak-candidate bias +0.43 → +0.11, a strong candidate still auto-passes.

## I. Architecture and design rationale

::: tcap eval_alts | Evaluation strategies used
| Strategy | Cost | What it catches | Used for |
|---|---|---|---|
| Unit tests | seconds | logic regressions | every change |
| Grader replay (real code, stored or live judge) | 45–50 min on GPUs | judge quality on 1,215 answers | prompt/judge changes |
| Offline rescoring | seconds | rule/threshold changes | bars, combinations |
| Live synthetic interviews | hours | conversation flow, latency, crashes | releases |
| Human labels + κ | human time | ground truth drift | not yet systematic |

## J. Failure scenarios and edge cases

- **Synthetic candidates**: "The synthetic candidates answer by keyword matching, so some answers don't fit the question" (log.md Known limits). Some strong-candidate failures were harness artefacts.
- **No real microphones or voices**: only each interview's first answer was spoken audio in runs 1–3.
- **Label noise**: the author's personal review found the workbook label right in 9 of the 11 biggest disagreements — so labels are mostly, not always, right.
- **Run contamination**: a stray Alan process claimed jobs and corrupted run timing (Round 6 runner bug) — fixed in the runner.

## K. Performance analysis

Key measured outcomes (all on synthetic data): answer-level {{fact:ds_grader_r2}}; held-out {{fact:ds_fold4}}; strong answers scored 1–2: {{fact:ds_strong_low}}; verdict accuracy at 3.5: {{fact:ds_verdict_acc}}; weak-candidate bias {{fact:combine_bias}}; candidate mean error {{fact:combine_mae}}. Latency from the same runs: {{fact:ds_turn_p50}}.

## L. Testing and verification

`test_question_bank.py` covers `question_score`, `bank_decision` and the band; `evaluation/dataset/dry_setup_check.py` and `grade_answers.py --mode structure/oracle` run without GPUs (structure mode: 1,215 of 1,215 answers through the real code path; oracle mode reproduces the expected scores exactly — Round 5).

## M. Improvements and production considerations

{PROP} Collect real interviews with human labels from two raters and report κ between humans and between human and Alan. {PROP} Track calibration per score level. {PROP} Monitor `questionBank.liveLean` (live − 27B per interview; flagged above +0.8) as a drift signal in production.

## N. Common misconceptions

::: myth
**"High correlation means accurate scores."** Correlation ignores shifts: perfect ranking with +1 bias is possible.
:::

::: myth
**"Beating 0.7 Spearman is good."** Not if a length-only baseline gets 0.82 on the same data.
:::

## O. Key takeaways

::: takeaway
1. Match the metric to the decision: MAE/bias for level, Spearman for ranking, precision/recall for verdicts, κ for labellers.
2. Beat the baseline honestly; report within-length-bin agreement when length leaks.
3. Tune on folds 1–3, report fold 4; revert changes that do not hold.
4. Store per-answer scores so rules can be re-evaluated offline.
5. Context makes the live judge lenient (+0.71); a 0.4/0.6 blend corrects the level.
6. Everything here is synthetic data; real-candidate validation is still open.
:::

## P. Interview preparation

::: interview
**Q. Your judge has Spearman 0.73 but a length baseline gets 0.82. Is it useless?** [[q:Q26]].

**Q. How do you choose the pass bar and the review band?** [[q:Q27]].
:::

## Q. Practical laboratory

::: lab Lab 10 — compute metrics on your own labels
1. Write five (label, score) pairs from any test interview report (`questionBank.questions[].answers`).
2. Compute MAE, bias and Spearman by hand.
3. Check with `from build_excel import spearman` (run from the repository root with `PYTHONPATH=evaluation/dataset`).
4. Expected: identical Spearman to three decimals.
5. Troubleshooting: Spearman returns None for fewer than 3 pairs or constant input.
:::
