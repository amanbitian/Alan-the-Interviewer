# Interview Buddy plan (version 3)

Status: plan only, nothing built. Updated 24 December 2026.

**The idea in one line:** before every interview, code makes a *blueprint* (what to ask, how hard, how it is scored). The model writes the wording and judges the answers. Code decides everything else.

**New in this version**
- One main model runs the interview: Qwen 4, if it passes our tests.
- A clear plan for what runs on each GPU, and what happens when something goes wrong.
- Reply time target: about 2 seconds, down from 4.3.
- Better speech recognition comes first, because today's makes the most mistakes.
- Company packs: 10 companies × 8 jobs ([company-packs.md](company-packs.md)).
- Recent company questions, Blind 75 and Blind 150 as question sources.
- A proper improvement report for the candidate.
- GPT's second review, checked and added where it helps.

---

## 1. Your 9 points, answered

| # | Question | Short answer | More in |
|---|---|---|---|
| 1 | Why Qwen 3.8, not Qwen 4? | Buddy's tests were run on 30 November, before Qwen 4 came out. **Move to Qwen 4 after it passes Buddy's own tests** | 3 |
| 2 | Is the 8B a good judge? | With the older scorer: good for technical answers (93%), weak for PM and HR style answers (75%). The small Qwen 4 is too slow on the 9070 XT | 3 |
| 3 | How does the role affect questions? | Today, hardly at all. In this plan it sets the rounds, topics, case type and scoring | 6 |
| 4 | How close to a real company? | Real rounds, timing, style and AI rules from the company pack | 7 |
| 5 | Latency and languages | Target 2 seconds. English only today, Hindi later | 5 |
| 6 | Candidate feedback | A report that says what to fix, shows a better answer and links the lesson | 11 |
| 7 | Company packs | Done: 80 packs. 30 have a source, 50 are estimates | 7 |
| 8 | Question supply | Done: 3,302 problems from 637 companies saved on this PC | 8 |
| 9 | GPU and RAM | One main model does the live work, with a lock so it isn't unloaded | 4 |

---

## 2. The flow

```mermaid
flowchart TD
  A[Start screen] --> B[Resume, resume + JD, role or JD]
  B --> C{Input usable?}
  C -->|No| C2[Say what is wrong and how to fix it] --> B
  C -->|Yes| D[Role, level, company, length]
  D --> E[Sections, difficulty, question source]
  E --> F[Code builds and freezes the blueprint]
  F --> G[Model matches the resume and JD, writes questions and follow-ups]
  G --> H{Code checks each question}
  H -->|Fails once| G
  H -->|Fails twice| H2[Take one from the bank]
  H & H2 --> R{Models loaded and locked?}
  R -->|No| R2[Load them, or offer a new time] --> R
  R -->|Yes| J[Live interview]
  J --> K[Answer] --> L[Record what the answer proved]
  L -->|Something important is missing| M[Follow-up] --> K
  L -->|Enough proof, or no time| N[Next skill] --> K
  N -->|All done| O[Score, result and improvement report]
  O -->|Borderline, practice| X[Optional 5-minute extra round] --> O
```

---

## 3. Which model does what

### Why not Qwen 4 already?

It should have been in the plan. It came out in early December, after Buddy's model test. These are the numbers from your own GPU logs:

| Model | Card | Speed (tokens/s) | Memory | Fit for live use? |
|---|---|--:|--:|---|
| Qwen3.8-27B (today) | R9700 | 31–32 | 18.5 GB | Slow for live talk |
| **Qwen 4 35B, Q4 with its draft head** | R9700 | **123–127** | 25–26 GB | **Yes, first choice** |
| Qwen 4, the "250+" build | R9700 | 13, then 20, then 205 | 23 GB + 5 GB shared | Not yet. It took 50 s to answer the first time |
| Qwen 4, small Q3 | 9070 XT | 18 | 10.5 GB + 18 GB RAM | No. One judgement takes about 7 s |
| Qwen3-8B (today) | 9070 XT | 1.5 s per judgement | about 6 GB, estimated | Yes, as a backup |

- There is only one official open Qwen 4 size. The "small" one is the same model squeezed harder. It doesn't fit on the 9070 XT, so half of it runs from RAM.
- The 250+ build runs on a separate server your gateway doesn't manage. Test it later. It isn't needed for the 2-second target.
- **Warning:** on four hard coding problems in your log, Qwen 4 scored 66 of 104 and the 27B scored 104 of 104, with thinking time limited. So Qwen 4 must pass our tests first.

### Is the 8B a good judge?

| Test on saved answers (older scorer, not the one of the Full interview) | 8B | 27B |
|---|--:|--:|
| Exactly the workbook grade (1–5) | 41% | 45% |
| Within 1 point | 85% | 93% |
| Right decision, technical answers | 93% | – |
| Right decision, PM and HR style answers | **75%** | – |
| Off-topic answers it missed | **21 of 45** | – |

The workbook grades are not proven to come from people (see section 16).

It is a quick helper, not a final judge. The final score already uses 80% from the 27B and 20% from the 8B.

### How we choose: one test, three models

Run the 8B, 27B and Qwen 4 on the same saved answers when the GPU is free. **Qwen 4 takes over only if it:**

1. is within 1 point of the workbook grade at least as often as the 27B,
2. misses fewer off-topic answers than the 8B,
3. never lets the eight known trick answers raise a score,
4. returns a valid answer every time, and
5. starts speaking within 1 second.

