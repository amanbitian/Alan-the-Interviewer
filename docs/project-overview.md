# Interview Buddy — project overview

Interview Buddy is a local AI interviewer and practice coach. It turns a job description, a résumé or a selected role into an interview, asks follow-up questions by voice, and produces feedback based on the candidate's answers. For programming interviews, it also runs the candidate's code against test cases.

The repository is named Alan_tech. The application calls itself Buddy, and older names such as alan and ALAN_ still appear in packages, database fields and configuration. The Python project describes itself as a port of the Vetting Engine interviewer.

## Who uses it?

| User | What they can do |
| --- | --- |
| Job seeker | Rehearse a full interview, practice system design, review weak areas and revise a résumé. |
| Candidate | Join an assigned interview, complete consent and device checks, answer questions and solve coding problems. |
| Administrator | Configure challenges, choose interview settings, manage prompts and prepare question sets. |
| Reviewer | Inspect answers, code, test results and scoring evidence before deciding how to handle an assessment. |

## How an assigned interview works

1. **Configure the challenge.** An administrator specifies the job and assessment settings. Difficulty affects question difficulty and the passing threshold. Depth controls follow-up counts and optional topics. Automatic settings use the job description to infer the level.
2. **Prepare the session.** Buddy saves a snapshot of the candidate profile and selects an interview track. A background job prepares the questions or interview plan before the session starts.
3. **Join the interview.** The browser handles consent and device checks. Spoken answers are transcribed, and Buddy saves the conversation as it progresses.
4. **Respond to the candidate.** The interview engine tracks the current topic, time and evidence covered. It can ask for clarification, probe an incomplete answer, offer a hint or advance to the next topic.
5. **Evaluate the session.** A background job examines the completed interview and generates a report. Technical assessments also use final code and test outcomes. Reviewers can inspect the underlying evidence.

### The three assessment tracks

| Track | Focus |
| --- | --- |
| General | Résumé, background, experience and claims about previous work. |
| Domain | Knowledge of a configured field and how the candidate applies it in practice. |
| Technical | Software engineering, including coding, design, technical discussion and behavioral evidence. |

Buddy checks technical eligibility first, then domain eligibility. Each specialized track needs the appropriate challenge settings and active prompts. Missing requirements can lead to general screening. This matters when interpreting a report because the actual track determines which skills were assessed.

## What happens in a coding round?

Imagine a candidate being asked to find duplicate values in a list. Buddy can ask about input assumptions, listen to the proposed approach and then let the candidate write code. The candidate can run visible tests, explain the time and space costs and respond to a follow-up about edge cases.

The editor supports Python and JavaScript. It saves code snapshots and sends periodic activity updates. During implementation, Buddy can stay quiet while the candidate thinks aloud. The server controls the timing of check-ins and hints.

The technical planner selects approved questions using the target level, topics, résumé and job relevance, and prior exposure. It prefers unseen questions. A limited question pool can result in repeated questions or omitted sections.

The technical scoring pipeline runs additional hidden tests after the session. It combines test outcomes, the conversation, hints and final code with ratings for individual skills. Rules adjust and weight those ratings against the target engineering level. When model ratings are missing, the pipeline caps fallback scores and routes the case for review.

## Practice and preparation tools

### Full mock interview

Under **Mock Interview → Full interview**, a user can choose the role, seniority, company, duration and difficulty. The interface previews the plan before the interview. Users can start immediately or book a time.

The plan can combine coding, system design, case studies, project discussions, skills and behavioral questions. Company-specific round information is marked *Estimate* when published details are unavailable. The report includes section scores, quotations from the candidate, examples of stronger answers, a study plan and an extra round focused on weak areas.

### System design practice

The **System design & LLM** section offers individual voice interviews. Buddy probes design choices, offers explanations or hints on request and scores the answer against expected points. The result includes a breakdown and a total out of 100. The transcript and recording are saved.

### Résumé Scorer

The administrator workspace accepts PDF, DOCX, TXT and Markdown files or a new draft. Users can inspect extracted text, compare a revision with a job description, apply suggestions individually, confirm factual edits and export a single-column PDF or DOCX. The tool keeps revision history and stores assessments separately from interview results. It can run basic checks on the CPU, with optional local model evaluation and OCR.

