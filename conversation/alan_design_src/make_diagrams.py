"""Write all book diagrams as Mermaid files with a shared colour legend.

Node classes:  llm (purple) = an LLM call · code (teal) = deterministic code
               store (amber) = data store  · ui (blue) = browser/user
               ext (grey) = external service · bad (red) = failure/risk · good (green) = outcome
"""
from pathlib import Path

CLASSES = """
classDef llm fill:#F1E9FF,stroke:#7A4FC4,color:#2B1A4D,stroke-width:1.5px
classDef code fill:#E4F6F2,stroke:#2A8C7A,color:#103B33,stroke-width:1.5px
classDef store fill:#FFF3DC,stroke:#C98A1A,color:#4A3208,stroke-width:1.5px
classDef ui fill:#E6F0FC,stroke:#3A6EA5,color:#14263D,stroke-width:1.5px
classDef ext fill:#F0F2F5,stroke:#7D8794,color:#2A2F36,stroke-width:1.5px
classDef bad fill:#FDE8E8,stroke:#C24545,color:#4D1414,stroke-width:1.5px
classDef good fill:#E6F6E6,stroke:#3C9A3C,color:#143D14,stroke-width:1.5px
"""

D = {}

D["c01_context"] = """flowchart LR
  C([Candidate<br/>voice + camera]):::ui --> A[[Alan<br/>AI interviewer]]:::code
  AD([Admin / brain team<br/>prompts, models, policies]):::ui --> A
  P[(Turing platform<br/>candidate, job, challenge)]:::store --> A
  A --> R([Recruiter / reviewer<br/>report + decision]):::good
  A --> F([Fraud ops<br/>flagged sessions]):::bad
  A <--> L{{LLM providers}}:::llm
  A <--> V{{Voice + video services}}:::ext
"""

D["c02_hiring_loops"] = """flowchart LR
  subgraph T["Typical big-tech hiring loop"]
    direction LR
    t1[Application]:::ui --> t2[Recruiter screen<br/>15-30 min, human]:::ext --> t3[Technical phone screen<br/>45 min coding]:::ext --> t4[Onsite loop<br/>4-6 interviews]:::ext --> t5[Hiring committee /<br/>bar raiser review]:::code --> t6([Offer]):::good
  end
  subgraph AL["Where Alan fits"]
    direction LR
    a1[Application]:::ui --> a2[Alan authenticity screen<br/>20 min, AI]:::llm --> a3[Alan domain / tech screen<br/>future]:::llm --> a4[Human interviews]:::ext --> a5([Offer]):::good
  end
"""

D["c03_prod_arch"] = """flowchart LR
  subgraph Client["Candidate app (separate repo)"]
    UI[Interview room<br/>+ face checks]:::ui
  end
  subgraph Ext["Media services"]
    STT[Cartesia STT<br/>+ turn detection]:::ext
    TTS[Cartesia TTS]:::ext
    DY[Dyte meeting<br/>+ recording]:::ext
  end
  subgraph VE["vetting_engine API (Node / Express)"]
    API["Express API /api/alan/*"]:::code --> ORCH[OrchestratorService]:::code
    ORCH --> BRAIN[BrainOrchestrator<br/>M4, decideNext, tone gate]:::code
    BRAIN --> LLMC[BrainLlmClient]:::code
    PS[PromptStore]:::code --> LLMC
  end
  subgraph WK["Worker process"]
    W1[Claim extraction<br/>M0, chronology, M1]:::code
    W2[Post-session<br/>evidence, M5, report]:::code
  end
  DB[(MySQL)]:::store
  RD[(Redis / BullMQ)]:::store
  GCS[(GCS)]:::store
  AI{{OpenAI / Anthropic}}:::llm
  UI --> STT
  UI --> API
  UI --> DY
  API --> TTS
  API --> RD
  RD --> WK
  W1 --> LLMC
  W2 --> LLMC
  LLMC --> AI
  VE --> DB
  WK --> DB
  DY --> GCS
"""