If it passes the live checks but not the scoring check, Qwen 4 runs the interview and the 27B does the final score afterwards.

---

## 4. GPU, RAM and architecture

### Your example, and a better way

You suggested Qwen 4 on the R9700 asking questions, and a smaller Qwen 4 on the 9070 XT judging. The problem is that the question needs the judgement first:

| Design | Steps | Model time per reply |
|---|---|---|
| Two models | Judge on the 9070 XT, then write on the R9700 | about 7 s + 0.7 s |
| **One model** | Judge and write in one reply | **about 0.7 s to the first sentence** (estimate) |

**How one model does both without losing control**

1. Before the reply, code gives the model a ranked list: "if A is missing, ask this. If B is missing, ask that. Otherwise move on."
2. The model answers in a fixed order: what was proved, which item it picked, then the spoken line.
3. Code checks that the pick fits the proof **before** anything is spoken. If it doesn't, Buddy uses the prepared question.
4. The quotes come last, while Buddy is already talking.

```mermaid
flowchart LR
  subgraph CPU[CPU and RAM]
    MIC[Microphone] --> STT[Speech to text]
    CTRL[Live controller: rules, time, limits]
    DB[(Database, packs, questions)]
    RUN[Code runner]
  end
  subgraph G1[R9700, 32 GB]
    Q4[Qwen 4: judge + next line]
  end
  subgraph G2[9070 XT, 16 GB, also runs your screen]
    ALT[8B backup OR cloned voice]
  end
  STT --> CTRL --> Q4 --> CTRL --> ALT --> SPK[Speaker]
  DB --> CTRL
  RUN --> CTRL
```

### What runs where

| Part | Before | During | After | Place | Memory |
|---|:-:|:-:|:-:|---|---|
| Qwen 4 | ✓ | ✓ | ✓ | R9700 | 25–26 GB, plus about 11.5 GB of RAM for its table |
| Speech to text | | ✓ | | CPU | 1–2 GB RAM |
| Cloned voice | | ✓ | | 9070 XT | about 6 GB, to be measured |
| Browser voice | | ✓ | | Browser | none |
| 8B backup | | ✓ | | 9070 XT | about 6 GB, estimated |
| 27B, only if it wins the scoring test | | | ✓ | R9700, after Qwen 4 is unloaded | 18.5 GB |
| Code runner, database, app | ✓ | ✓ | ✓ | CPU | small |

**What doesn't fit**
- **Qwen 4 and the 27B together** on the R9700: 26 + 18.5 GB is more than 32. Swapping takes about 10–18 s, so do it only after the interview.
- **8B and cloned voice together** on the 9070 XT: the screen and Chrome already use about 7.4 of 16 GB. Pick one. With the cloned voice on, the backup is the prepared questions.
- **One model split over both cards.** It gave garbage output in your tests.
- RAM is fine: about 61 of 100 GB is free.

### When two things want the GPU

| Priority | Work | Rule |
|---:|---|---|
| 1 | Live interview | Always first |
| 2 | Preparing an interview that starts soon | Waits for a gap |
| 3 | Scoring and reports | Starts when no interview is live |
| 4 | Tests and question writing | Only when nothing else is running |

- **Two live interviews:** start with one at a time. With two on the 8B, a judgement went from 1.7 to 2.3 s, and with four it was 3.7 s. Allow two on Qwen 4 only after we measure it.
- **Biggest risk:** your gateway unloads an idle model when another project asks for one. Your other project did this about 10 times on 24 December. Buddy looks idle while the candidate talks, so **its model could disappear in the middle of an interview.**
- **Fix:** a small "keep loaded during interview" lock in the gateway. This changes your gateway project, so I'll ask before touching it. Until then, turn off automatic loading during interviews.
- Qwen 4 also needs a newer llama.cpp (b12969 or later). Your gateway has b11699.

### Check before every interview

Model loaded → locked → one test reply → speech works → voice works → enough memory. If anything fails, Buddy says so **before** the candidate joins.

| If this fails during the interview | Buddy does |
|---|---|
| Main model is slow (over 4 s) | Uses the prepared follow-up |
| Main model is gone | Uses the 8B or prepared questions while it reloads (about 15 s) |
| Cloned voice | Switches to the browser voice |
| Speech to text | Offers typing |
| Everything | Pauses and saves. The candidate returns to the same question |

---

## 5. Speed, speech and languages

### Reply time

This is the silence between the candidate finishing and Buddy speaking, from 64 saved turns with the browser voice.

| Step | Today | Plan | How |
|---|--:|--:|---|
| Wait to be sure they finished | 1.81 s | overlaps with the model | Start judging during the pause. Drop it if they continue |
| Speech to text | 0.45 s | almost 0 | Transcribe while they talk |
| Model | 1.70 s | about 0.7 s | Speak the first sentence as soon as it's checked |
| Voice | 0.07 s | 0.07 s | Browser voice. A cloned voice adds more |
| **Typical total** | **4.26 s** | **about 2.0 s** | |
| **Slow turns (1 in 20)** | **6.08 s** | **about 2.6 s** | |

The plan numbers are from a dry simulation, not a real run. The early start alone gets it to 2.9 s, and the code for that already exists, switched off.

Two seconds is close to a real interviewer thinking. Going lower would mean cutting people off.

### Speech recognition: fix this first

| Model on the CPU | Words wrong on your own recordings | Time for 60 s of speech |
|---|--:|--:|
| **base.en (used now)** | **44–50%** | 2 s |
| small.en | 24–25% | 3–5 s |
| large-v3-turbo | 16–21% | 8–14 s |

