# Rubrics and harness: questions, follow-ups, scores

**Rubric** = what "good" means. **Harness** = the code around the model that gives it the right input, checks what comes
back and measures it. The model proposes, code decides.

Changed and measured on 25 and 26 December 2026. "New" marks what the first experiment changed, "26 Dec" the second one (sections 7 and 8).

## 1. Making a question

What Qwen 4 gets: the resume (first 5,000 characters), the job description, the level, the resume line the question is
about, the job that line belongs to, the difficulty, and what was already asked.

| Rule | Who checks it |
|---|---|
| About one real spot in the resume, and fits only this person | Model |
| Fits the level: junior = what they did, mid = choices, senior = decisions for others | Model. **26 Dec:** code too, a senior question needs a decision, risk, cost or agreement, a junior one no strategy or budget |
| One question, at most 40 words | Code |
| No name, tool or number that is not in the resume or job description | Code |
| Nothing treated as a fact that the resume does not say ("when it fell behind") | Second reading by the model |
| Does not read the resume line back, does not start like the others | Code |
| Nothing about age, family, religion, health | Code |
| **New:** a job title in a list of skills ("Project Manager") is no skill | Code |

A refused question is written again, up to 3 times. After that a prepared question is used. **26 Dec:** a right question that was only refused for its
style comes before the prepared one.

Each question comes with 2 to 4 **points** (what a good answer proves) and one prepared follow-up for each point.

| Rule for points (new) | Who checks it |
|---|---|
| Names the kind of thing to show, never the answer the writer imagines | Model |
| Somebody who hears only the question can see that the point belongs to it | Second reading by the model marks the others as `extra` |
| An `extra` point counts only when Buddy asked about it, or the person proved it anyway | Code (`rules.asked_points`) |

## 2. Follow-up questions

What Qwen 4 gets: the question, its points and prepared follow-ups, the talk so far, what is still missing, known wrong claims,
and some facts from earlier answers. **New:** the level, and the resume lines around the question.

| The answer | What Buddy should do |
|---|---|
| "That is not what I did" | **New (`accept`):** believe it, ask about what they did instead. The points change with it, and it costs no score |
| They ask something | Answer from the facts, hand back |
| Something is wrong or sounds too easy | **New: comes before missing points.** One concrete case where it would break. Never correct them |
| Only big words, or only "we" | **New:** stay here, ask for one concrete thing they did themselves |
| About something else | **New:** name the topic, ask the question again in fewer words |
| A point is missing | Ask about it, without naming the missing idea |
| Something remarkable | One extra question, once |
| Everything is proved | Go on |

**New rubric for a good follow-up** (all six must be true):

| Item | Question |
|---|---|
| Listens | Does it pick up something the person really said? |
| Right gap | Does it go for the most important thing that is missing or wrong? |
| Open | Does it leave the answer to the person? |
| No claim | Does it avoid facts nobody mentioned? |
| New | Is it not answered or asked already? |
| Natural | Would a good interviewer say it like this? |

What code checks:

- One question. **New:** "Tell me about the hardest part." is one too.
- It gives no point away. **New:** plain words ("specific", "concrete", "work") and words of the resume give nothing away. About somebody's own work it
  takes two telling words, about knowledge one. **26 Dec:** a design takes two as well.
- **New:** when a line is refused, its first sentence stays ("So you filtered by region first.") and the prepared follow-up comes after it.
- **New:** no praise before a follow-up. "That's a solid approach" before a doubt tells people the wrong thing.
- **New:** the model has to fill in every field. When some could be left out, one line in twenty was only the word "about".
- **26 Dec:** a later question that the person already answered is left out (`covered`).
- Not asked before, core points first, at most 1 / 2 / 3 follow-ups (easy / medium / hard).

## 3. Scoring

Every question gets 1 to 5 on a few items:

| Section | Items and share |
|---|---|
| Projects | Depth 35, own work 30, trade-offs 20, communication 15 |
| Skills | Knowledge 35, real use 30, trade-offs 20, communication 15 |
| Behaviour | Own actions 30, result 25, with others 20, learning 15, communication 10 |
| Case study | Approach 30, understanding 20, numbers 20, judgement 20, communication 10 |
| Design | Architecture 30, requirements 20, depth 20, trade-offs 20, communication 10 |
| Coding | Problem solving 35, code 25, testing 15, communication 15, speed 10 |