D["c04_local_arch"] = """flowchart LR
  subgraph Browser["Browser (React + antd)"]
    UI[Interview room<br/>+ admin console]:::ui
    WSR[Speech recognition]:::ui
    SYN[Speech synthesis]:::ui
    REC[MediaRecorder]:::ui
  end
  subgraph App["FastAPI app (one Python process)"]
    API[Routers<br/>same URLs]:::code --> ORCH[OrchestratorService]:::code
    ORCH --> BRAIN[BrainOrchestrator]:::code
    BRAIN --> LLMC[BrainLlmClient]:::code
    PS[PromptStore<br/>stand-in prompts]:::code --> LLMC
    Q[Job threads]:::code --> W[Claim extraction +<br/>post-session]:::code
    W --> LLMC
  end
  OL{{Ollama<br/>local model}}:::llm
  DB[(SQLite)]:::store
  FS[(data/media)]:::store
  UI <--> API
  WSR --> UI
  UI --> SYN
  REC --> API
  LLMC -->|native /api/chat| OL
  App --> DB
  API --> FS
"""

D["c05_mapping"] = """flowchart LR
  a1[Claude / GPT]:::llm --> b1[Ollama local model]:::llm
  a2[Cartesia STT + TTS]:::ext --> b2[Browser speech / Whisper / say]:::ui
  a3[Dyte + GCS]:::ext --> b3[MediaRecorder + local disk]:::store
  a4[BullMQ + Redis + worker]:::store --> b4[In-process threads]:::code
  a5[(MySQL)]:::store --> b5[(SQLite)]:::store
  a6[GrowthBook / Mixpanel / Prometheus]:::ext --> b6[Defaults / logs / in-memory metrics]:::code
  a7[Production prompts in DB]:::store --> b7[Stand-in prompts + import script]:::code
"""

D["c06_states"] = """stateDiagram-v2
  direction LR
  [*] --> created: POST /sessions
  created --> preparing: claim job
  preparing --> consent_pending: plan ready
  preparing --> failed: plan error
  consent_pending --> device_check: consent
  device_check --> ready: camera, mic, screen OK
  ready --> in_progress: start
  in_progress --> processing: complete
  processing --> completed: pipeline OK
  processing --> failed: pipeline error
  in_progress --> abandoned: leave / 24 h sweep
  completed --> [*]
"""

D["c07_e2e"] = """sequenceDiagram
  autonumber
  participant C as Candidate
  participant UI as Browser
  participant API as API
  participant W as Worker
  participant LLM as LLM
  participant DB as Database
  C->>UI: open interview link
  UI->>API: create session
  API->>W: enqueue preparation
  W->>LLM: M0 (if needed) + M1 plan
  W->>DB: claims, issues, plan
  UI->>API: consent, device check, start
  API-->>UI: opening question
  loop every turn
    C->>UI: answer (voice)
    UI->>API: utterance + transcript + timings
    API->>LLM: M4 evaluate
    API->>DB: turns, evaluation, state
    API-->>UI: next question
  end
  UI->>API: complete
  API->>W: enqueue post-session
  W->>LLM: evidence, M5, CX
  W->>DB: scores, report, routing
"""

D["c08_prep"] = """flowchart LR
  P[Profile snapshot]:::store --> S{Structured<br/>resume?}:::code
  S -- yes --> N[Resume normaliser<br/>no LLM]:::code
  S -- no --> M0[M0 claim extractor]:::llm
  N --> CL[(Claims +<br/>timeline)]:::store
  M0 --> CL
  CL --> CH[Chronology engine<br/>11 issue types]:::code
  CH --> TI[(Timeline issues)]:::store
  CL --> M1[M1 plan]:::llm
  TI --> M1
  JD[Job description]:::store --> M1
  M1 --> V{Valid?}:::code
  V -- yes --> PL[(Plan)]:::good
  V -- truncated --> R[Retry, bigger budget]:::code --> M1
  V -- no --> F[Session failed<br/>before start]:::bad
"""