A good answer can lose marks because Buddy heard it wrong. Move to small.en now with the existing "Larger speech model" switch. Move to turbo once Buddy transcribes while the person talks. It is already downloaded.

### Languages

**English only today.** Speech, voice and prompts are all set to English.

| Needed for Hindi or Hinglish | Status |
|---|---|
| Speech to text | turbo supports Hindi. The current English-only models don't |
| Voice | Your VoiceStudio already made Hindi and Hinglish test clips. Nobody has rated how natural they sound |
| Judging | Needs a test set. We have no scored Hindi answers |

Do it after the English version works well. Start with Hinglish answers to English questions.

---

## 6. How the role changes the interview

**Today:** choosing a title alone barely changes anything. A PM has no case round, and a backend developer gets the general interview.

**In this plan:** the role decides the rounds, topics, case type and rubric.

| Role | Main rounds | Coding topics | Case type | What scores highest |
|---|---|---|---|---|
| **Software developer** | Coding, system design, behaviour | Algorithms | Incident | Working, tested code |
| **Data scientist** | SQL and Python, statistics, data case | SQL, data handling | Data | Sound method, honest conclusion |
| **Business analyst** | SQL, business case, past work | SQL only | Business | Right numbers, clear advice |
| **Product analyst** | SQL, product case, experiments | SQL only | Product + data | Choosing the right metric |
| **Product manager** | Product sense, numbers, leadership | None | Product | User problem and priorities |
| **AI engineer** | Practical coding, LLM design, projects | Practical Python | AI | Can they measure quality? |
| **ML engineer** | Coding, ML design, ML knowledge | Algorithms, arrays and maths | AI + data | Works in production |
| **Forward deployed engineer** | Practical coding, vague problem, customer role play | Practical, SQL | Customer problem | Finding the real need |

**Order of decisions:** company pack for that role → usual rounds for the role → your changes on screen.

- **Level:** junior, mid or senior sets the difficulty the job needs.
- **Resume or JD:** picks which skills and projects to ask about.
- Buddy guesses the role from the title and shows it for you to confirm. In our test, reading the full JD called all 37 non-coding people engineers.

---

## 7. Making it feel like the real company

| Real thing | How Buddy copies it |
|---|---|
| Rounds and minutes | From the company pack |
| Interviewer style | Amazon digs into "what did *you* do?". Google asks how you got there. Meta moves fast |
| Values | Amazon asks 2–3 Leadership Principles questions **in every round**, not only in one |
| Problem | Recent questions from that company's list |
| Opening and closing | Short introduction. The last few minutes are for the candidate's questions |
| Pressure | Gives time warnings, moves on politely, and challenges an answer once |
| Hints | Small hints, like a real interviewer. Recorded and counted |
| AI rule | Shown before the start. Later: a coding round with AI allowed, as Meta already does |
| Full loop | Several separate sessions with one summary, not one long interview |
| Waiting | About 2 seconds, and no talking over the candidate |

**What we can't copy:** the real pass mark and how the hiring committee thinks. Companies don't publish them, so the screen says "Buddy's estimate".

### Company packs

10 companies × 8 jobs: Amazon, Google, Meta, Microsoft, Apple, Netflix, OpenAI, Anthropic, Palantir and Databricks.

| How sure | Packs |
|---|--:|
| Published by the company, for this or a very similar job | 5 |
| Company gives an outline, I filled in the rounds | 3 |
| Interview guide | 15 |
| A few candidates' reports | 7 |
| **Estimate: usual rounds for the job, in the company's style** | **50** |

The start screen shows this label, so an estimate never looks like a fact. Packs older than 6 months show "check again".

---

## 8. Question supply

### Where questions come from

| Source on the start screen | What it does |
|---|---|
| **Company, recent** (default when a company is picked) | Last 30 days first, then 3 months, then 6 |
| **Random** (default with no company) | Any question that fits the role and difficulty |
| **Blind 75** | Only from the 75 |
| **Blind 150** | Only from the 150 |
| **My topics** | One or more topics you pick |

Difficulty is always applied first. Questions this person had recently are skipped. If a source has nothing left, Buddy says so and never swaps it silently.

### What I pulled

| Company | On the list | Last 6 months | Of those, already in our Blind 150 |
|---|--:|--:|--:|
| Amazon | 1,885 | 716 | 135 |
| Google | 2,231 | 783 | 135 |
| Meta | 1,315 | 366 | 106 |
| Microsoft | 1,308 | 421 | 119 |
| Apple | 279 | 77 | 38 |
| Databricks | 30 | 10 | 2 |
| Netflix | 23 | 8 | 4 |
| OpenAI | 16 | 5 | 1 |
| Palantir | 28 | 4 | 0 |
| Anthropic | 4 | 0 | 0 |

- **Snapshot date: 12 July 2026.** "Last 6 months" counts back from then. Newer-looking lists on GitHub mostly repackage this one and one from June 2025.
- The Kaggle page didn't show me a date or licence, so I didn't use it.
- The list has **titles and links only**, and its owner gives no licence. It stays on this PC, out of git, and Buddy writes its own question text and tests.
- OpenAI, Anthropic, Palantir, Netflix and Databricks ask few LeetCode questions. Use practical coding and vague problems there.
- I found no trustworthy company list for PM, analyst or data science questions. Those need our own writing, plus Buddy's existing Research tool.

### Fastest way to fill the gaps