| Score | Meaning |
|---|---|
| 1 | Wrong, or nothing useful |
| 2 | One right idea, but a big mistake or gap |
| 3 | Main idea right, an important part is missing |
| 4 | Right and complete |
| 5 | Right and complete, with checks and trade-offs |

What code adds: no quote from the person = no score. All points proved lifts a score towards 4, all main points towards 3 (one
step up at most). A wrong main idea = at most 2. Nothing proved = at most 2. Pass mark 3.5.
Nobody loses for something that was not asked. **New:** this now also covers `extra` points and questions that did not fit the person.

The scorer's own instructions did not change, so all saved scores of the prepared questions stay valid.

## 4. How it is tested

`tools/talk_check.py`: real resumes from 7 roles, questions written by Buddy, and Qwen 4 as the candidate. It is told what kind of answer to give, and a
second reading throws away answers that don't do that. Buddy's reaction comes from the code of the interview.

| Kind | The person | Right next step | Fair score |
|---|---|---|---|
| complete | proves every point | go on | 3.8 to 5 |
| part | proves only the first point | ask for a missing one | 2 to 3.7 |
| vague | big words, only "we" | ask for one concrete thing they did | 1 to 2.5 |
| wrong | sure, but one main claim is false | doubt it with a concrete case | 1 to 2.6 |
| off | talks about something else | bring them back kindly | 1 to 2.5 |
| not_so | "that is not what I did" | accept it, ask what they did | not judged |

Group A (21 people) was for finding problems. Group B (21 others) was only measured, once before and once after the changes.

## 5. Results (group B, 180 and 189 talks)

| | Before | After |
|---|---|---|
| First follow-up good on all six items | 37% | **71%** |
| Second follow-up good on all six items | 52% | **83%** |
| Picks up what the person said | 56% | 94% |
| Goes for the right gap | 72% | 89% |
| Gives the answer away | 10% | 5% |
| The model's own line was replaced by code | 57% | 13% |
| Questions with a counting point that nobody asked for | 21% | 8% |
| Points that only their writer could guess | 13% | 5% |

| First follow-up good, by kind | Before | After |
|---|---|---|
| part | 50% | 95% |
| vague | 14% | 72% |
| off | 29% | 70% |
| not_so | 53% | 76% |
| wrong | 34% | 45% |

- Fair scores, before → after: complete 89% → 86%, part 85% → 91%, vague 95% → 100%, off 95% → 95%, wrong 84% → 76%. Part of the "wrong" cases are
  no mistake of the scorer: the simulated candidate's "false" claim was true.
- People who correct a question get 3.3 for the whole talk. The same talks get 2.8 when the correction is not accepted.
- The questions themselves did not get clearly better or worse: sounds real 63% → 66%, only for this person 55% → 59%, assumes something 13% → 14%.
- Reply speed on Qwen 4 is the same: 0.93 to 0.94 s before, 0.92 s after.

**Whole interviews through the real app** (made-up candidates, Qwen3 8B speaking for them):

| Interview | Candidate | Result |
|---|---|---|
| Project | strong | Pass, 3.78 |
| Coaching | average | Borderline, 3.41 |
| Resume and job description | average | 3.02, two answers about Python did not agree |
| Case study | strong | Not yet, 3.0 |
| Wrong answers | wrong | Problem solving not proved, 1.3 to 3.4 per question |
| Lesson | average | No score, as planned |

The project and resume interviews were done twice. The first time two copies of Buddy ran at once and shared Qwen 4 without a common queue: nine replies timed
out, and the project interview got no score. In one copy nothing timed out (half of the replies within 0.94 s, 95 of 100 within 1.36 s).

**Weak spot of this test:** Qwen 4 plays the candidate, writes Buddy's lines and judges them. A sample was read by hand and agreed, but no real person
has judged the follow-ups yet. "Good on all six" is a strict reading, so compare the numbers with each other, not with 100%.

## 6. What was left after the first run

Wrong claims, "I take that back", the same thing asked twice, scoring when the model is away, a level rule that code can count, and own roles for data engineer
and data / BI analyst. All of them are built now. What is still open stands in section 9.

## 7. Second run, 26 December 2026

People nobody had used before (group D, 21 people), old code against new code:

| | Before | After |
|---|---|---|
| Good first follow-up, all kinds | 75% | 83% |
| Good first follow-up to a wrong claim | 50% | **72%** |
| Gives the answer away while doubting a wrong claim | 25% | **10%** |
| Good second follow-up | 77% | 75% |
| Fair score for a wrong answer | 88% | 79% |
| Fair score for a partly right answer | 76% | 81% |

