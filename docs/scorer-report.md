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

## The fast Qwen 4 scores the same

"Brilliance" is another program for the same model, with its own model file. On the r9700 it writes about 370 tokens per
second for one request instead of 77, and about 800 in total for eight at once. 350 saved answers were scored again:

| | Fast version against the saved scores | Old version against its own saved scores (119 answers) |
|---|--:|--:|
| Average difference | 0.18 | 0.18 |
| Same decision on each point | 98% | 98% |

On 120 graded answers that neither had scored before:

| | Fast | Old |
|---|--:|--:|
| Distance, 60 from the locked topics | 0.96 | 0.98 |
| Distance, 60 from the choice topics | 0.96 | 0.97 |
| Same ranking (1 = same order), both sets | 0.75 / 0.81 | 0.70 / 0.83 |
| Too strict | −0.9 | −0.9 |

So the speed costs nothing. The new answers also show that **0.75 was a friendly number: on fresh answers the scorer is about one
point away, and nearly always too strict** (an answer graded 5 gets about 3.5). It still puts answers in nearly the right order.

## Every question was tested with its answers

796 questions with 4,677 test answers, scored by the interview's own scorer on 25 December 2026
(`python -m buddy.services.buddy.questions.factory --new --first --label`, from `backend/`).

| Test answer | Average score | Allowed |
|---|--:|---|
| Excellent | 4.75 | 4.0 to 5 |
| Another right way | 4.13 | 3.4 to 5 |
| Short expert answer | 4.06 | 3.4 to 5 |
| Good | 3.56 | 3.0 to 5 |
| Half right | 2.75 | 1.8 to 3.5 |
| Confident but wrong | 1.19 | 1 to 2.5 |
| Buzzwords only | 1.14 | 1 to 2.5 |

All 796 passed at the end. That did not come by itself: about 340 test answers missed at first, most of them in the first 190 questions,
where the "good" examples were one thin sentence. Qwen 4 wrote most of them again, about 25 were written by hand, and a new answer was only
kept when the scorer put it in the right place. **So this shows that questions, points and scorer fit together. It does not show that
the scores are right.** Claude read the new good and excellent examples, because people see them, and corrected two factual mistakes the
scorer had let through (a sample size of 40,000 where about 6,500 is right, and a null value explained wrongly).

| Other checks on the same day | Result | Goal |
|---|--:|--:|
| 500 built interviews, 5,204 questions: something invented | 0 | 0 |
| Skill questions that come from the checked bank, nine usual jobs | 87% | 80% |
| 154 questions written by Qwen 4, last run with the newest rules: something invented | 1, blocked by a new check since then | 0 |
| 60 "stronger answers": a made-up number, result or name | 0 | 0 |
| Largest difference between the four styles for the same answer | 0.13 | 0.3 |
| Places with fewer than two questions, senior AI engineer | 0 | 0 |

The other jobs still have thin places on the map (43 to 72 each), because the plan put the AI engineer first.

## What these numbers do not say

- **Buddy is half a point to a full point stricter than the graded answers.** Those grades came from a workbook, not from people who heard
  the answers. In the workbook an answer that misses one point gets a 4, in Buddy's rubric it gets a 3. The target of 0.55 is not reached.
- **No person has scored these answers yet.** Two people should score the 40 answers under Admin → Question check. Only then do we
  know how far Buddy is from people. Until then 3.10 and 3.50 stay rough guides.
- The older numbers "87%" and "93%" were measured with an older scorer and say nothing about this one.