D["c09_plan_anatomy"] = """flowchart TB
  PLAN[Interview plan]:::store --> S1[Stage: opening]:::code
  PLAN --> S2[Stage: employment0<br/>Razorpay]:::code
  PLAN --> S3[Stage: chronology]:::code
  PLAN --> S4[Stage: closing]:::code
  S2 --> PQ[Primary question<br/>'Walk me through one decision...']:::ui
  S2 --> EV[Target claim + evidence bar<br/>+ depth budget 4]:::code
  S2 --> B1[ifTooGeneric:<br/>'What did you personally build?']:::code
  S2 --> B2[ifMetricUnverified:<br/>'How was 4M/day measured?']:::code
  B2 --> B21[nested ifEvasive:<br/>'Which dashboard showed it?']:::code
"""

D["c10_advance"] = """flowchart TB
  IN[Candidate turn arrives]:::ui --> H{Hold case?<br/>silence, pause,<br/>answer+wait, closing}:::code
  H -- yes --> HR[Hold reply<br/>same question / wait]:::code
  H -- no --> M4[M4 evaluator<br/>classify + ack + meta]:::llm
  M4 --> MT{Meta request?<br/>repeat, clarify, pause}:::code
  MT -- yes --> RN[responseIfNo<br/>stay on stage, capped]:::code
  MT -- no --> DN[decideNext]:::code
  DN --> Q[Question:<br/>branch / dynamic / next stage / closing]:::code
  Q --> ACK[Ack planner<br/>shape + phrase]:::code
  ACK --> TG[Tone gate]:::code
  TG --> OUT[Next interviewer turn]:::good
"""

D["c11_decidenext"] = """flowchart TD
  A[Real answer evaluated]:::llm --> B{Opening/closing stage<br/>or no follow-up needed?}:::code
  B -- yes --> ADV[Advance]:::good
  B -- no --> C{Limit reached?<br/>budget, 4/claim, 11 total}:::code
  C -- yes --> ADV
  C -- no --> D{Depth 0 and branch<br/>for this classification?}:::code
  D -- yes --> L1[Planned level-1 branch]:::code
  D -- no --> E{Depth 1, nested<br/>branch matches?}:::code
  E -- yes --> L2[Planned level-2 branch]:::code
  E -- no --> DYN[Dynamic follow-up]:::llm
  ADV --> F{Stages left?}:::code
  F -- yes --> NX[Next uncovered stage]:::code
  F -- no --> CL[Closing message]:::good
"""

D["c12_ack"] = """flowchart LR
  ST[Ack state<br/>recent shapes + phrases]:::store --> CH[Choose shape<br/>target mix]:::code
  CH --> S1[connector<br/>'Got it — ...' ~45%]:::code
  CH --> S2[short_nod<br/>'Understood.' ~25%]:::code
  CH --> S3[skip / bridge / direct]:::code
  S1 --> M4[M4 writes ack<br/>in that shape]:::llm
  S2 --> M4
  S3 --> M4
  M4 --> VAL[Validate + post-process<br/>caps, gaps, banned words]:::code
  VAL --> REC[Record turn<br/>update state]:::store
"""

D["c13_holds"] = """flowchart LR
  T[Turn]:::ui --> E{What happened?}:::code
  E -- silence --> SH[Silence hold<br/>re-ask, then move on]:::code
  E -- 'give me a moment' --> WH[Wait hold<br/>isWait = true]:::code
  E -- answer + 'wait' --> AW[Answer + wait hold<br/>queue next question]:::code
  AW --> RES[Resume<br/>speak queued question]:::good
  E -- meta at closing --> CM[Closing meta cap<br/>then force close]:::code
  E -- real answer --> NORMAL[Normal path<br/>M4 + decideNext]:::llm
"""

D["c14_post"] = """flowchart LR
  S[complete]:::ui --> Q[(Post-session job)]:::store
  Q --> E1[Evidence extraction]:::llm
  E1 --> T{Track}:::code
  T -- domain --> DS[Domain scoring]:::llm
  T -- general --> BS[Brain scoring]:::llm
  BS --> R1[(Scores, report,<br/>risk flags, routing)]:::store
  DS --> R1
  R1 --> RP[Report + summary]:::code
  RP --> FN([completed]):::good
"""