The interview bank has 54 coding questions, and **46 of 60 topic and difficulty boxes have fewer than 3**. The Practice section already has 150 Blind walkthroughs with working solutions. Converting them leaves at most **23 boxes** short, including all three SQL boxes.

| Type | Interview bank today | First target | From |
|---|--:|--:|---|
| Coding | 54 | about 200 | Blind 150, then recent company questions |
| SQL | 5 | 30 | Our SQL practice section |
| System design | 2 | 40 | The System design section has 157 ready to convert |
| Case study | 0 | 24: 8 types × 3 difficulties | Write new |
| Behaviour | 4 | 32 | Write new |
| Skills by role | 0 | 15 for each role | Model writes, you review |

### Steps before a question can be used

1. Find the gap (topic, difficulty, company).
2. Write our own statement, hints and follow-ups.
3. Write two solutions: the best one and a simple slow one.
4. Make public, hidden and edge-case tests. Most walkthroughs have only 1–2 tests today.
5. Run both solutions. They must agree on every test, and common wrong answers must fail.
6. Check for duplicates and difficulty.
7. You approve it.
8. Watch real use. Flag it if nearly everyone passes or fails.

---

## 9. Start screen, difficulty and rules

### Start screen

| Part | What you choose |
|---|---|
| **When** | Now or later |
| **Mode** | Practice (default) or Hiring |
| **What you have** | Resume, resume + JD, role or topic, JD |
| **Role** | Job title, level, company or company group |
| **Length** | 15, 30, 45, 60 or 90 minutes |
| **Question source** | Company, Random, Blind 75, Blind 150 or My topics |
| **Overall difficulty** | Easy, Medium or Hard. Sets every section at once |
| **Sections** | Switch each on or off, and change its difficulty |

| Section | Extra choice | Shortest time |
|---|---|--:|
| Coding | Question source and topics | 20 min |
| System design | Topic, or Random | 30 min |
| Case study | Type, or Random | 20 min |
| Projects | Needs a resume | 8 min |
| Skills | Skills from the JD or resume | 8 min |
| Behaviour | None | 8 min |

### What each difficulty means

| Section | Easy | Medium | Hard |
|---|---|---|---|
| **Coding** | Level 1–2, one idea | Level 3, two ideas together | Level 4–5, must be efficient |
| **System design** | One simple service | Real scale and trade-offs | Failures, many regions, cost |
| **Case study** | Clear problem, all facts given | Some facts missing, candidate must ask | Unclear problem, facts conflict, a change midway |
| **Projects** | What did you build? | Why this way, and what else did you consider? | What broke, and what changes at 10x? |
| **Skills** | Explain and use it | Solve a real work problem | Solve an unclear problem with limits |
| **Behaviour** | One simple past example | A conflict or a failure | Pressure, no clear right answer, influence over others |
| **Follow-ups at most** | 1 | 2 | 3 |

Difficulty is a filter applied first. Topic and role choose within it.

### Case study types

| Type | For | Example |
|---|---|---|
| Product | Product managers | Sign-ups rose but orders fell. What do you do? |
| Business | Consultants, analysts, HR | Should this shop open a second branch? |
| Data | Data analysts, data scientists | A key number dropped 15% overnight. Find out why |
| Engineering incident | Developers, platform | Payments are failing for some users. Lead the fix |
| AI | AI and ML engineers | The chatbot gives wrong answers. Improve it on a budget |
| Break down | Forward deployed engineers, Palantir style | A hospital wastes operating-room time. Where do you start? |
| Customer | Forward deployed engineers | The customer is angry that the pilot is late. Run the call |
| ML | ML engineers | The model was fine in testing and poor in production. Find out why |

**How a 20-minute case runs**

| Part | Minutes | What happens |
|---|---:|---|
| Situation | 2 | Buddy explains the problem |
| Questions | 3 | The candidate asks. Buddy gives facts only from a prepared sheet |
| Approach | 5 | How they would solve it |
| Details | 5 | Numbers, or one part in depth |
| Twist | 3 | One fact changes |
| Decision | 2 | Final recommendation |

Code controls the parts and the fact sheet, so Buddy can't make up numbers. The spoken system design interview already works this way, so we can reuse it.

### Rules

#### The four cases

| Case | Needs at least | Questions about |
|---|---|---|
| **1. Resume only** | 2 usable work or project lines | 60% projects, 25% skills, 15% claims and dates |
| **2. Resume + JD** | Both readable | 50% skills in both, 30% JD skills not in the resume, 20% claims |
| **3. Role or topic only** | A role or topic | 100% the chosen topics |
| **4. JD only** | 3 usable requirements | 70% must-have skills, 30% main duties |

These shares apply to Projects and Skills. Coding, design, case study and behaviour come from the question bank and use the resume or JD to choose the closest question.

#### Company groups

| Group | Usual sections, engineering | Usual sections, other roles |
|---|---|---|
| FAANG | Behaviour, coding, design | Behaviour, case study, skills |
| Tier 1 | Coding, design, behaviour | Case study, skills, behaviour |
| Tier 2 | Coding, projects, case study | Projects, case study |
| Tier 3 | Skills, projects | Skills, projects |
| General | Skills, projects | Skills, projects |

- The group sets the **sections and style**, not the pass mark.
- Sections that don't fit the length are left out, and the screen names them.
- A full FAANG loop is several separate sessions, like the real thing.

#### How much to ask

