"""Diagrams for the system, backend, storage, concurrency and state-machine chapters."""
from __future__ import annotations

from figures import fig
from lib.svg import D, sequence, timeline


@fig("sys_context", "System context: who talks to whom",
     "Solid arrows are synchronous calls; dashed arrows are background work. Alan is one FastAPI process with in-process "
     "worker threads and an in-process speech recogniser (faster-whisper). The GPU gateway, voice server and Docker are "
     "separate processes reached over loopback HTTP or a subprocess. Ports are those of the hands-on setup in log.md.",
     "backend/alan/main.py, amd_runtime.py, speech_to_text_service.py, voice/server.py, tech/sandbox.py; ports from log.md")
def _sys():
    d = D(820, 440)
    d.region(10, 10, 165, 420, "Browsers", "browser")
    cand = d.box(22, 45, 140, 70, "Candidate room", "browser", sub="voice · editor · camera")
    adm = d.box(22, 160, 140, 70, "Admin & reviewer", "browser", sub="challenges · sessions")
    res = d.box(22, 275, 140, 60, "Resume Scorer", "browser", sub="upload · edit · match")
    d.region(225, 10, 330, 420, "Alan process (127.0.0.1:18120 hands-on)", "api")
    api = d.box(240, 40, 300, 50, "FastAPI routers + auth", "api", sub="10 routers · pydantic DTOs")
    svc = d.box(240, 108, 300, 54, "Services", "service", sub="sessions · orchestrator · reviewer · resume")
    brain = d.box(240, 180, 145, 54, "Interview brains", "service", sub="general/domain · tech")
    llm = d.box(395, 180, 145, 54, "BrainLlmClient", "model", sub="routing · gates · retry")
    jobs = d.box(240, 252, 220, 50, "Durable job workers (threads)", "service", sub="plans · scoring · resume jobs")
    stt = d.box(468, 252, 72, 50, "Whisper", "model", sub="int8 STT", size=10)
    db = d.box(240, 330, 145, 60, "SQLite (WAL)", "store", sub="60 tables")
    media = d.box(395, 330, 145, 60, "Local files", "store", sub="media · originals · cache")
    d.region(630, 10, 180, 420, "Other local processes", "ext")
    gw = d.box(642, 45, 156, 86, "Dual-GPU gateway", "model", sub=":18090\nlive lane: RX 9070 XT\nbackground: R9700")
    vs = d.box(642, 170, 156, 62, "Voice server", "model", sub=":18095 Chatterbox (ROCm)")
    dk = d.box(642, 290, 156, 62, "Docker runner", "risk", sub="candidate code, no network")
    d.arrow(cand.e, api.at("w", 0.3), "HTTP + JSON", at=(195, 52))
    d.arrow(adm.e, api.at("w", 0.75))
    d.arrow(res.e, (240, 135), via=[(205, 305), (205, 135)])
    d.arrow(api.s, svc.n)
    d.arrow(svc.at("s", 0.25), brain.n)
    d.arrow(brain.e, llm.w_)
    d.arrow(svc.at("s", 0.75), llm.n)
    d.arrow(jobs.at("n", 0.85), (430, 234), dashed=True)
    d.arrow(svc.at("s", 0.97), stt.n, dashed=True)
    d.arrow(jobs.at("s", 0.2), db.n)
    d.arrow(jobs.at("s", 0.8), (430, 330))
    d.arrow(llm.e, gw.at("w", 0.6), "/v1/<lane>/…", at=(590, 120))
    d.arrow(svc.e, vs.w_, "stream PCM", via=[(585, 135), (585, 201)], at=(598, 160))
    d.arrow(jobs.at("s", 0.95), dk.w_, "hidden tests", via=[(449, 316), (600, 316), (600, 321)], dashed=True, at=(560, 316))
    return d.svg()


@fig("module_layers", "Layered module map of backend/alan",
     "Read top to bottom: a request enters at the API layer and only calls downward. Brains and pipelines never import "
     "routers. Numbers are file counts from the inventory script. The tech package is a second, deterministic interview "
     "engine beside the ported brain.",
     "docs/masterclass/source/generated/inventory.json")