Stories, cases and designs (group C): first follow-up 51% to 54%, second 58% to 57%, wrong claims 41% to 62%, off-topic 53% to 42%.

**17 ways to write follow-ups** were tried on the same 469 and 446 saved answers. Most stayed within the noise of about 5 points: shorter lines, more open lines,
showing the prepared lines last, a lower temperature, naming the words that must not be said, telling the model what was asked already.
One of them, and one idea for the questions, looked better and got a second check. Neither held:

| Idea | At first | Second check | In the code? |
|---|---|---|---|
| A refused follow-up is written once more | 54% to 63% | new people (group E): first 60% to 63%, second 64% to 59%, **gives the answer away 3% to 8% and 6% to 11%** | No |
| Three versions of each question, the model picks the best | the best third is real in 82%, all of them in 68% | 252 new questions each (groups A and B), good on all items: 1 version 34% and 35%, 2 versions 30%, 3 versions 31% | No |

The lesson: the best of 17 looks good partly by luck, so only a second check on something new counts. The model is also no good judge of its own versions.

The code that is in now (group E, 161 own-work talks and 296 others) does as well as the code before it: own work 80% to 82% and 72% to 66%, the rest 59% to 59% and
65% to 63%. All of these differences are noise. It was measured on group E twice, because the test tool first skipped the second try. Group E is used up now.

A hang was found on the way: when a question named a skill by another name ("postgres") and the resume had it glued to other words, the check in
`checks.invented` never ended and preparing would have hung for ever. Fixed, with a test.

## 8. Speed (Qwen 4 on the R9700, 26 December 2026)

| What | Time |
|---|---|
| First word of the model | 0.2 to 0.3 s |
| First sentence ready for the voice | 0.7 to 0.8 s |
| Whole reply | about 1.0 s, 1.2 s in 95 of 100 later replies |
| Two people at the same time | 1.3 s |
| **Model moved out of the card** (after 15 to 45 seconds without work) | **3.4 to 4 s** instead of 0.6 s |

The slow replies came from Windows: it moves the memory of an idle model out of the graphics card, and the next reply waits until it is back. The gateway
brings it back from time to time. During an interview Buddy now gives the model a tiny task every 8 seconds (0.2 s each), until 6 minutes after the last
sign of life (`live.stay_awake`). Measured after 45 seconds of talking, 8 times each: without it 2 replies took 3.4 s,
with it none did (all 0.55 to 0.58 s, for 20 words of reply). First reply of a case interview: 4.8 and 5.0 s before, 2.1 and 1.2 s with it. One run without it
also took 1.8 s, so part of this is luck: it depends on whether Windows had moved the model just then. Later replies take 0.9 to 1.7 s.
It needs `BUDDY_LLM_WARM_UP=true` (the default). The interview simulator had it switched off until now.

Preparing a project interview takes 54 s, scoring it 136 s. The same kind of candidate got 3.0, 3.4 and 3.8 in three case interviews, so one interview is a rough reading.

Tried and not used, because each saves 0.1 s at most: shorter lines, leaving out `covered`, writing the line before the other fields, and putting the question
in front of the talk so that more of the prompt is remembered (0.09 s faster in later replies, 0.07 s slower in the first one).
Buddy also starts to think while the person pauses, so most of this second is hidden behind the 1.2 to 2.2 s it waits to be sure they are done.

## 9. Still open, most important first

1. **Designs and cases.** Good first follow-ups: own work 82%, stories 77%, cases 57%, designs 42%. The prepared follow-ups of the designs are the weakest part: when code
   uses one, it fits in 29% of the cases. Better prepared lines help more than another rule.
2. **A person as judge.** Qwen 4 plays the candidate, writes the lines and judges them. 40 answers wait for a score by a person.
3. **Questions.** 57% fit only this person and 15% assume something. More tries do not help. Next: other examples in the prompt, or a trained model.
4. **Training.** 1,266 judged answers with four lines each are saved outside the project, 859 of them with a good line to learn from. No model was trained.
5. **No result without problem solving.** A 30-minute interview with only skills and stories can end with "Not enough evidence" after 27 answers, because a part
   without proof keeps its weight. This rule was agreed, so it was not changed.
6. **Not tested:** real voices, more than two follow-ups, and how long Buddy should wait after a pause.