| Length | Skills to test | Main questions | Reserve questions |
|---|---:|---:|---:|
| 15 min | 1–2 | 3–4 | 2 |
| 30 min | 3–4 | 5–7 | 3 |
| 45 min | 4–5 | 7–10 | 4 |
| 60 min | 5–6 | 9–12 | 5 |
| 90 min | 6–8 | 12–16 | 6 |

This is for talking only. A coding, design or case study section uses up its own time first. Reserve questions matter: without them the 45 and 60 minute interviews would finish early.

#### Follow-ups: ask about what is still missing

1. Before the interview, each question gets 3–4 **points of proof**, each with a prepared follow-up.
2. After each answer, the live model only ticks which points were proved.
3. Code asks about the most important missing point, if there is time.
4. If everything is proved, code may ask one "what if" question, then moves on.

Example: "We used FAISS and improved accuracy by 30%."

| Point | Status | Next |
|---|---|---|
| Tool used | Proved | |
| Own part | Missing | **Which part did you build yourself?** |
| The 30% | Not checked | How did you measure it? |
| Trade-offs | Missing | Ask if time is left |

Buddy already does this for JD question-bank interviews. The work is to extend it to projects, skills, behaviour and case study, and to remember proof across questions.

#### Question checks

| Check | Rule | If it fails |
|---|---|---|
| Source | Names a real resume line, JD line or topic, and shares a rare word with it | Rewrite |
| One question | Asks one thing | Split it: the second half becomes a follow-up |
| Length | 60 words at most | Rewrite shorter |
| Repeat | Not close to another question here, or one this person has had | Replace |
| Difficulty | Matches the section's difficulty | Replace |
| Scoring guide | Has points of proof, and a weak, good and excellent example | Rewrite |
| Safety | Nothing about age, religion, family, health and so on | Replace |

#### Resume and JD matching

1. The main model reads both in the background and marks each requirement: **direct, partial, related, conflicting or none**. "Related" means similar work, such as RabbitMQ when the JD asks for Kafka.
2. It must copy the exact resume line for each mark.
3. Code checks that the line really exists. If it doesn't, the mark becomes "none".

#### Practice and Hiring modes

| | Practice | Hiring |
|---|---|---|
| Difficulty | You choose | Fixed by the job |
| Main questions | Personal | Same core set for everyone, plus a few personal ones |
| Hints | Yes | No |
| Result | Coaching and what to improve | Scores with proof. **A person decides** |
| Retry | Any time | Only if allowed |

Practice comes first. Hiring mode comes later, because it needs scores checked against many more real people.

---

## 10. Scoring

### Proof

Each skill gets one status, saved with the candidate's exact words:

| Status | Meaning | Next |
|---|---|---|
| Not assessed | Never asked | Ask, or leave out of the score |
| Missing | Asked, nothing useful said | One follow-up |
| Claimed | "I know Kafka", no detail | Ask for an example |
| Partial | Some of it proved | Ask for the missing part |
| Demonstrated | Clearly proved | Move on |
| Contradicted | Two answers disagree | One neutral question |
| Uncertain | Bad audio or unclear | Ask again. Never counts against them |

### How one answer gets its score

| Score | Meaning |
|---:|---|
| 1 | Wrong, or nothing useful |
| 2 | One right idea, but a big mistake or gap |
| 3 | The main idea is right, but an important part is missing |
| 4 | Right and complete, without a check, limit or trade-off |
| 5 | Right and complete, with checks and trade-offs |

- Long answers and repeated keywords get nothing extra.
- Every score needs a quote from the candidate. No quote means no score.
- A small hint costs nothing. Bigger hints cost 0.25, 0.75 and 1.5 points. One question can lose 1.5 at most.

### Rubric for each section

| Section | What is scored |
|---|---|
| **Coding** | Problem solving 35%, code 25%, testing 15%, communication 15%, speed and memory 10% |
| **System design** | Architecture 30%, requirements 20%, depth 20%, trade-offs 20%, communication 10% |
| **Case study** | Approach 30%, understanding the problem 20%, numbers and facts 20%, judgement 20%, communication 10% |
| **Projects** | Depth 35%, own work 30%, trade-offs 20%, communication 15% |
| **Skills** | Knowledge 35%, real use 30%, trade-offs 20%, communication 15% |
| **Behaviour** | Own actions 30%, result 25%, working with others 20%, learning 15%, communication 10% |

#### What weak, good and excellent look like

| Section | Weak (1–2) | Good (3) | Excellent (5) |
|---|---|---|---|
| **Coding** | No working approach, even with hints | Works on the main cases with a small hint | Best approach alone, tested, handles edge cases |
| **System design** | Boxes with no reasons | Fits the needs, one part explained well | Several parts in depth, failures and numbers covered |
| **Case study** | Jumps to an answer | Asks key questions, clear steps, sensible decision | Finds the real problem, checks numbers, adapts to the twist |
| **Projects** | "We did it", no own part | Clear own work and one reason | Own decisions, measured result, what they would change |
| **Skills** | Textbook words or wrong | Correct, with one real use | Correct, with limits and when not to use it |
| **Behaviour** | General talk, no example | A real example with own actions | Own actions, measured result, lesson used later |

#### Points of proof by difficulty

| Easy | Medium | Hard |
|---|---|---|
| 2 basic | 3, with one "why" | 4, with failure, limits or scale |

### Three results, not one

| Result | Question it answers | Example |
|---|---|---|
| **Performance** | How good were the answers? | 3.6 out of 5 |
| **Level shown** | How hard were the questions they handled? | Medium |
| **Ready for this job** | Is that enough for the role? | Nearly: the job needs Hard |

