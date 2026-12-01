# Interview flows for ten role families

Source review: 31 October 2026. Each proposed flow below is a design recommendation for this product,
not a claim that the rounds or role-specific scoring are implemented. The review did not add new
role routing, questions or workspaces. Proposed durations are planning examples, not hiring standards.

## What actually happens today

All roles follow challenge configuration: technical track first if enabled and its prompts exist;
otherwise configured domain track if ready; otherwise general resume/background screening.
The technical default is coding. Selecting a title alone does not choose a specialized interview.

The separate general-track title resolver produces these exact results:

| Requested role | Example title → existing role key | Technical assessment coverage today |
|---|---|---|
| Product manager | Product manager → `product_manager` | No product case bank or PM rubric; general/domain conversation is possible with configuration |
| Data scientist | Data scientist → `data_scientist` | Python algorithm execution; no notebook/dataset/model-evaluation workflow |
| Developer | Developer → `software_developer` | Best fit: coding, technical discussion, design, experience and behavioral sections |
| Frontend developer | Frontend developer → `software_developer`; Front end dev → `general` | JavaScript function tests; no DOM/browser-rendered task or frontend-specific bank |
| Backend developer | Backend developer → `software_developer`; Backend dev → `general` | Strongest discussion fit: concurrency, databases, APIs, debugging and testing |
| Full stack developer | Full stack dev → `software_developer` | Generic engineering sections; no integrated client/server practical workspace |
| Content creator | Content creator → `general` | No portfolio/creative task/editorial rubric |
| Content manager | Content manager → `general` | No editorial strategy/workflow assessment |
| Data analyst | Data analyst → `data_scientist` | Broad category conflates analysis and science; no SQL/BI workspace |
| Quantitative trader | Quantitative trader → `general`; Quantitative analyst → `data_scientist` | No trading-specific assessment or market-data simulation |

These title results do not change technical routing. A hand-authored domain prompt can guide a
conversation but does not supply a practical task, calibrated rubric or dedicated workflow.

## Shared proposed structure

Before interview: recruiter confirms role/seniority, required skills, relevant tools and question/rubric
versions; system verifies approved content and required workspace support. Candidate gets format,
time, tool/AI-use policy, consent, device check and accommodation options.

During interview: establish context → practical task/case → probe reasoning and tradeoffs → evidence
from past work → candidate questions. For hands-on tasks, allow quiet work, save artifacts and record
assistance consistently. Do not require continuous narration as evidence of competence.

After interview: evaluate artifacts and spoken evidence against the selected rubric, show coverage and
uncertainty, apply documented assistance rules, and let a reviewer resolve ambiguous or missing evidence.
An infrastructure failure must not count as a failed candidate test. Accent, face-tracking reliability
and paste detections must not substitute for job-skill evidence.

## 1. Product manager

Proposed 55-minute flow: introduction/context 5 → product discovery and prioritization case 20 →
metrics/experiment exercise 15 → stakeholder/launch experience 10 → candidate questions 5.

Example: activation falls after an onboarding change. Clarify user segments and measurement, form
hypotheses, choose research, prioritize alternatives, define an experiment and guardrails, and decide
what would justify rollback. Follow up with limited engineering capacity or conflicting stakeholders.

Assess problem framing, customer reasoning, prioritization, measurement, tradeoffs, communication and
ownership. Store a concise hypothesis/decision/metric artifact. Senior candidates should address
portfolio choices, uncertainty and organizational alignment. Missing implementation: product case
bank, structured case artifact, product rubric and calibrated seniority bars. Do not score algorithm
complexity as a default PM competency.

## 2. Data scientist

Proposed 65-minute flow: context 5 → data/label audit 15 → modeling and validation task 25 →
experimentation/deployment discussion 15 → questions 5.

Example: predict churn using a timestamped synthetic dataset. Identify leakage and missingness,
choose a baseline, define temporal/grouped validation, compare metrics, explain error segments,
and propose monitoring. Probe class imbalance, calibration, drift and when a simpler model wins.

Assess statistics, data quality, validation, modeling judgment, reproducibility and business interpretation.
Persist code, dataset version, split specification and results. Distinguish scientific reasoning from
memorized library APIs. Missing implementation: controlled data/notebook environment, dataset bank,
statistical rubric and reproducibility checks. Existing Python function execution is only partial support.

## 3. Developer / general software engineer

Proposed 60-minute flow: introduction 5 → coding 30 → debugging/design tradeoffs 10 → experience 10
→ questions 5. Pick language and system context appropriate to the job.

Example: bounded scheduling or data-transformation problem. Clarify constraints, propose an approach,
implement, run tests, reason about failures and complexity, then adapt to a changed requirement.
Assess problem solving, implementation, verification, maintainability, complexity and communication.

Current support is strongest here: coding phases, Python/JavaScript tests, hint ladder, adaptive
warm-up, design/discussion, resume deep dive and evidence-based review. Missing: broader language and
realistic repository tasks, a larger calibrated bank and production-level score validation.

## 4. Frontend developer

Proposed 60-minute flow: introduction 5 → interactive UI task 25 → accessibility/performance/debugging
15 → state/API/testing tradeoffs 10 → questions 5.