D["c15_m5"] = """flowchart TB
  IN[(Transcript, claims,<br/>plan, evaluations)]:::store --> ID[Identity scorer]:::code
  IN --> LV[Liveness scorer]:::code
  IN --> C1[M5 call 1<br/>per-claim verdicts]:::llm
  IN --> LT[Lightweight tier<br/>location, abandonment]:::llm
  ID --> AGG[Tiered rules + aggregator<br/>+ counter rules]:::code
  LV --> AGG
  C1 --> AGG
  LT --> AGG
  AGG --> LOCK[[Verdict LOCKED]]:::good
  LOCK --> C2[M5 call 2<br/>summary writer]:::llm
  LOCK --> OUT[(Report + routing)]:::store
  C2 --> OUT
  CX[CX scorer<br/>never changes verdict]:::llm --> OUT
"""

D["c16_tiers"] = """flowchart LR
  T1[Tier 1 · code<br/>D1 too short/abandoned → INCOMPLETE<br/>D2 identity ≤2 → FAKE lock<br/>D3 liveness ≤1 → FAKE lock<br/>D4 liveness = 2 → soft lock<br/>D5 suspicious activity]:::code --> CMB{Combine<br/>most severe wins}:::code
  T2[Tier 2 · small LLM<br/>location mismatch,<br/>explicit abandonment]:::llm --> CMB
  T3[Tier 3 · code over LLM labels<br/>claim verdicts, concern counts,<br/>session assist, clarity]:::code --> CMB
  CMB --> V([REAL / UNCERTAIN /<br/>FAKE / INCOMPLETE]):::good
"""

D["c17_integrity"] = """flowchart LR
  subgraph B["Browser"]
    F[Face check / 60 s]:::ui
    S[Snapshot]:::ui
    E[Tab, fullscreen,<br/>screen, device events]:::ui
    N[Network readings]:::ui
  end
  F --> LR[(liveness results)]:::store
  S --> MA[(media artifacts)]:::store
  E --> SC[(counters + audit log)]:::store
  N --> NT[(network telemetry)]:::store
  LR --> IDS[Identity scorer]:::code
  SC --> LVS[Liveness scorer]:::code
  NT --> LVS
  IDS --> REP([Report + reviewer]):::good
  LVS --> REP
  MA --> REP
"""

D["c18_er"] = """erDiagram
  SESSION ||--|| PROFILE_SNAPSHOT : freezes
  SESSION ||--o| PLAN : has
  SESSION ||--o| STATE : has
  SESSION ||--o{ TURN : contains
  TURN ||--o| TURN_EVALUATION : evaluated_by
  SESSION ||--o{ CLAIM : extracts
  SESSION ||--o{ TIMELINE_ISSUE : detects
  SESSION ||--o{ LLM_CALL : traces
  SESSION ||--o{ LIVENESS_RESULT : observes
  SESSION ||--o{ TRACK_SCORE : scores
  SESSION ||--o| FINAL_REPORT : reports
  SESSION ||--o{ RISK_FLAG : flags
  SESSION ||--o{ DISPOSITION : reviewed_by
  PROMPT ||--o{ LLM_CALL : used_in
  MODEL ||--o{ PROMPT : selected_by
"""

D["c19_jobs"] = """flowchart LR
  EN[Enqueue job<br/>queue + job key]:::code --> W[(waiting)]:::store
  W --> A[active<br/>worker claims]:::code
  A -- ok --> C([completed]):::good
  A -- error --> R{Attempts left?}:::code
  R -- yes --> B[Backoff] --> W
  R -- no --> F([failed]):::bad
  S[Startup sweep]:::code -. resets stale active .-> W
"""