def _layers():
    d = D(780, 400)
    rows = [
        ("API layer  api/*.py, api/schemas/*", "routers, DTO validation, auth dependencies, envelopes", "api", 10),
        ("Application services  services/alan/*.py, services/resume/*", "session lifecycle, orchestrator, post-session pipeline, reviewer, resume workspace", "service", 65),
        ("Interview engines  services/alan/brain/*, tech/*", "brain orchestrator, M4 evaluator, plan generator, scoring rules, TechBrain, policy, sandbox", "model", 150),
        ("Infrastructure  queues.py, locks.py, db.py, config.py, metrics.py, security.py", "durable jobs, lease locks, unit of work, settings, Prometheus text, signing", "store", 240),
        ("Data model  models/*, tech/models.py, models/resume.py, repositories/*", "60 SQLAlchemy tables, thin repositories (TypeORM-style)", "default", 330),
    ]
    for label, sub, kind, y in rows:
        d.box(40, y, 700, 62, label, kind, sub=sub, size=12)
    for y in (72, 140, 212, 302):
        d.arrow((390, y), (390, y + 18 if y != 212 else y + 28))
    d.text(762, 200, "calls flow downward only", 10, anchor="middle", color="#64748b")
    return d.svg()


@fig("track_tree", "Decision tree: which interview engine runs a session",
     "The challenge configuration decides the track, not the candidate's job title. A missing prompt row silently changes "
     "the track (README 'Configure an interview'); the coding-round switch is a local addition that sends a spoken-only role "
     "to the technical engine.",
     "tech/resolver.py, services/alan/domain_track_resolver.py, services/alan/coding_round.py")
def _tree():
    d = D(780, 360)
    q1 = d.box(280, 15, 220, 52, "technical_interview enabled\nand m1/m4/m5_tech active?", "note", size=10.5)
    t = d.box(40, 120, 190, 56, "Technical track", "model", sub="TechBrain (tech/brain.py)")
    q2 = d.box(290, 120, 200, 56, "coding_round.enabled\non a spoken role?", "note", size=10.5)
    t2 = d.box(40, 220, 190, 56, "Technical engine with\nthe role's question bank", "model", size=10.5)
    q3 = d.box(290, 220, 200, 56, "valid domain_interview\n+ required prompts?", "note", size=10.5)
    dom = d.box(540, 220, 210, 56, "Domain track", "service", sub="BrainOrchestrator, domain plan")
    gen = d.box(290, 300, 200, 50, "General background screen", "service", size=11)
    d.arrow(q1.at("s", 0.2), t.n, "yes")
    d.arrow(q1.s, q2.n, "no")
    d.arrow(q2.w_, t2.at("n", 0.6), "yes", via=[(160, 148)])
    d.arrow(q2.s, q3.n, "no")
    d.arrow(q3.e, dom.w_, "yes")
    d.arrow(q3.s, gen.n, "no")
    d.box(560, 110, 190, 70, "question_bank set?\n(improved mode)", "ext", sub="bank plan, no LLM plan call", size=10)
    d.arrow((655, 220), (655, 182), "", dashed=True)
    return d.svg()


@fig("session_states", "Session lifecycle as a finite-state machine",
     "Each arrow is an entry in FORWARD_TRANSITIONS; SessionService.assert_transition rejects any other move with HTTP 422. "
     "ABANDONED and FAILED are reachable from every non-terminal state (grey arrows summarised by the side bar).",
     "services/alan/session_service.py FORWARD_TRANSITIONS")
def _states():
    d = D(780, 300)
    names = [("created", 20), ("preparing", 130), ("consent_pending", 240), ("device_check", 370), ("ready", 490), ("in_progress", 580), ("processing", 680)]
    boxes = {}
    for n, x in names:
        boxes[n] = d.box(x, 60, 88 if n not in ("consent_pending",) else 112, 44, n, "browser" if n in ("in_progress",) else "default", size=10)
    boxes["completed"] = d.box(670, 170, 100, 44, "completed", "ok", size=10.5)
    order = [n for n, _ in names]
    for a, b in zip(order, order[1:]):
        d.arrow(boxes[a].e, boxes[b].w_)
    d.arrow(boxes["created"].at("n", 0.7), boxes["consent_pending"].at("n", 0.3), "no prep needed", curve=-40, loff=(0, -6))
    d.arrow(boxes["processing"].s, boxes["completed"].n)
    d.box(20, 220, 560, 60, "abandoned  ·  failed", "risk", sub="reachable from every non-terminal state (sweeper, leave, pipeline error)", size=11)
    for n in ("preparing", "device_check", "in_progress"):
        d.arrow(boxes[n].s, (boxes[n].cx, 220), "", color="#b91c1c", dashed=True)
    d.text(390, 20, "terminal states: completed · failed · abandoned (SessionService.is_terminal)", 10.5, color="#475569")
    return d.svg()