Example: implement a searchable list with loading, empty and error states. Introduce stale API responses,
keyboard-only navigation and a large result set. Inspect rendering behavior, semantics and tests.
Assess HTML/CSS/browser fundamentals, accessibility, state correctness, async handling, testing and
performance reasoning; score framework-specific knowledge only when required by the job.

Persist code, browser test results and relevant rendered states. Current JavaScript function harness
cannot evaluate DOM behavior, responsive layouts or accessibility. Needed: isolated browser task runner,
frontend bank and rubric, plus explicit frontend role mapping.

## 5. Backend developer

Proposed 60-minute flow: introduction 5 → API/service task 25 → data/concurrency design 15 →
incident/debugging experience 10 → questions 5.

Example: create an idempotent reservation endpoint. Clarify consistency and error semantics, handle
concurrent requests and retries, choose transaction boundaries/indexes, write tests and explain
observability. Probe partial failure, queue retries and rollout strategy.

Assess correctness, API contracts, data modeling, concurrency, security boundaries, reliability and
operational judgment. Existing discussion bank aligns well, while function tests are narrower than a
service-level exercise. Needed: service/DB fixtures, integration tests, production-like failure tasks
and calibrated backend-specific dimensions.

## 6. Full stack developer

Proposed 70-minute flow: context 5 → end-to-end feature 35 → cross-layer debugging/design 15 →
ownership/rollout experience 10 → questions 5.

Example: editable records with optimistic updates. Specify the API contract, handle validation and
conflicts in the UI, persist safely, test failure paths and explain release/rollback behavior.
Probe stale state, authorization, pagination and observability across browser and service.

Assess coherent contracts, end-to-end correctness, frontend/backend tradeoffs, tests and delivery
judgment. Weight by the job's expected frontend/backend balance; avoid testing two entire specialist
interviews in one time box. Needed: integrated workspace, contract/integration tests and full-stack rubric.

## 7. Content creator

Proposed 50-minute flow: context/portfolio ownership 5 → brief interpretation and draft 20 →
revision/fact-check exercise 10 → distribution/measurement discussion 10 → questions 5.

Example: turn a supplied factual brief into a short script or article for a defined audience. Explain
structure and voice, revise after feedback, identify unsupported claims and propose format variants.
Assess audience fit, original execution, storytelling, clarity, factual discipline and iteration.

Persist the brief, draft and revision history; establish permitted source/AI use in advance. Do not
infer creative quality from typing speed or face tracking. Needed: rich-text/media/portfolio workflow,
content task bank, source evidence and format-specific human-calibrated rubrics.

## 8. Content manager

Proposed 55-minute flow: context 5 → editorial strategy/calendar case 20 → edit/quality review 10 →
team/resource/measurement scenario 15 → questions 5.

Example: allocate a constrained editorial budget across audience segments and channels. Build a
calendar, define briefing/review workflows, edit a flawed draft, and react to underperforming content
or an urgent correction. Probe quality gates, handoffs, reuse and stakeholder disagreements.

Assess strategy, editorial judgment, planning, team execution, quality control and measurement.
Store the plan, edited artifact and reasoning. This differs from individual content creation.
Needed: planning/editing artifacts, manager scenarios, editorial operations rubric and role distinction.

## 9. Data analyst

Proposed 60-minute flow: context 5 → SQL/data quality task 20 → analysis and visualization 20 →
recommendation/stakeholder discussion 10 → questions 5.

Example: investigate a conversion drop using synthetic event and order tables. Establish metric
semantics and grain, avoid duplicate joins, handle missing dates, segment the result and explain
uncertainty. Probe attribution, seasonality and correlation versus causation.

Assess query correctness, metric design, data quality, analytical reasoning, visualization and clear
recommendations. Persist SQL, result tables and a short decision memo. Needed: read-only disposable
SQL datasets, chart/artifact support and analyst rubric. Mapping the title to `data_scientist` does
not provide this workflow and should not impose modeling requirements on analyst candidates.

## 10. Quantitative trader

Proposed 65-minute flow: context 5 → probability/decision reasoning 15 → synthetic strategy/backtest
case 25 → execution/risk scenario 15 → questions 5.

Example: evaluate a simple signal on provided synthetic time-series data. Define a testable hypothesis,
prevent look-ahead leakage, separate research from validation, account for fees/slippage/turnover,
and discuss exposure, drawdown, capacity and kill conditions. Adapt emphasis to discretionary,
systematic or market-making roles instead of assuming they are interchangeable.

Assess probabilistic reasoning, experimental discipline, market-mechanics reasoning, execution
assumptions and risk judgment. Reward defensible reasoning over a lucky simulated return.
Needed: synthetic market-data runner, validated scenarios and specialist-reviewed rubrics. This is
an interview design, not financial or trading advice; no live trading system is implemented.

## Seniority, calibration and release criteria

For every role, distinguish guided execution, independent delivery, ambiguous problem ownership and
cross-team/system impact. Engineering labels L3–L6 must not automatically define those bars for other
professions. Choose job-specific anchors and show reviewers evidence for each rated dimension.

Before releasing any new role: approve enough task variants, test mandatory coverage and negative
cases, verify all artifact/tools workflows, compare scores with independent human reviewers, audit
inter-rater disagreement and accommodations, and test failures/restarts. Report incomplete evidence
explicitly; do not convert missing rounds into a confident pass/fail.
