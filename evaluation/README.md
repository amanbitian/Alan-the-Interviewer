# Evaluation

How to measure Buddy against the interview eval workbook (`outputs/Buddy Tech Interview Eval/Buddy_Tech_Interview_Eval.xlsx`) on the dual-GPU setup.

The GPU gateway serves Qwen3-8B on the RX 9070 XT (live judge and follow-ups) and Qwen3.8-27B on the R9700 (plans, post-session scoring). `run_all.py` starts it when needed. All commands run from the repository root, and need `PYTHONUTF8=1` on Windows.

## The dataset adapter (`evaluation/dataset/`)

| Script | What it does |
|---|---|
| `import_workbook.py` | Reads the workbook into `data/`. Candidates, visible answers, hidden labels (never shown to Buddy), scenarios and role folds go to separate files. Every non-technical candidate gets its 20 workbook questions as a recruiter **question bank**. |
| `dry_setup_check.py` | Checks that all 77 scenarios set up on the intended track, without GPUs. |
| `run_all.py` | Unattended full run: full-length interviews, three at a time, in the order FAANG-level, quant, data science, then the rest. Finished interviews are never re-run. Then it runs the grader replay and builds the workbook. |
| `grade_answers.py` | **Grader replay:** every workbook answer through Buddy's real judge, compared with the labels and with a length-only baseline. `--mode structure` and `--mode oracle` run without GPUs. |
| `build_excel.py` | The results workbook, with tabs Candidates, Interview (one block per question), Transcript, Grader replay and Summary. |
| `analyze_run.py` | Agreement, bias by candidate band, verdicts and latency for a run folder. |
| `rescore_offline.py` | Recomputes a finished run's question-bank verdicts with the current scoring code, without any model calls. It uses the per-answer scores stored in each report. |
| `combine_search.py` | Chooses how to weight the live and post-session judges. It tunes on role folds 1–3 and checks on fold 4. |
| `judge_compare.py` | Compares judge set-ups on a stratified answer sample: 8B, 8B with correctness review, 27B, and the 27B re-scorer. |
| `context_probe.py` | Replays stored live judge calls with and without the conversation history. |
| `smoke_opt.py` | A few live interviews on a second Buddy (port 18101), without touching a running eval. |
| `idempotency_check.py` | Live check that a resent answer does not advance the interview twice. |

### Typical use

```bash
python evaluation/dataset/import_workbook.py
BUDDY_EVAL_WORK=data/eval-new BUDDY_EVAL_XLSX=Buddy_Eval_Results_new.xlsx BUDDY_EVAL_GRADE_TAG=new BUDDY_GRADE_RESCORE=true \
  python -u evaluation/dataset/run_all.py --keep-servers
python evaluation/dataset/analyze_run.py --work data/eval-new --out data/eval-new/analysis.json
python evaluation/dataset/smoke_opt.py AT-067,AT-022          # quick live check of a code change
```

Environment variables for `run_all.py`:

| Variable | Default | Meaning |
|---|---|---|
| `BUDDY_EVAL_WORK` | `data/eval-dataset-2026-11-30` | Run folder |
| `BUDDY_EVAL_XLSX` | `Buddy_Eval_Results.xlsx` | Workbook name in `outputs/Buddy Tech Interview Eval/` |
| `BUDDY_EVAL_BACKEND` | `backend` | Backend folder to run |
| `BUDDY_EVAL_GRADE_TAG` | `live-qwen3-8b` | Grader result name |
| `BUDDY_GRADE_RESCORE` | off | Also score each answer the way a finished question-bank interview does |
| `BUDDY_GRADE_WORKERS` | 3 | Grader parallelism |

## Reading the numbers

- **The length-only baseline is the bar to beat.** In this workbook, answer length alone predicts the label (Spearman about 0.82), because longer answers are labelled higher. Buddy never uses length.
  - The honest measure is agreement *within* answers of similar length (`withinLengthBins`), together with the candidate-level results.
- **Tune on role folds 1–3 and check on fold 4** (`data/role_folds.json`), so a change is not fitted to the roles it is judged on.
- **Question-bank scoring:**
  - **Final answer score:** 0.2 × the live judge plus 0.8 × the post-session 27B score (`answer_rescorer.py`), not rounded. The 27B grades each answer twice, on fixed parts and on a checklist it writes for the question, and the two are averaged.
  - **Per-question score:** the answer to the question itself sets it; a follow-up probe can raise it by at most 1.
  - **Verdict:** pass at 3.3. A pass below 3.6 goes to a recruiter (`question_bank.py`).

Other options:

- **`question_bank: "auto"` in a challenge's Buddy configuration:** Buddy writes the questions from the job description, once per job, and caches them.
- **A `tech_discussion` section with `questions`:** the technical track asks a question bank.
- **The gateway config** (`data/model-benchmark-2026-11-30/gateway.toml`) turns on speculative decoding: `ngram-mod` for the 8B and `draft-mtp` for the 27B. `spec_bench.py` measures it.

Older harness pieces (`run_live.py`, `harness/`, `scenarios/`, `latency_report.py`, `scorecard.py`) drive the original persona scenarios. They are described in `how_to_run.md`.