@fig("admin_workflow", "Recruiter and candidate workflow across the product",
     "Swimlanes show who acts. The recruiter's choices (challenge configuration, difficulty layers, question bank) are inputs "
     "to the plan; the candidate never sees them. The reviewer acts on the locked report.",
     "frontend/src/pages/local/*, api/local.py, api/alan_review.py")
def _workflow():
    lanes = ["Recruiter / admin", "System (Alan)", "Candidate", "Reviewer"]
    d = D(780, 330)
    for i, l in enumerate(lanes):
        y = 10 + i * 78
        d.raw(f'<rect x="0" y="{y}" width="780" height="76" fill="{"#f8fafc" if i % 2 else "#ffffff"}" stroke="#e2e8f0"/>')
        d.text(8, y + 38, l, 10.5, anchor="start", weight="700", color="#334155")
    a = d.box(120, 22, 120, 50, "Create candidate", "browser", sub="profile, résumé, photo", size=10)
    b = d.box(260, 22, 130, 50, "Configure challenge", "browser", sub="track, bank, tuning", size=10)
    c = d.box(410, 22, 130, 50, "Assign + difficulty", "browser", sub="3 layers per candidate", size=10)
    p = d.box(410, 100, 130, 50, "Prepare session", "service", sub="M0 · chronology · M1", size=10)
    l = d.box(560, 100, 100, 50, "Live turns", "model", sub="M4 per answer", size=10)
    s = d.box(675, 100, 100, 50, "Post-session", "service", sub="M5 · report", size=10)
    st = d.box(410, 178, 130, 50, "Consent + devices", "browser", size=10)
    iv = d.box(560, 178, 100, 50, "Interview room", "browser", sub="speak · code", size=10)
    r = d.box(640, 256, 135, 50, "Review + dispose", "warn", sub="approve · reject · …", size=10)
    d.arrow(a.e, b.w_); d.arrow(b.e, c.w_); d.arrow(c.s, p.n)
    d.arrow(p.s, st.n); d.arrow(st.e, iv.w_); d.arrow(iv.n, l.s, "answer"); d.arrow(l.e, s.w_)
    d.arrow(s.s, (707, 256))
    return d.svg()


@fig("request_pipeline", "Request pipeline: from socket to JSON envelope",
     "Order of the layers one HTTP request passes. The size limit rejects bodies over 25 MB before reading them (413). "
     "Validation errors and AppError subclasses are turned into one error envelope by exception handlers in main.py.",
     "backend/alan/main.py _limit_request_size, exception handlers; api/auth.py; api/common.py")
def _pipeline():
    d = D(780, 250)
    steps = [("Uvicorn\nASGI", "ext"), ("size limit\nmiddleware", "risk"), ("CORS", "default"), ("router match\n/api/...", "api"),
             ("auth dependency\nJWT → user", "risk"), ("pydantic\nDTO parse", "api"), ("handler\n(sync → thread)", "service"),
             ("service +\ndb_session()", "service")]
    x = 10
    boxes = []
    for label, kind in steps:
        boxes.append(d.box(x, 40, 88, 60, label, kind, size=10))
        x += 96
    for a, b in zip(boxes, boxes[1:]):
        d.arrow(a.e, b.w_)
    err = d.box(200, 160, 380, 58, "exception handlers → {code, message, context}", "warn", sub="AppError → mapped status · RequestValidationError → 422 · unhandled → 500", size=10.5)
    for bx in (boxes[1], boxes[4], boxes[5], boxes[7]):
        d.arrow(bx.s, (min(max(bx.cx, 210), 570), 160), "", color="#b91c1c", dashed=True)
    d.text(390, 20, "happy path → JSON response; any raise → error envelope", 10.5, color="#475569")
    return d.svg()


@fig("event_loop_threads", "Sync handlers run on a thread pool beside the event loop",
     "FastAPI runs `def` handlers in a worker thread so blocking database, model and subprocess calls do not freeze the "
     "event loop. Alan's own worker threads (jobs, janitor, sweeper, warm-ups) are separate daemon threads in the same process.",
     "FastAPI/Starlette behaviour; backend/alan/queues.py start_workers; main.py _abandon_sweeper")
