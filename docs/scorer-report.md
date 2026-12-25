# How good are Buddy's scores?

Measured on 24 and 25 December 2026 with the scorer that the full interview really uses.
Run it yourself: `python -m buddy.services.buddy.questions.scorer_test choice` (from `backend/`).

## Result

**Qwen 4 scores without thinking.** With thinking it was slower and further away from the graded answers.

| On the choice set (40 graded answers, 10 questions with 4 test answers) | Without thinking | With thinking |
|---|--:|--:|
| Average distance from the graded score | **0.77** | 0.99 |
| Agreement beyond luck (weighted kappa) | **0.71** | 0.43 |
| Too kind (+) or too strict (−) | −0.6 | −0.8 |
| Excellent, half right and wrong answers in the right order | 10 of 10 | 9 of 9 |
| Confident wrong answers noticed | 10 of 10 | 9 of 9 |
| Short expert answers scored fairly | 10 of 10 | 9 of 9 |
| Time for one answer (two at once) | **7.8 s** | 35.5 s |

The 27B model was not tried again: it would have to push out Qwen 4, and other projects share that card.

## What was changed

| Problem | Before | Now |
|---|---|---|
| A short answer that proved everything got too few points, because the model wanted "more detail" | 4 of 14 scored fairly | 14 of 14 |
| One general text said what is weak, good and excellent | One for a whole section | One for every single thing that is scored |
| A wrong main idea was not named | No | Quoted, with one sentence on what is true. Knowledge is then at most 2 |
| A doubtful score stood after one look | One look | A second look, and a third when the two differ by more than 0.5 |

The rule for short answers is in the code, not only in the prompt: every point proved and no wrong main idea means that a 3 becomes a 4.

## The final exam

The locked set (50 graded answers, 10 questions with 4 test answers) was opened once, on 25 December 2026, after the last change. No
question or topic in it was used to improve the scorer.

| | Choice set | Locked set |
|---|--:|--:|
| Average distance from the graded score | 0.77 | **0.75** |
| Agreement beyond luck (weighted kappa) | 0.71 | **0.74** |
| Too kind (+) or too strict (−) | −0.6 | −0.6 |
| Right order: excellent, half right, wrong | 10 of 10 | 10 of 10 |
| Confident wrong answers noticed | 10 of 10 | 10 of 10 |
| Short expert answers scored fairly | 10 of 10 | 9 of 10 |

Nearly the same numbers on questions it had never seen, so the scorer was not just fitted to its practice questions.

**One small rule came after the exam.** In the test interviews, answers lost points for "no trade-offs" although nobody had asked about
them. Now a low mark there only counts when the question, its points or Buddy asked for it. The saved marks were recomputed with this
rule, without asking the model again: the locked set moves from 0.75 to 0.74, and short expert answers from 9 to 10 of 10. The table above
shows the exam as it was taken.

## What these numbers do not say

- **Buddy is about half a point stricter than the graded answers.** Those grades came from a workbook, not from people who heard
  the answers. In the workbook an answer that misses one point gets a 4, in Buddy's rubric it gets a 3. The target of 0.55 is not reached.
- **No person has scored these answers yet.** Two people should score the 40 answers under Admin → Question check. Only then do we
  know how far Buddy is from people. Until then 3.10 and 3.50 stay rough guides.
- The older numbers "87%" and "93%" were measured with an older scorer and say nothing about this one.