D["c20_training"] = """flowchart LR
  DB[(Live store<br/>+ turn links, prompt hash,<br/>labels, consent)]:::store -->|nightly export| WH[(Parquet datasets<br/>versioned, split by candidate,<br/>redacted)]:::store
  MS[(Media store<br/>FLAC turns + timings)]:::store --> WH
  WH --> T1[Distil M4]:::llm
  WH --> T2[Calibrate M5]:::llm
  WH --> T3[ASR + turn detection]:::code
  WH --> T4[Evaluation sets]:::good
"""

D["c21_manip"] = """flowchart LR
  RAW[Raw LLM text]:::llm --> X[Extract JSON<br/>strip fences + prose]:::code
  X --> RP[Repair<br/>truncation, commas, quotes]:::code
  RP --> NM[Normalise<br/>snake→camel, enums]:::code
  NM --> VA{Schema valid?}:::code
  VA -- yes --> CL[Clamp numbers<br/>e.g. depth 0-3]:::code --> OK([Use]):::good
  VA -- no --> FB[Fallback<br/>'unclear' / retry / fail]:::bad
"""

D["c22_prompt_anatomy"] = """flowchart TB
  SP[System prompt]:::llm --> R1[1. Role<br/>who the model is]:::code
  SP --> R2[2. Task<br/>what to decide]:::code
  SP --> R3[3. Output contract<br/>one JSON object, fields, enums]:::code
  SP --> R4[4. Rules<br/>what never to do]:::code
  SP --> R5[5. Examples<br/>format only, placeholders]:::code
  UM[User message]:::ui --> U1[Stable context first]:::code
  UM --> U2[Changing content last<br/>answer, recent turns]:::code
"""

D["c23_prompt_life"] = """flowchart LR
  AU[Author prompt]:::ui --> ST[(alan_brain_prompts<br/>key, challenge, version,<br/>model, active)]:::store
  ST --> RS[Resolve per challenge<br/>cache 5 min]:::code
  RS --> CALL[LLM call]:::llm
  CALL --> TR[(alan_llm_calls trace)]:::store
  TR --> EV[Evaluate vs labels]:::code
  EV -- regression --> AU
"""

D["c24_llmclient"] = """flowchart LR
  CALL[Step calls client]:::code --> PS[Prompt + model<br/>for this challenge]:::store
  PS --> CB{Circuit open?}:::code
  CB -- no --> REQ[Request<br/>timeout per call type]:::llm
  REQ --> OK{OK?}:::code
  OK -- yes --> TR[(Trace row)]:::store
  OK -- 5xx/429/timeout --> RT[Retry + backoff]:::code --> REQ
  RT -. exhausted .-> FB{Fallback model?}:::code
  CB -- yes --> FB
  FB -- yes --> REQ2[Other provider]:::llm --> TR
  FB -- no --> UNA[Technical issue<br/>message]:::bad
"""

D["c25_latency"] = """flowchart LR
  A[Candidate stops]:::ui --> B[End-of-turn wait<br/>0.5-8 s]:::code
  B --> D[Prefill<br/>3-4 s hit · 23-31 s miss]:::llm
  D --> E[Decode<br/>~7 s local]:::llm
  E --> F[TTS first audio<br/>~0.1 s]:::ui
  F --> G([Alan speaks]):::good
"""

D["c26_parity"] = """flowchart LR
  G[Input generator<br/>seeded + edge cases]:::code --> TS[Original TypeScript<br/>bundled, run in Node]:::ext
  G --> PY[Python port]:::code
  TS --> CMP{Outputs equal?}:::code
  PY --> CMP
  CMP -- no --> FIX[Fix the port]:::bad --> PY
  CMP -- yes --> PASS([Parity passes]):::good
  MUT[Mutation check]:::code --> CMP
"""

D["c27_deploy"] = """flowchart LR
  subgraph Prod["Production"]
    IMG[Docker image<br/>generate spec, codegen,<br/>routes, build]:::code --> APIP[API pods<br/>+ cron]:::code
    IMG --> WKP[Worker pods<br/>BullMQ]:::code
    APIP --> MY[(MySQL)]:::store
    WKP --> MY
    APIP --> RE[(Redis)]:::store
    WKP --> RE
  end
  subgraph Local["Local"]
    RUN[run.sh]:::code --> VENV[.venv + UI build]:::code --> UV[uvicorn<br/>API + jobs + UI]:::code
    UV --> SQ[(SQLite)]:::store
    UV --> OLL{{Ollama}}:::llm
  end
"""