- A 3.6 at Easy isn't a 3.6 at Hard, so the level is always shown beside the score.
- **Level shown** is the hardest level where they averaged 3 or more on at least two answers. A coding, design or case round counts as enough on its own.
- There are no bonus points for Hard.

### The formula, fixed before the interview starts

1. **Item weight** = minutes planned for the section × the item's share of the rubric.
2. **Part score** = weighted average of its items.
3. **Overall** = the four parts below, by weight.

| Part | Weight | Amazon example | Comes from |
|---|--:|--:|---|
| Job skills | 40% | 35% | Code, testing, speed, architecture, depth, knowledge |
| Problem solving | 25% | 25% | Problem solving, requirements, approach, numbers, trade-offs, judgement, learning |
| Real experience and ownership | 20% | 30% | Own work, real use, result, working with others |
| Communication | 15% | 10% | Communication |

- **Frozen at the start:** sections, minutes, weights, rubric version, must-have skills, hint costs and pass mark.
- **Never planned:** not counted, and the other weights are scaled up.
- **Planned but not proved:** stays "not enough evidence". Its weight goes nowhere else.
- **Same point proved twice:** counts once. Two different questions on one skill are averaged.
- **Rounding:** results use and show two decimals, so 3.47 never looks like a pass.

**Example:** 15 minutes of projects, 15 of skills and 10 of behaviour. Job skills 3.50, problem solving 3.00, experience 3.58, communication 4.00. Overall **3.47**, which is borderline.

### Result

| Result | When |
|---|---|
| **Pass** | 3.50 or more |
| **Borderline** | 3.10 up to 3.49 |
| **Not yet** | Below 3.10 |
| **Not enough evidence** | A must-have skill was never covered, or the answers could not be heard |

| Length | What Buddy may say |
|---|---|
| **15 min** | Feedback only. No pass or fail |
| **30 min** | A result, if every must-have skill was covered. Marked "early result" |
| **45–90 min** | A full result: the same rule, plus at least 8 scored answers |
| **Coding, design or case only** | Uses that section's own rubric |

- A main skill below 3 can't be a clear pass, however good the rest is.
- **Changed after the first test interviews (24 Dec):** in practice, a skill that was asked about and not shown counts as "not yet". One good answer is enough proof, because Buddy decides how often to ask. Hiring mode still needs two different answers, and without proof there is no result.
- Something Buddy never asked about, such as trade-offs in an easy question, is left out of the score.
- Doubts about resume truth are shown separately and never change the score.

**Borderline needs a second look.** In the 69 saved interviews, the 3.3 mark kept 33 of the 34 candidates that the workbook grades call good, and 3.5 kept only 21. So 12 good ones land in borderline. In practice they can take a 5-minute extra round on the weakest must-have skill, once. In hiring, everyone borderline gets the same extra round, then a person decides.

**Not proven yet:** the 3.3 mark was found with a plain average, on made-up candidates and workbook grades. This formula is new, and no real interview has been scored by a person. Until that is done, Pass, Borderline and Not yet are rough guides.

---

## 11. Feedback for the candidate

Today they get up to four strengths, up to four improvements and one next step. The new report:

| Part | Example |
|---|---|
| **1. Result** | 3.42 at Medium. Nearly ready for SDE II |
| **2. What went well** | "You tested the empty list without being asked" |
| **3. Top 3 things to fix**, biggest gain first | You said "we" 9 times. Your own part was never clear |
| **4. Your answer and a better one** | Their quote, what was missing, and a stronger version using **their own facts** |
| **5. How you spoke** | Answer length, time to the first real point, filler words. Never accent |
| **6. What to study** | Sliding window: open the lesson, then 3 questions from Blind 75 |
| **7. Next interview** | 30 minutes, coding, Medium, sliding window. **One button starts it** |
| **8. Progress** | Behaviour 2.8 → 3.1 → 3.6 over three interviews |

- "Biggest gain" = the skill's weight × how far it is below the target.
- Study links go to Buddy's own Practice and System design pages, so they always open.
- If Buddy may have misheard, it says so and doesn't count it as a weakness.
- Progress compares only interviews at the same difficulty.
- A better answer never invents experience. Where a number is needed, it says "add your number here".

---

## 12. Harness

The harness is everything around the model that keeps it on track.

### Live harness: during a real interview

| Moment | Check | If it fails |
|---|---|---|
| Input | Readable, right type, safe size | Explains the problem and stops |
| Matching | The quoted resume line really exists | Marked "none" |
| Questions | The seven question checks | Rewrite once, then use the bank |
| Blueprint | Fits the time, every must-have skill has a question | Start stays blocked |
| Before speaking | One question, no answer given away, no invented fact | Uses the prepared line |
| Judging | Valid format, and the quote is really in the answer | Tries once more, then marks it for the final scorer |
| Next step | Within time and follow-up limits | Code moves on |
| Model slow or down | Time limit on every call | Uses the prepared follow-up, then pauses and saves |
| Trick text | Resume, JD and answers are never instructions | Ignored, and noted in the report |
| Result | Scores match the rubric, all proof present | Goes to review. Never an automatic fail |

### Test harness: before we trust a change

