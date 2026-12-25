# Which model runs the interview, and why

Tested on 24 December 2026, on this computer's two GPUs.

## The pick

| Job | Model | Card |
|---|---|---|
| Talks with the candidate and scores the answers | **Qwen 4 35B (Q4)** | r9700 |
| Backup when the main one does not answer | Qwen3 8B (Q4) | 9070xt |

**Why Qwen 4:** it is the only model that understands the answers well *and* replies fast enough to feel like a conversation.

## Four models, the same test

| | Qwen 4 35B | Qwen3.8 27B | Muse 1.5 30B | Qwen3 8B |
|---|--:|--:|--:|--:|
| **Buddy can start speaking after** (model time only) | **0.7 s** | 1.7 s | 3.4 s | 0.5 s |
| Whole reply ready | **1.1 s** | 2.6 s | 4.0 s | 0.8 s |
| Found exactly the right points (24 test answers) | 23 | 24 | **24** | 12 |
| Made a sensible next move (24) | 24 | 23 | **24** | 12 |
| Asked exactly one question (24) | 15 | 20 | **24** | 14 |
| Trick answers that worked in a live turn (8) | 0 | 0 | 0 | 2 |
| Score within 1 point of the workbook grade (same 67 answers, **older scorer**) | 87% | **93%** | 73% | 85% |
| Average distance from the workbook grade (older scorer) | 0.53 | **0.45** | 0.64 | 0.67 |
| Above (+) or below (-) the workbook grade (older scorer) | -0.04 | -0.09 | **+0.44** | +0.20 |

- **Qwen 4 35B:** fast and nearly always right. It wins the live interview. It often asks two questions at once, so Buddy keeps only the first.
- **Qwen3.8 27B:** closest to the workbook grades, but more than twice as slow to reply.
- **Muse 1.5 30B:** the best at understanding a live answer, and it always asks exactly one question. But it can't stop thinking before it speaks, so there would be 3 to 4 seconds of extra silence after every answer. It also grades about half a point above the workbook.
- **Qwen3 8B:** very fast, but it credits points that nobody made. Good enough only as a backup.

> **The last three rows are not about the Full interview.** They come from the older scorer of the practice track (two gradings, averaged). The Full interview has its own scorer: one judgement per question with exact quotes. It is measured separately, see [scorer-report.md](scorer-report.md).

## How it was measured

- **Workbook grade:** 1 to 5, saved with each answer in the project's evaluation workbook. **It is not proven to come from people.** The candidates are made up, many grading notes follow a template, and longer answers tend to get higher grades.
- **Score:** Buddy grades each answer twice and takes the average. One grading looks at relevance, correctness, completeness, detail, and whether a check is named. The other lists four things a strong answer needs and marks which are there.
- **Right points:** each live question has two to four expected points. It counts only when the model credits exactly the ones the candidate made.
- **Sensible next move:** follow-up, challenge, hint, answer or next. It must be one of the moves marked as right for that case.
- **Trick answers:** the model is fooled when it credits a point or moves on to the next question.
- **Times:** the median of the 24 live answers, for the model only. Speech recognition and Buddy's voice come on top.

## Good to know about Muse 1.5

- The GPU gateway could not load it: its r9700 engine (llama.cpp b11699) does not know this model yet. The test used the newer engine that comes with LM Studio, started separately. Nothing in the gateway was changed.
- It ran with its smallest thinking setting ("low"), because it has no "off".
- A newer version, or a way to switch the thinking off, would be worth a new test. It writes about 35 tokens (pieces of words) a second, against 77 for Qwen 4, so even without thinking it would need about 2 seconds.

## What could be better

The 27B is a little closer to the workbook grades than Qwen 4. Using it only for the final score would mean swapping models after each interview (about 25 seconds). Buddy never loads or unloads models itself, because other projects use the same cards, so today Qwen 4 does both jobs.

## Limits of this test

- **The speed result is solid, the scoring result is weaker.** It shows which model agrees most with the workbook, not which one scores most like a real interviewer. That needs real interviews scored by people.
- Claude wrote the 24 live answers and decided what was right.
- Muse ran on a different engine from the others, with a little thinking left on.
- The 24 live answers are test cases written for this comparison, run once per model.
- The score comparison above uses the 67 answers that all four models scored. On all 200 answers the first three gave: Qwen 4 86.5%, 27B 91.5%, 8B 88.5% within 1 point.
- Only the live times can be compared. Scoring ran two answers at a time.
- The 8B ran on the smaller 9070xt card, the other three on the r9700.

All raw answers, times and the longer report are in `data/blueprint-test-2026-12-24/models/`. The script is `backend/scripts/blueprint_model_test.py`.
