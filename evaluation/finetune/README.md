# Fine-tuning the live judge (prepared, not run)

Nothing here has been trained. Training needs a GPU, and this was a dry-test round.

## Order: fix the prompt and code first, then measure, then train

1. Run the grader replay on the real model and record the baseline:
   `python evaluation/dataset/grade_answers.py --tag qwen8b-v1 --mode real`
2. Train only if, on the **held-out roles**, the judge is worse than the length-only baseline inside the length bins. That is the gap this data can teach, and the one prompting has not closed.

## Data

`python evaluation/finetune/build_sft.py --holdout fold4`

| What | Value |
|---|---|
| Rows | 304 training rows (about 1,000 before balancing) and 215 held-out evaluation rows |
| Held-out roles (fold4) | Applied Mathematics, Computational Physics, Frontier Engineer, Materials Science, Software Developer |
| Format | `{"messages": [system, user, assistant]}`: the exact request Buddy's judge sends, and a target reply in the judge's JSON |
| Target | The eight answer parts encode the expected 1-5 score; `answer_score` maps them back exactly |
| Length balancing | Every length bin has the same score mix, so "longer is better" cannot be learned. Rows are dropped, never invented, which is why only 304 remain |

That is small. It is enough for a light LoRA that teaches the output format and the correctness parts, not enough for new knowledge. More labelled, length-balanced answers would help more than more epochs.

## Suggested run

The setting is Qwen3-8B on ROCm with PEFT: one GPU, the R9700, so the live lane keeps serving.

| Setting | Value |
|---|---|
| Base | Qwen3-8B (the bf16 weights, not the GGUF), thinking off in the chat template |
| Method | LoRA, rank 16, alpha 32, dropout 0.05, on attention and MLP projections |
| Loss | Assistant tokens only |
| Learning rate, epochs | 1e-4, 2 epochs, batch 8 by gradient accumulation, max length 6,144 (the system prompt is about 4,500 tokens) |
| Time on one R9700 | An estimate: 30-60 minutes |
| Export | Merge, convert to GGUF Q4_K_M with llama.cpp `convert_hf_to_gguf.py` and `llama-quantize`, then load on the 9070 XT through the gateway |

## Checks before using a tuned model

All of these must hold:
- The held-out roles beat the base model on exact, within-1 and Spearman, and inside every length bin.
- The original 15 interviews (`evaluation/regression/replay_judge.py`) do not get worse.
- JSON stays valid on all 1,215 answers, with no rise in meta or repeat-request mistakes.
- Live speed is unchanged: same output length, same model size.
