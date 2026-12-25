# Rubrics and harness: questions, follow-ups, scores

**Rubric** = what "good" means. **Harness** = the code around the model that gives it the right input, checks what comes
back and measures it. The model proposes, code decides.

Changed and measured on 25 December 2026. "New" marks what that experiment changed.

## 1. Making a question

What Qwen 4 gets: the resume (first 5,000 characters), the job description, the level, the resume line the question is
about, the job that line belongs to, the difficulty, and what was already asked.

| Rule | Who checks it |
|---|---|
| About one real spot in the resume, and fits only this person | Model |
| Fits the level: junior = what they did, mid = choices, senior = decisions for others | Model |
| One question, at most 40 words | Code |
| No name, tool or number that is not in the resume or job description | Code |
| Nothing treated as a fact that the resume does not say ("when it fell behind") | Second reading by the model |
| Does not read the resume line back, does not start like the others | Code |
| Nothing about age, family, religion, health | Code |
| **New:** a job title in a list of skills ("Project Manager") is no skill | Code |

A refused question is written again, up to 3 times. After that a prepared question is used.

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
  takes two telling words, about knowledge one.
- **New:** when a line is refused, its first sentence stays ("So you filtered by region first.") and the prepared follow-up comes after it.
- **New:** no praise before a follow-up. "That's a solid approach" before a doubt tells people the wrong thing.
- **New:** the model has to fill in every field. When some could be left out, one line in twenty was only the word "about".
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

## 6. For the next run, most important first

1. **Wrong claims.** Only 45% good. In 21% Buddy gives the answer away while it doubts, and sometimes it repeats the false claim as a fact.
2. **A rule for "you're right, I take that back".** After a doubt people often change to the right answer. Nothing says yet how much that is worth.
3. **The same thing asked twice.** In the project interview "How did you land on 200 metres?" came as a follow-up and later again as its own question.
   Before a prepared question is asked, code should check whether it was already answered.
4. **Questions that assume something** (14%), and that fit only this person (59%). This run changed the points, not the questions.
5. **Scoring when the model is away for a moment.** After five time-outs Buddy stops asking the model for 30 seconds. Scoring does not wait for that:
   every question fails at once and the person has to ask for the report again.
6. **The scale.** People gave 5 for "complete", Buddy gives 4. It needs about 40 answers scored by a person before anything is changed.
7. **What was not tested in detail:** behaviour, case study, design and coding, interviews with a job description, more than two follow-ups, spoken answers,
   two people at the same time.
8. **The level.** The model's opinion about "right for a senior" is useless (about 10% "right" for every version), so it needs a rule that code can count.
9. **Own roles for data engineer and data / BI analyst.** They still run as "Other".