### Trending questions

An administrator can explicitly select **Go live** to search public pages for questions reported about a company and role. Buddy checks extracted questions against the source text and saves the source links for later offline practice. The search is on demand and can be disabled.

## How the application is built

| Component | Technology and responsibility |
| --- | --- |
| Browser | React, TypeScript, Vite and Ant Design provide the interface. CodeMirror supplies the programming editor. |
| API | Python 3.11+, FastAPI, Pydantic and Uvicorn handle session requests, validation and access checks. |
| Interview engine | Python services manage the plan, current phase, transcript and allowed actions. A language model evaluates open-ended answers and proposes follow-ups. |
| Speech | The local voice service uses Chatterbox for speech synthesis. Faster Whisper is available for transcription. |
| Code execution | A local subprocess or Docker runner executes tests. The Windows launcher starts Docker Desktop for coding rounds. |
| Storage | SQLAlchemy and SQLite store sessions, turns, jobs, plans and scoring records. Media is stored locally. |
| Background work | Database job records and in-process workers handle preparation and scoring outside the live conversation. |

The technical engine handles common actions such as repeating a question through rules. For a free-form answer, it sends selected context to the model, validates the proposed action and wording, then saves the updated state. If the model call fails, the engine can use fallback wording. This design keeps interview progression under application control.

## Running the project on Windows

From the repository root, run the readiness check and then start the application.

```powershell
python main.py --check
python main.py
```

The launcher starts or reuses the model gateway, voice server, Docker and Buddy. It opens the browser at http://127.0.0.1:18120. The default configuration uses loopback access without a login. The launcher stores interview data under data/my-interview/ and logs under data/logs/. Ctrl+C stops services started by the launcher.

The gateway defaults to an external project at F:/Projects/Dual_gpu_setup/app.py. The launcher also supports an alternate model server. The separate LAN script in backend/scripts/serve_lan.py provides HTTPS and sign-in for devices on the same network.

### Model settings depend on the workflow

| Workflow | RX 9070 XT | R9700 |
| --- | --- | --- |
| Default main.py startup | Qwen3 8B for live judging | Qwen3.8 27B for planning and scoring |
| Full mock interview | Qwen3 8B as backup | Qwen 4 35B for conversation and scoring |

The full mock interview checks the loaded models before starting. Its documented configuration uses Coding agent mode on both GPUs, with context sizes of 8,192 and 49,152 respectively. The default launcher model selection can therefore trigger a readiness error for this feature.

## Current scope and limitations

- The technical hiring rubric targets software engineering levels L3–L6. The ten-role design in the documentation includes proposed assessments that still need role-specific validation.
- Full mock interview hiring mode is disabled by default. The project calls for comparison with roughly 100 human-reviewed interviews before using its scores for hiring.
- The operating model is a local application. Session coordination uses process-local locks, which limits deployment across multiple independent server processes.
- The software design document records a potential issue with challenge-specific prompt overrides in some technical calls. A configured override may be missed during a live interview.

## Where to read the code

| Location | What to look for |
| --- | --- |
| [main.py](../main.py) | Windows startup, model defaults and service lifecycle |
| [backend/buddy/main.py](../backend/buddy/main.py) | FastAPI application and startup tasks |
| [Session service](../backend/buddy/services/buddy/session_service.py) | Candidate session lifecycle |
| [Technical engine](../backend/buddy/tech/brain.py) | Interview phases and follow-up decisions |
| [Technical scoring](../backend/buddy/tech/scoring.py) | Hidden tests, evidence, adjustments and reports |
| [Full mock interview](../backend/buddy/services/buddy/blueprint/) | Planning, question banks, readiness checks and feedback |
| [Interview interface](../frontend/src/pages/interview/) | Browser flow, interview room and coding workspace |
| [Prompt guide](../backend/prompts/README.md) | Model instructions and prompt configuration |

For further detail, see the [setup guide](../how_to_run.md), [architecture](../architecture.md), [software design document](../SDD.md), [role coverage](role-interview-flows.md) and [model comparison](interview-models.md).

This overview is based on the repository source and documentation. It describes the intended workflows and configuration without a live interview run.
