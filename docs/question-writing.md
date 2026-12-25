# How Buddy gets realistic questions for each candidate

About 87% of the skill questions come from the checked question bank. The others, above all everything about your own resume, are
written by Qwen 4 while the interview is prepared. This page is about those.

## The rules

| Step | What happens | Where |
|---|---|---|
| 1. What Qwen 4 reads | The whole resume, the job description, the title, and what people at this level really do (junior: own tasks; mid: choices; senior: risk, saying no, getting people to agree) | `prepare._about`, `_SENIORITY` |
| 2. What it is asked for | One question that only fits this person: the interesting spot in the line, answerable from memory in two minutes, in spoken words | `prepare._WRITE` |
| 3. Where the work belongs | Each resume line comes with its job heading, so the work isn't moved to another employer | `inputs.job_of` |
| 4. Same line twice | The second question gets another side: how it was checked, who had to agree, what was left out | `prepare._SIDES` |
| 5. Hard checks in code | One question, no personal topics, no unknown name or number, right employer, no repeat | `checks.py` |
| 6. Read again | Qwen 4 lists what each question treats as a fact and whether the resume says it ("when the queue fell behind") | `prepare._hidden_claims` |
| 7. Habits | Reads the resume line back, "ten times the size" again, third question with the same first words. Refused twice, asked the third time | `prepare._habits` |
| 8. Refused | Written again with the reason, at most three tries. Then a prepared line | `prepare.write_questions` |

## The test

`python tools/realism_check.py --name <name>` writes 88 questions for nine made-up candidates (`tools/resume_samples.py`), from a career
changer to a senior data engineer. The bank is switched off, so this is the hardest case. `--blind a b` prints two runs mixed, to judge
them without knowing which is which.

| 25 December 2026, 88 questions each | Before | Now |
|---|--:|--:|
| Reads a resume line back | 30 | 0 |
| Third or later question with the same first words | 7 | 0 |
| Only fits this person (second reading by the model) | 47% | 57% to 61% |
| The person can answer it (same) | 88% | 93% |
| Assumes something (same) | 11% | 10% to 14% |

In a blind reading Claude preferred the first version of the new rules for all nine candidates. Claude also wrote the rules, so a person should repeat this.

## The same test with real people

166 real resumes for seven jobs lie on this PC, outside the project (`F:/Turing/Buddy test resumes/`, names and contacts removed). They hold
what made-up resumes don't: one long block without lines, bullets of all kinds, text that lost its spaces.

    python tools/realism_check.py --csv "F:/Turing/Buddy test resumes/all_roles.csv" --each 6

The first run showed four faults: a time was taken for work ("Your resume says: 5 years 9 months. What did you measure to get that
number?"), "how was that number measured" was asked without a number, a quote stopped inside a bracket, and a disagreement was treated as a
fact ("Who disagreed with that?"). All four have a rule and a test now (`tests/test_real_resumes.py`).

| Same 42 people, 25 December 2026, bank switched off | Before | Now |
|---|--:|--:|
| Prepared standard question instead of a written one | 48 of 395 | 17 of 397 |
| An interviewer would say it (second reading) | 68% | 75% |
| Only fits this person: all questions | 50% | 57% |
| Only fits this person: questions about their own projects | 68% | 78% |
| The person can answer it | 87% | 91% |
| Assumes something | 16% | 15% |

| Resumes where the code finds no work line (Qwen 4 still reads them) | Before | Now |
|---|--:|--:|
| The 166 | 25 | 16 |
| Another 1,340 | 23% | 16% |

## What this does not say

- The second reading is done by a model and is strict: of 12 questions it flagged as "assumes something", about two really did.
- Its opinion about the level ("too easy") was useless and is ignored. Whether the level fits has only been read by eye.
- Nobody has been interviewed with these questions yet.