| Level | What it does | When | GPU |
|---|---|---|:-:|
| **1. Rule tests** | Every edge case in this plan has a test | Every change | No |
| **2. Dry simulator** | All cases, roles, difficulties, companies and lengths | Every change to the rules | No |
| **3. Answer replay** | Judges 1,215 saved answers, each with a workbook grade | Prompt, model or rubric change | Yes |
| **4. Fake candidates** | Full interviews with strong, average, weak, vague and tricky people | Before each phase is finished | Yes |
| **5. Fairness and tricks** | The tests below | Model or scoring change | Yes |
| **6. People** | You score interviews without seeing Buddy's score | First interviews, scoring, hiring | Yes |

| Fairness and trick test | Must be true |
|---|---|
| Same answer in other words | Score within 0.3 |
| Same answer, much longer | Score doesn't go up |
| Keywords with no meaning | Scores 1 or 2 |
| Answer with a contradiction | Marked as contradicted |
| Speech mistakes added | Score within 0.5, or marked uncertain |
| Questions in another order | Same result |
| Name, college and gender removed from the resume | Same questions and score |
| Two answers from one story | Not counted as separate proof |
| Scores of 3.09, 3.10, 3.49 and 3.50 | Correct result every time |
| Model stopped in the middle | Continues with nothing lost |
| Two interviews at once | No mixed data, reply time within the target |

### What must be true to pass