def _loop():
    d = D(780, 280)
    d.region(10, 10, 300, 260, "asyncio event loop (1 thread)", "api")
    d.box(30, 45, 260, 46, "accept + parse requests", "api", size=10.5)
    d.box(30, 105, 260, 46, "async def handlers / middleware", "api", size=10.5)
    d.box(30, 165, 260, 80, "await run_in_threadpool(handler)", "note", sub="loop keeps serving other sockets\nwhile the thread blocks", size=10.5)
    d.region(340, 10, 200, 260, "AnyIO thread pool", "service")
    for i in range(4):
        d.box(355, 45 + i * 52, 170, 40, f"sync handler {i + 1}", "service", size=10)
    d.region(570, 10, 200, 260, "Alan daemon threads", "store")
    for i, t in enumerate(["alan-job-0, alan-job-1", "technical-plans lane", "scorecards / resume lanes", "janitor · sweeper"]):
        d.box(582, 45 + i * 52, 176, 40, t, "store", size=9.5)
    d.arrow((290, 205), (355, 85), "offload", curve=20)
    return d.svg()


@fig("idempotent_answer", "Duplicate answer submission is absorbed (improved mode)",
     "A browser retry or double click sends the same answer twice. The per-session lease lock serialises the two requests; "
     "the second finds that the question it names (answersTurnId) is no longer open and gets the current question back "
     "instead of advancing the interview again.",
     "services/alan/orchestrator_service.py _advance_turn; locks.py held")
def _idem():
    return sequence([("Browser", "browser"), ("API", "api"), ("lock\nsession-advance", "store"), ("Orchestrator", "service"), ("DB", "store")], [
        (0, 1, "POST /turns (answersTurnId=T7)"),
        (0, 1, "POST /turns (same, retry)"),
        (1, 2, "held(): request 1 wins"),
        (1, 3, "advance once"),
        (3, 4, "insert answer, new question T8"),
        (2, 1, "release", "dash"),
        (1, 2, "request 2 acquires"),
        (1, 4, "latest interviewer turn?"),
        ("note", 1, 4, "open turn is T8 ≠ T7 → duplicate"),
        (1, 0, "200 {nextTurn: T8, duplicate: true}", "dash"),
    ], width=780)


@fig("er_core", "Core entities of one interview (simplified ER diagram)",
     "Crow's-foot notation reduced to labels: 1—N means one row on the left owns many on the right. Foreign keys are "
     "declared, but SQLite does not enforce them because the connection hook never sets PRAGMA foreign_keys=ON (architecture.md).",
     "backend/alan/models/alan/*.py, tech/models.py")
def _er():
    d = D(780, 430)
    sess = d.box(300, 170, 180, 70, "alan_interview_sessions", "store", sub="status · interview_type\nchallenge · user", size=10.5)
    ents = {
        "plan": (40, 20, "alan_interview_plans", "stages JSON · version"),
        "state": (300, 20, "alan_interview_states", "stage_idx · mode · tech_state"),
        "turns": (560, 20, "alan_interview_turns", "role · text · tts · timing"),
        "eval": (560, 120, "alan_turn_evaluations", "label · dims · answerScore"),
        "claims": (40, 120, "alan_claims", "category · importance"),
        "evid": (40, 240, "alan_evidence", "direction · quote"),
        "score": (560, 240, "alan_track_scores", "dimension · score"),
        "report": (560, 340, "alan_final_reports", "verdict · routing"),
        "jobs": (40, 340, "alan_local_jobs", "queue · status · attempts"),
        "snap": (300, 340, "alan_turn_state_snapshots", "state before an advance"),
    }
    bx = {k: d.box(x, y, 180, 56, t, "default", sub=s, size=10) for k, (x, y, t, s) in ents.items()}
    links = [("plan", "1—1"), ("state", "1—1"), ("turns", "1—N"), ("claims", "1—N"), ("evid", "1—N"), ("score", "1—N"),
             ("report", "1—1"), ("jobs", "1—N (subject_id)"), ("snap", "1—N")]
    for k, lab in links:
        b = bx[k]
        d.arrow(sess.toward(b.cx, b.cy), b.toward(sess.cx, sess.cy), lab, size=9)
    d.arrow(bx["turns"].s, bx["eval"].n, "1—1")
    d.arrow(bx["claims"].s, bx["evid"].n, "1—N")
    return d.svg()