D["c28_voice"] = """flowchart LR
  MIC[Mic]:::ui --> STT[Speech-to-text<br/>streaming]:::ext
  STT --> TD{End of turn?<br/>start/eager/end thresholds}:::code
  TD -- yes --> ORCH[Orchestrator + brain]:::code
  TD -- still speaking --> STT
  ORCH --> TTS[Text-to-speech<br/>streaming]:::ext
  TTS --> SPK[Speaker]:::ui
  MIC -. candidate interrupts .-> STOP[Stop audio<br/>≤300 ms]:::code
  STOP -. supersede .-> ORCH
"""

D["c29_tech_loops"] = """flowchart TB
  subgraph Speech["Speech loop (candidate waiting)"]
    SP[Candidate speaks]:::ui --> M4T[M4-tech<br/>picks ONE allowed action]:::llm
    M4T --> VAL[Validate action,<br/>hint level, tone]:::code --> SAY[Alan speaks]:::good
  end
  subgraph Code["Code loop (async)"]
    ED[Editor snapshot / run]:::ui --> OBS[Code observer]:::llm
    ED --> EX[Sandbox runs tests]:::ext
    OBS --> ST[(Section state)]:::store
    EX --> ST
    ST --> POL[Policy engine<br/>hints, time, silence]:::code
  end
  POL --> M4T
  ST --> M4T
"""

D["c30_tech_states"] = """stateDiagram-v2
  direction LR
  [*] --> Intro
  Intro --> Problem
  Problem --> Clarify
  Clarify --> Approach
  Approach --> Code
  Code --> Test
  Test --> Code: failing test
  Test --> Complexity
  Complexity --> FollowUp
  FollowUp --> Wrap
  Wrap --> Questions
  Questions --> [*]
"""

D["c31_hints"] = """flowchart LR
  ST[Stuck detector<br/>code]:::code -->|stuck ≥ T1| H1[L1 nudge<br/>a question · penalty 0]:::good
  H1 -->|still stuck| H2[L2 direction<br/>penalty 0.25]:::code
  H2 -->|still stuck / time low| H3[L3 concrete technique<br/>penalty 0.75]:::code
  H3 -->|no approach, < 6 min| H4[L4 reveal<br/>penalty 1.5 + cap]:::bad
  ASK[Candidate asks]:::ui --> NX[Next unused level]:::code
"""

D["c32_tech_future"] = """flowchart LR
  V1[v1 today<br/>voice-only authenticity<br/>+ domain screens]:::code --> V2[v2 stopgap<br/>domain track as<br/>tech screen]:::code
  V2 --> V3[v3 coding round<br/>editor, sandbox,<br/>hints, rubric]:::llm
  V3 --> V4[v4 full loop<br/>design canvas, behavioral,<br/>adaptive problems]:::llm
  V4 --> V5([v5 calibrated<br/>shadow-mode parity<br/>with humans]):::good
"""

D["c33_weekend"] = """flowchart LR
  S1[Saturday AM<br/>Ch 1-4<br/>big picture + architecture]:::ui --> S2[Saturday PM<br/>Ch 5-7<br/>the brain]:::llm
  S2 --> S3[Sunday AM<br/>Ch 8-13<br/>data, prompts, models, speed]:::code
  S3 --> S4[Sunday PM<br/>Ch 14-19<br/>integrity, voice, testing,<br/>deploy, tech round, roadmap]:::code
  S4 --> S5([Sunday evening<br/>Ch 20: 60 questions]):::good
"""

out = Path(__file__).parent / "d"
out.mkdir(exist_ok=True)
for name, body in D.items():
    text = body
    if body.lstrip().startswith("flowchart"):
        text = body.rstrip() + "\n" + CLASSES
    (out / f"{name}.mmd").write_text(text)
print(len(D), "diagrams written")