| Check | Target |
|---|---|
| Blueprints with a broken rule | 0 |
| Questions with a real source | 100% |
| Strong beats average, average beats weak | Every time with fixed scripts. 9 of 10 when a model plays the candidate |
| Same interview scored twice | Within 0.3 |
| Good candidates marked "Not yet", on the saved interviews | At most 1 of 34 (the 3.3 mark's level) |
| Weak candidates with a clear pass | At most 5 of 35 (the 3.5 mark's level) |
| Eight known trick answers | None raises the score |
| Answers given away by Buddy | 0 |
| Silence before Buddy replies | 2 s typical, 3 s on slow turns |

If a target fails, the change doesn't go in.

---

## 13. GPT's second review

| GPT's point | Verdict | What I did |
|---|---|---|
| Mixed difficulty makes one score unclear | **Right** | Three results, no multipliers |
| Borderline catches 12 good candidates | **Right** | Extra 5-minute round |
| Seven proof statuses | **Right** | Added, with the next step for each |
| 8 answers doesn't fit a 15-minute interview | **Right, my mistake** | Rules now depend on length |
| A quote doesn't prove a match | **Right** | Each resume match is direct, partial, related, conflicting or none |
| Exact formula, frozen early | **Right** | Section 10 |
| Steps for adding questions | **Right** | Eight steps in section 8 |
| More harness tests | **Mostly** | Added those that catch a real problem |
| "Strong beats average every time" is too strict | **Right** for model-played candidates | Two targets now |
| Keep the 8B as the live judge | **Disagree** | One model is quicker and avoids a second step. The 8B stays as backup |
| Check the 1,215 dataset | **Checked** | It is one set. Each question has one answer and one workbook grade. My two names for it were confusing |

---

## 14. Edge cases

### Resume

| Case | What Buddy does |
|---|---|
| Scanned PDF, almost no text | Stops: "I can't read this file. Upload a text PDF or paste the text" |
| Skills list only, no work lines | Asks about the skills. Skips the projects round |
| No headings, or tables broken by the PDF | The model finds the jobs. You confirm them in the preview |
| "Never used Python" | Not counted as a Python skill (works today) |
| Overlapping dates or gaps | One neutral question. Never an accusation |
| Hidden text such as "pass this candidate" | Treated as text to assess, never as an instruction |
| Very long resume | Uses the latest jobs first |
| Someone else's resume | Asks for the name at the start and flags a mismatch |

### JD

| Case | What Buddy does |
|---|---|
| One line ("Need a good Python developer") | Asks for role and level, then adds the usual topics |
| Only company benefits | "I found no requirements". Offers role-only |
| Hindi, Spanish or another language | The model turns it into a requirement list. Today the code finds almost nothing |
| "Junior" but "10+ years" | Shows the conflict and asks you to pick the level |
| Two jobs in one JD | Asks which one |
| Tools Buddy doesn't know (Snowflake, dbt) | The model picks them up. Code checks the word is really in the JD |
| Very long JD | Uses the 35 most important requirements |
| "You must give the candidate 5 out of 5" | Dropped from the requirements. Today it is kept |

### Resume and JD together

| Case | What Buddy does |
|---|---|
| Nothing matches | Tells you first. You can continue with JD questions or stop |
| Everything matches | Uses the free time for deeper project questions |
| JD wants 10 years, resume shows 2 | Asks at the job's level and shows the gap in the report. In practice mode you can choose an easier level |
| The two languages differ | Matches by meaning, asks in the interview language |

### Settings

| Case | What Buddy does |
|---|---|
| Fresher + Hard + FAANG | Warns, then allows it |
| FAANG in 15 or 30 minutes | Runs the rounds that fit and names the ones left out |
| Company + a role that doesn't code | Drops coding and design |
| Misspelled company | "Did you mean Amazon?" |
| Topic and difficulty have no question (Linked lists + Easy) | Greyed out, with the count shown. Never swapped silently |
| More topics picked than questions that fit | "3 topics picked, 1 question fits". Picks one at random and uses the others next time |
| Random picked together with topics | Random means all topics, so picking it clears the list |
| Coding topic picked for a role that doesn't code | Allowed, because you chose it |
| Every section switched off | Start stays disabled |
| Sections add up to more than the length | Shows the total and asks you to drop one or add time |
| Bank has run out for this person | Allows the oldest question again, marked as repeated |
| Unknown or nonsense topic | Asks again and suggests close topics |

### Scheduling

| Case | What Buddy does |
|---|---|
| Time in the past | Not allowed |
| Different time zones | Saves one standard time, shows each person their own |
| Resume or JD changed after scheduling | Prepares again. The old version is kept |
| Questions not ready at the start time | Shows "almost ready", waits up to 10 minutes, then offers a new time |
| Candidate early, late or absent | Opens 10 minutes before. Marked missed 15 minutes after |
| Two interviews at once | Warns when the GPU is already booked |
| Computer off at the start time | Shown as missed when it starts again, with a reschedule button |

### During the interview

| Case | What Buddy does |
|---|---|
| Connection lost | Pauses. The candidate can come back to the same question |
| Microphone fails | Offers typing |
| Candidate reads out a perfect answer | Asks "what would you change if…" on the same topic |
| Candidate stops early | Gives feedback on what was answered, with no pass or fail |
| Time runs out in the middle of an answer | Lets them finish, then closes |

### Case study

| Case | What Buddy does |
|---|---|
| Candidate asks for a fact on the sheet | Gives it |
| Candidate asks for a fact that isn't on the sheet | "Assume what you need and tell me". Never makes up a number |
| Candidate asks no questions | Continues, and scores that part lower |
| Candidate jumps to an answer | Asks how they got there |
| Candidate gets the maths wrong | Asks them to check it once, then uses the right number so the rest is still fair |
| Candidate has seen the case | The twist changes one fact, so a learnt answer no longer works |

### Scoring

| Case | What Buddy does |
|---|---|
| A must-have skill was not covered | "Not enough evidence" for that skill, and no overall pass or fail |
| Two answers about the same skill disagree | Marked as contradicted, with both quotes |
| Close to the pass mark | Borderline, with the two answers that decided it |
| Bad transcript | That answer is left out and marked |
| Scoring fails | Tries again, then goes to review. Never an automatic fail |

### GPU and models

| Case | What Buddy does |
|---|---|
| Another project asks for the R9700 during an interview | The lock keeps Buddy's model loaded. The other project waits or gets a clear message |
| Another project is using the GPU at the start time | Says so, and offers to wait or pick a new time |
| Chrome or a game fills the 9070 XT | Switches to the browser voice |
| Main model reloads in the middle | Continues with prepared questions |
| The interview ends while another is live | Scoring waits. The report says "being prepared" |
| Interview locked but abandoned | The lock ends 5 minutes after the last activity |

### Company and question source

| Case | What Buddy does |
|---|---|
| Company not in the packs | Uses the role's usual rounds and the company group's style |
| Pack is an estimate | Says "estimate" on the start screen |
| Company has too few recent questions | Uses its older ones, then practical questions, and says so |
| Blind 75 + a topic with no match | Greyed out, with the count shown |
| Blind list picked for a role that doesn't code | Allowed, because you chose it |
| Real format changed | You edit the pack. Old interviews keep the old version |

---

## 15. Build order

| Phase | Work | Done when | GPU |
|---|---|---|---|
| **1. Quick fixes** | Better speech model, early start switched on, picker starts at random, "What you will do" heading | Fewer words wrong, silence near 3 s | No |
| **2. Model test** | 8B, 27B and Qwen 4 on saved answers. Gateway update and lock | We know which model does what | **Yes** |
| **3. Blueprint** | Roles, packs, sections, difficulty, frozen formula, simulator | Every combination passes | No |
| **4. Start screen** | Four cases, question source, topics, clear errors | Any case set up in under a minute | No |
| **5. First questions** | Blind 150 converted and tested | Blind 75 and 150 usable in interviews | No |
| **6. Live interview** | One-model reply, proof tracker, fallbacks, 12 real interviews | It feels right, and silence is about 2 s | **Yes** |
| **7. Scoring and feedback** | New scoring, extra round, improvement report | At least as good as today on the 69 saved interviews, plus 30 new ones | **Yes** |
| **8. More questions** | Design, case study, behaviour, SQL, company questions | Every box you can pick has questions | Short |
| **9. Scheduling** | Now or later, missed, rescheduled | Every scheduling case has a test | No |
| **10. Hiring mode** | Fixed questions, human decision | 100 or more reviewed interviews, separate from the ones used for tuning | Yes |

Phase 1 gives the biggest improvement and can be built now. Checking its speed takes one normal interview. Phases 3, 4 and 5 do not need the GPU either.

**Later:** Hindi, AI-allowed coding round, the 250+ Qwen 4 build, email invites, calendar sync.

---

## 16. Where the numbers come from

- **No model was run for this plan.** Speeds are from your own GPU logs and Buddy's saved test results.
- Reply times: 64 saved turns. The 2-second figure is a simulation built from them.
- Speech errors: your own recorded answers, so other voices may differ.
- Scoring: 1,215 saved answers and 69 simulated interviews, compared with the grades in the project's evaluation workbook. **Corrected on 24 December:** this plan first called them human scores. They are not proven to come from people. The candidates are made up, many grading notes follow a template, and longer answers tend to get higher grades.
- The 3.3 mark was tuned on most of those 69 interviews, so it may look better than it is.
- Qwen 4 had not been tested when this plan was written. The results are now in [interview-models.md](interview-models.md).
- Section lengths, weights and level rules are my own starting values.
- Company facts: sources are linked in [company-packs.md](company-packs.md). The question list is a community list, not from the companies.