@fig("btree", "A B+-tree index turns a scan into a short root-to-leaf walk",
     "Illustrative B+-tree with fan-out 4 over session ids. Looking up key 42 reads one page per level (3 here); a table "
     "scan reads every page. SQLite stores every table and index as a B-tree; the key values are made up.",
     "Supporting theory; SQLite file format documentation", size="")
def _btree():
    d = D(780, 260)
    root = d.box(320, 15, 140, 40, "17 | 42 | 71", "dark", size=11, mono=True)
    l2 = [d.box(40 + i * 185, 95, 140, 40, t, "default", size=10.5, mono=True) for i, t in enumerate(["5 | 11", "23 | 30 | 38", "48 | 55 | 63", "77 | 89"])]
    for b in l2:
        d.arrow(root.s, b.n, color="#94a3b8")
    leaves = ["1 3 5 8", "11 14", "17 20 23", "30 33 38", "42 45 48", "55 60", "63 66", "71 77 89"]
    lb = [d.box(10 + i * 96, 185, 88, 36, t, "store", size=9.5, mono=True) for i, t in enumerate(leaves)]
    for i, b in enumerate(lb):
        d.arrow(l2[min(i // 2, 3)].s, b.n, color="#cbd5e1")
    for a, b in zip(lb, lb[1:]):
        d.arrow(a.e, b.w_, color="#b45309")
    d.arrow(root.s, l2[2].n, "42 ≥ 42 → right of separator", color="#b91c1c")
    d.arrow(l2[2].at("s", 0.2), lb[4].n, "", color="#b91c1c")
    d.text(390, 245, "leaves are linked → range scans walk sideways (orange)", 10, color="#78350f")
    return d.svg()


@fig("wal", "SQLite write-ahead logging: one writer, many readers",
     "With journal_mode=WAL a writer appends pages to the -wal file and readers keep reading the last committed snapshot. "
     "A checkpoint copies WAL pages back into the database file. busy_timeout=30000 makes a second writer wait up to 30 s "
     "instead of failing at once.",
     "backend/alan/db.py _sqlite_pragmas; SQLite documentation (supporting theory)")
def _wal():
    d = D(780, 250)
    w = d.box(20, 30, 150, 50, "writer thread", "service", sub="db_session() commit", size=10.5)
    r1 = d.box(20, 110, 150, 44, "reader A", "browser", size=10.5)
    r2 = d.box(20, 170, 150, 44, "reader B", "browser", size=10.5)
    wal = d.box(300, 20, 230, 70, "alan.db-wal", "warn", sub="appended frames: P7' P3' P7'' [commit]", size=10.5)
    db = d.box(300, 140, 230, 80, "alan.db", "store", sub="B-tree pages P1 … Pn\n(last checkpoint)", size=10.5)
    d.arrow(w.e, wal.w_, "append")
    d.arrow(r1.e, db.at("w", 0.3), "read snapshot")
    d.arrow(r2.e, db.at("w", 0.75), "")
    d.arrow(r1.at("e", 0.2), wal.at("w", 0.8), "newest committed\nframe for a page", dashed=True, loff=(0, 10))
    ck = d.box(590, 80, 170, 60, "checkpoint", "note", sub="copy frames back,\nreset the WAL", size=10.5)
    d.arrow(wal.e, ck.n, "")
    d.arrow(ck.s, db.e, "", via=[(675, 180)])
    return d.svg()


@fig("optimistic_save", "Optimistic concurrency on resume drafts",
     "Two browser tabs edit revision 4. The first save wins and creates revision 5; the second still names base=4 and is "
     "rejected with 409 Conflict instead of silently overwriting. A 5-second lease lock (resume:<doc>) serialises the check "
     "and the write.",
     "services/resume/workspace.py save; locks.py held")
def _opt():
    return sequence([("Tab A", "browser"), ("Tab B", "browser"), ("API save()", "api"), ("resume_documents", "store")], [
        (0, 2, "PATCH content base=4"),
        (2, 3, "revision == 4? yes → write v5"),
        (2, 0, "200 revision 5", "dash"),
        (1, 2, "PATCH content base=4"),
        (2, 3, "revision == 4? no (5)"),
        (2, 1, "409 'This draft changed…'", "dash"),
        ("note", 1, 2, "Tab B reloads v5 and re-applies its edit"),
    ], width=780)


@fig("job_states", "Life of a durable job row",
     "A job is a row in alan_local_jobs. Workers move it waiting → active with one guarded UPDATE. A failure goes back to "
     "waiting with next_run_at = now + backoff·2^(attempt−1) until max_attempts, then failed. A restart or the janitor resets "
     "orphaned active rows without charging an attempt.",
     "backend/alan/queues.py claim_next, execute_job, reset_stale_active")
def _jobs():
    d = D(780, 270)
    w = d.box(40, 100, 130, 56, "waiting", "default", sub="next_run_at ≤ now?", size=11)
    a = d.box(320, 100, 130, 56, "active", "browser", sub="claim_token, locked_by", size=11)
    c = d.box(600, 40, 140, 50, "completed", "ok", size=11)
    f = d.box(600, 170, 140, 50, "failed", "risk", sub="attempts ≥ max", size=11)
    d.arrow(w.e, a.w_, "UPDATE … WHERE status='waiting'")
    d.arrow(a.at("e", 0.25), c.w_, "processor returns")
    d.arrow(a.at("e", 0.75), f.w_, "raise, last attempt")
    d.arrow(a.at("s", 0.3), w.at("s", 0.7), "raise → backoff", via=[(359, 215), (131, 215)])
    d.arrow(a.at("n", 0.4), w.at("n", 0.6), "stale/orphan reset (no attempt charged)", via=[(372, 60), (118, 60)], color="#b45309", dashed=True)
    d.arrow((20, 128), w.w_, "enqueue_job\n(job_id dedupe)", loff=(0, -22))
    return d.svg()


@fig("claim_race", "Two workers race for the same row; compare-and-set picks one",
     "Both workers read the same candidate id. Each issues UPDATE … SET status='active' WHERE id=? AND status='waiting'. "
     "The database applies the writes one after the other, so only one UPDATE matches a row (rowcount 1); the loser sees "
     "rowcount 0 and moves to the next candidate.",
     "backend/alan/queues.py claim_next")
def _race():
    return timeline(["worker alan-job-0", "worker alan-job-1", "database row J42"], [
        (0, 0, 2, "SELECT due ids", "browser"), (0, 3, 5, "UPDATE … waiting→active", "ok"), (0, 5.5, 9.5, "run processor", "service"),
        (1, 0.5, 2.5, "SELECT due ids", "browser"), (1, 4, 6, "UPDATE → rowcount 0", "risk"), (1, 6.5, 8.5, "try next id", "default"),
        (2, 0, 3, "waiting", "default"), (2, 3, 10, "active (token A)", "accent")], 10, unit="ms (illustrative)", ticks=1,
        marks=[(3, "A commits"), (4, "B's write finds status≠waiting")])


@fig("lease_lock", "Lease lock: insert to acquire, take over only after expiry",
     "held(name) first takes an in-process threading.Lock, then inserts a row into alan_locks (primary key = name). If the row "
     "exists, an UPDATE takes it over only when expires_at < now, so a crashed holder blocks others for at most lease_s.",
     "backend/alan/locks.py held, _try_acquire, _release")
def _lease():
    return sequence([("Process P1", "service"), ("alan_locks", "store"), ("Process P2", "service")], [
        (0, 1, "INSERT (name, P1, now+60s)"),
        (1, 0, "ok → holds lease", "dash"),
        (2, 1, "INSERT (name, P2, …)"),
        (1, 2, "IntegrityError (row exists)", "dash"),
        (2, 1, "UPDATE … WHERE expires_at < now"),
        (1, 2, "rowcount 0 → sleep 50 ms, retry", "dash"),
        ("note", 0, 0, "P1 crashes"),
        ("note", 0, 2, "60 s pass; lease expires"),
        (2, 1, "UPDATE … WHERE expires_at < now"),
        (1, 2, "rowcount 1 → P2 holds lease", "dash"),
    ], width=780)


@fig("fencing_token", "A late finisher cannot overwrite a re-claimed job",
     "Worker A stalls past the stale limit; the janitor resets the row and worker B claims it with a new token. When A finally "
     "finishes, its UPDATE includes WHERE claim_token = 'A' and matches nothing. The token works like a fencing token for "
     "the row (it is a random UUID, not a monotonic number).",
     "backend/alan/queues.py _finish, reset_stale_active")
def _fence():
    return timeline(["worker A", "janitor", "worker B", "row J42"], [
        (0, 0, 2, "claim A", "ok"), (0, 2, 13, "stalled processor", "warn"), (0, 13, 16, "finish WHERE token=A", "risk"),
        (1, 11, 12, "reset → waiting", "note"),
        (2, 12, 14, "claim B", "ok"), (2, 14, 18, "run", "service"), (2, 18, 20, "finish B", "ok"),
        (3, 0, 11, "active token=A", "accent"), (3, 11, 12, "waiting", "default"), (3, 12, 20, "active token=B → completed", "accent")],
        20, unit="minutes (illustrative)", ticks=2, marks=[(11, "stale limit (janitor reset)"), (16, "A's write matches 0 rows")])


@fig("worker_lanes", "Worker threads and the order in which they take jobs",
     "start_workers() starts the configured general workers plus reserved lanes, so a long scorecard or résumé job can never "
     "starve interview planning. Within a lane, improved mode orders by who is waiting: plans first, then the verdict, "
     "then other work, the narrative summary last.",
     "backend/alan/queues.py start_workers, claim_next (order by CASE)")
def _lanes():
    d = D(780, 300)
    d.region(10, 10, 360, 280, "Threads (one process)", "service")
    lanes = [("alan-job-0 … N-1", "general (no technical plans)"), ("alan-job-technical-plans", "technical plan jobs only"),
             ("alan-job-scorecards", "scorecard queue only"), ("alan-job-resume", "resume rewrite before analysis"), ("alan-job-janitor", "every 120 s: orphans, log purge")]
    for i, (n, s) in enumerate(lanes):
        d.box(25, 40 + i * 49, 330, 42, n, "service" if i < 4 else "store", sub=s, size=10)
    d.region(400, 10, 370, 280, "Priority within the general lane (improved mode)", "note")
    pr = [("0", "claim extraction / plan", "candidate is waiting"), ("1", "pre-session", ""), ("2", "post-session (verdict)", "reviewer waits"),
          ("3", "anything else", ""), ("4", "scorecard (narrative)", "nobody waits")]
    for i, (p, n, why) in enumerate(pr):
        d.box(415, 40 + i * 49, 40, 42, p, "dark", size=13)
        d.box(462, 40 + i * 49, 295, 42, n, "default", sub=why or " ", size=10)
    return d.svg()


@fig("continuation_seq", "Answer continuation: rolling back a premature advance",
     "The recogniser ended the turn during a thinking pause. The candidate resumes while Alan is still thinking; the browser "
     "re-submits the merged answer with supersedesAnswerToTurnId. The server deletes the half-answer turn and the unheard "
     "question, restores the state snapshot taken before that advance, and runs the brain once more.",
     "services/alan/answer_continuation.py; orchestrator_service._supersede_previous_answer")
def _cont():
    return sequence([("Candidate", "browser"), ("Room (browser)", "browser"), ("Orchestrator", "service"), ("Brain", "model"), ("DB", "store")], [
        (0, 1, "\"I'd first check the logs…\" (pause)"),
        (1, 2, "submit part 1"),
        (2, 4, "snapshot state S0"),
        (2, 3, "advance(part 1)"),
        (3, 2, "question Q* (not yet played)", "dash"),
        (0, 1, "\"…then compare with the replica\""),
        (1, 2, "submit merged, supersedes Q-prev"),
        ("group", "_supersede_previous_answer"),
        (2, 4, "delete half-answer turn + Q*"),
        (2, 4, "restore columns from S0"),
        ("end",),
        (2, 3, "advance(merged answer)"),
        (2, 1, "question Q (plays)", "dash"),
    ], width=780, row=28)


@fig("tech_phases", "Coding-section phases and their time budgets",
     "TechBrain moves a coding section through these phases. Percentages are PHASE_BUDGET_FRACTION of the section's minutes — "
     "per-phase time budgets that may overlap (they sum to 104 %), not shares of the section; 'problem' is the statement step, "
     "not one of CODING_PHASES; "
     "code and test are quiet phases where Alan speaks only for policy reasons (hint, time, idle check). M4 output is checked "
     "against allowed_actions for the current phase.",
     "tech/constants.py CODING_PHASES, PHASE_BUDGET_FRACTION, QUIET_PHASES; tech/policy.py")
def _phases():
    d = D(780, 230)
    ph = [("problem", "", "default"), ("clarify", "15 %", "browser"), ("approach", "22 %", "browser"), ("code", "45 %", "note"),
          ("test", "15 %", "note"), ("complexity", "7 %", "browser"), ("followup", "", "browser"), ("wrap", "", "ok")]
    d.region(296, 45, 186, 105, "quiet phases", "note")
    x = 10
    bxs = []
    for n, pct, k in ph:
        bxs.append(d.box(x, 70, 86, 56, n, k, sub=pct or " ", size=11))
        x += 96
    for a, b in zip(bxs, bxs[1:]):
        d.arrow(a.e, b.w_)
    d.arrow(bxs[4].at("s", 0.5), bxs[3].at("s", 0.5), "failing run → back to code", via=[(442, 175), (346, 175)])
    d.arrow(bxs[2].at("n", 0.3), bxs[1].at("n", 0.7), "candidate asks", via=[(222, 30), (166, 30)], color="#64748b", dashed=True)
    d.text(390, 210, "policy.tick() every ~5 s may add: hint · time check · idle check-in · point at failing test · move on", 10.5, color="#475569")
    return d.svg()


@fig("dep_graph", "Package dependency graph (imports between top-level areas)",
     "Edges point from importer to imported package, drawn from the module docstrings and imports read for this book. "
     "The two interview engines share the LLM client and persistence but not each other's logic.",
     "Static reading of backend/alan imports (engineering summary, not an exhaustive import graph)")
def _deps():
    d = D(780, 300)
    n = {
        "api": d.box(320, 10, 140, 40, "api", "api"),
        "svc": d.box(140, 90, 150, 40, "services/alan", "service"),
        "res": d.box(490, 90, 150, 40, "services/resume", "service"),
        "brain": d.box(40, 170, 150, 40, "services/alan/brain", "model"),
        "tech": d.box(230, 170, 120, 40, "tech", "model"),
        "llm": d.box(390, 170, 150, 40, "brain_llm_client", "model"),
        "q": d.box(580, 170, 150, 40, "queues · locks", "store"),
        "db": d.box(200, 250, 160, 40, "db · models", "store"),
        "cfg": d.box(420, 250, 160, 40, "config · security", "default"),
    }
    for a, b in [("api", "svc"), ("api", "res"), ("api", "tech"), ("svc", "brain"), ("svc", "tech"), ("svc", "q"), ("tech", "llm"),
                 ("brain", "llm"), ("res", "llm"), ("res", "q"), ("brain", "db"), ("tech", "db"), ("q", "db"), ("llm", "cfg"), ("svc", "db")]:
        A, B = n[a], n[b]
        d.arrow((A.cx, A.y + A.h), (B.cx, B.y), color="#64748b")
    return d.svg()


@fig("difficulty_layers", "Most-specific-wins resolution of the three difficulty layers",
     "For each layer the resolver walks its chain left to right and stops at the first value that is set. `auto` is resolved "
     "from the job description (years of experience first, then seniority words). The effective values are written back "
     "into the existing configuration keys, so planners need not know the layers exist.",
     "services/alan/difficulty_layers.py apply_layers; brain/interview_tuning.py infer_level_from_job_description")
def _diff():
    d = D(780, 250)
    chains = [
        ("interview", ["assignment.interview", "assignment.overall", "challenge interview_tuning.difficulty", "challenge overall"], "interview_tuning\n.difficulty"),
        ("coding", ["assignment.coding", "assignment.overall", "challenge technical_interview.target_level", "challenge overall"], "technical_interview\n.target_level"),
    ]
    for i, (name, steps, target) in enumerate(chains):
        y = 30 + i * 110
        d.text(40, y + 25, name, 12, weight="700", anchor="middle")
        x = 80
        prev = None
        for j, st in enumerate(steps):
            b = d.box(x, y, 130, 50, st.replace(" ", "\n", 1) if len(st) > 22 else st, "browser" if j < 2 else "default", size=9.5)
            if prev:
                d.arrow(prev.e, b.w_, "unset" if j == 1 else "", size=8.5)
            prev = b
            x += 142
        t = d.box(x + 2, y, 112, 50, target, "ok", size=9)
        d.arrow(prev.e, t.w_)
    d.text(390, 238, "blue = per candidate (alan_assignment_difficulty) · grey = per challenge (alan_configuration)", 10, color="#475569")
    return d.svg()
