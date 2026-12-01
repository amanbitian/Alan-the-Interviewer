---
id: storage
num: 4
part: "Backend and data foundations"
title: "Databases and storage: SQLite in WAL mode, indexes, transactions and backups"
labels: "{impl} SQLAlchemy 2 models, SQLite WAL, composite indexes, unique constraints, unit of work, additive column repair, optimistic save, online backup. {theory} B-trees, isolation levels. {alt} migrations tool, server database."
summary: "Alan stores 60 tables in one SQLite file in WAL mode with a 30 s busy timeout. db_session() is a unit of work that commits or rolls back. Composite indexes match the hot queries (job claim, turns by session). Schema changes are additive only. Resume drafts use optimistic concurrency; backups use SQLite's online backup API plus a media archive."
---

## A. Learning objectives

::: objectives
- Explain ACID and the isolation SQLite gives a WAL-mode writer and its readers.
- Compute B-tree height and the I/O saved by an index; choose a composite index for a query.
- Describe Alan's unit-of-work pattern and why `expire_on_commit=False` matters.
- Explain optimistic vs pessimistic concurrency with Alan's resume save and lease locks.
- Describe what `create_all` + `_add_missing_columns` can and cannot migrate.
- Plan a consistent backup of a live SQLite database plus its files.
:::

## B. Prerequisite knowledge

Tables, rows, primary and foreign keys; SQL `SELECT`, `UPDATE`, `WHERE`, `ORDER BY`. [[ch:backend]] explains where handlers open database sessions.

## C. First-principles explanation

**ACID.** A transaction is a group of reads and writes that the database treats as one unit. *Atomicity*: all or nothing. *Consistency*: constraints hold before and after. *Isolation*: concurrent transactions do not see each other's half-done work. *Durability*: a committed change survives a crash. These properties are what let Alan's job queue work without a broker: "move a row from waiting to active" is one atomic `UPDATE`.

**Why SQLite, and WAL.** SQLite is a library that stores a whole database in one file. There is no server to run, which suits a one-machine product. Its classic rollback journal blocks readers while a writer commits. In **write-ahead logging (WAL)** mode a writer appends changed pages to a separate `-wal` file; readers continue to read the last committed version (a snapshot) until they finish. Result: many readers and one writer at a time, readers never block the writer and the writer never blocks readers ([[fig:wal]]). Two writers still serialise; `busy_timeout=30000` makes the second wait up to 30 s instead of failing with "database is locked". When SQLite is the wrong choice: many machines writing concurrently, or sustained write rates where one writer lock becomes the bottleneck. Alan's `config` accepts a MySQL/PostgreSQL URL (dialect-aware code; driver not installed), but only SQLite has been validated.

**Isolation in practice.** SQLite transactions are *serializable*: the outcome equals some serial order, because there is only one writer at a time. The subtle point for Alan is the **check-then-act** pattern across *two* transactions (read in one `db_session`, write in another). Serializability of each transaction does not make the pair atomic. Alan closes such gaps with guarded `UPDATE … WHERE` statements (compare-and-set) or lease locks, never by trusting a previous read.

**Indexes and B-trees.** A table without an index is a heap you must scan. A B-tree (SQLite uses B+-trees for indexes) keeps keys sorted in pages with high fan-out, so a lookup reads one page per level ([[fig:btree]]). A *composite* index sorts by the first column, then the second, and serves queries that constrain a prefix of its columns.

**Optimistic vs pessimistic concurrency.** *Pessimistic*: take a lock before reading so nobody else can change the data (Alan's lease locks, [[ch:concurrency]]). *Optimistic*: read freely, and at write time check that nothing changed (a version number); on conflict, reject and let the user retry. Optimistic fits low-contention human edits; pessimistic fits short critical sections with real contention.

## D. Visual explanation

::: fig er_core

::: fig btree

::: fig wal

::: fig optimistic_save

## E. Mathematical foundations

**B-tree height.** For N keys and fan-out f (keys per page), the height is

::: eq btree
h = ⌈ log<sub>f</sub>(N) ⌉,  page reads per lookup ≈ h
:::

::: example Worked example: turns by session
Assume 2 million rows in `alan_interview_turns` {E} (≈ 30 turns × 66,000 interviews). The index `idx_turns_session(session_id, sequence_num)` stores a 36-byte UUID, a small integer and a row pointer, ≈ 50 bytes per entry; a 4 KiB SQLite page then holds f ≈ 80 entries {E}.

h = ⌈log<sub>80</sub>(2,000,000)⌉ = ⌈ln(2·10<sup>6</sup>)/ln 80⌉ = ⌈14.5/4.38⌉ = ⌈3.31⌉ = 4 page reads to find the first turn of a session, then a sideways walk over that session's ~30 entries (1–2 leaf pages).

Without the index: a full scan of ~2 M rows at maybe 20–40 rows per 4 KiB page ≈ 50,000–100,000 page reads. Ratio ≈ 10<sup>4</sup>. Limitation: real page fill and caching change the constants, never the logarithmic shape.
:::

**Retry/backoff cost** appears in [[ch:concurrency]]; **storage growth** of media and logs in [[ch:performance]].

## F. Algorithms and data structures

**Choosing the composite index for the job claim.** The worker's hot query is

```text
SELECT id FROM alan_local_jobs
WHERE status = 'waiting' AND next_run_at <= :now [AND queue …]
ORDER BY <priority CASE>, next_run_at, created_at LIMIT 10
```

`idx_alan_local_jobs_status_next_run(status, next_run_at)` puts equality first and range second — the rule *equality columns before the range column* — so the engine seeks to `status='waiting'` and reads `next_run_at` in order up to `now`. The priority `CASE` cannot use the index for ordering; with few due rows (tens) the in-memory sort is cheap. Complexity: O(log N + k log k) for N jobs and k due rows.

**Additive schema repair** (`_add_missing_columns`): for each mapped table that exists, compare the model's columns with the live columns reported by SQLAlchemy's inspector (on SQLite, `PRAGMA table_info`); for each missing column, emit `ALTER TABLE … ADD COLUMN` if it is nullable or has a server default, otherwise log a warning. O(T·C). It never drops, renames or retypes — exactly the operations that need data migration.

## G. Actual repository implementation

The whole database layer is one short file. The pragmas and the unit of work:

::: excerpt backend/alan/db.py | 28-58 | journal_mode=WAL

Key decisions in [[src:backend/alan/db.py#db_session]]:

- **Unit of work.** `with db_session() as s:` commits on normal exit, rolls back on any exception, always closes. Services follow the hosted build's "each repository call commits" habit.
- **`expire_on_commit=False`.** ORM objects keep their loaded attributes after commit, so code can read `session.status` after the block without a new query (and without a detached-instance error). The cost is possible staleness: the object shows what was true at commit time.
- **`autoflush=False`.** Queries inside a block do not implicitly flush pending changes; code calls `flush()` when it needs generated ids (as `workspace.save` does).
- **Foreign keys not enforced.** No `PRAGMA foreign_keys=ON` (stated in `architecture.md`), so orphaned rows are possible; deletes are written explicitly in code paths such as resume removal.

**Constraints that encode invariants.**

| Constraint | Table | Invariant |
|---|---|---|
| `uq_turns_session_seq (session_id, sequence_num)` | turns | no two turns share a position |
| `uq_alan_local_jobs_queue_key (queue, job_key)` | jobs | one job per key per queue (dedupe) |
| `uq_claims_session_claim (session_id, claim_id)` | claims | claim upserts stay single |
| `uq_local_turn_timing_turn (interviewer_turn_id)` | turn timing | one timing row per question (Round 8 race fix retries once) |
| `uq_tech_section (session_id, section_id)` | tech sections | one row per section |

The inventory found 119 `Index`/`UniqueConstraint`/`index=True` declarations across the models.

**Optimistic save.** [[src:backend/alan/services/resume/workspace.py#save]] compares the client's `base` revision with the stored one inside a short lease lock and raises `ConflictError` (409) on mismatch; a new version row is written with provenance per changed line ([[ch:resume]]).

**Backups.** [[src:backend/scripts/backup.py]] uses SQLite's online backup API (consistent while the server runs, WAL included) and tars the media tree, including `resume-originals/` since Round 13; old backups are pruned after `ALAN_BACKUP_RETENTION_DAYS` (default 14).

**File and object storage.** Media (recordings, TTS clips, face snapshots), résumé originals and the plan cache are files under `ALAN_DATA_DIR`. Browsers fetch media only through HMAC-signed, expiring URLs ([[ch:security]]). Résumé originals are content-addressed by SHA-256 to detect duplicate uploads (`_find_upload`).

## H. End-to-end worked example

A post-session job writes a report while a reviewer polls the session list.

1. Worker thread opens `db_session`, inserts evidence rows and track scores (appended to the WAL), commits. Duration: tens of milliseconds.
2. During that, the reviewer's `GET /api/alan/review/sessions` runs a read transaction. In WAL mode it reads the pre-commit snapshot and returns immediately; on its next poll it sees the new status.
3. Meanwhile the janitor thread tries `UPDATE alan_local_jobs …` (a second writer). It waits on the write lock (busy_timeout) for a few milliseconds and proceeds.
4. At night `scripts.backup` copies the database page by page with the online backup API; the copy is consistent even though workers keep writing.

## I. Architecture and design rationale

::: tcap db_alts | Storage options for a one-machine interviewer
| Criterion | SQLite WAL {impl} | PostgreSQL server {alt} | Document store {alt} |
|---|---|---|---|
| Operations | none (a file) | a service to run, tune, back up | a service |
| Concurrency | many readers, one writer | MVCC, many writers | per-document |
| Transactions | serializable | configurable isolation | limited multi-doc |
| JSON columns | JSON1 functions | jsonb + indexes | native |
| Migrations | additive repair only | Alembic-style tools | schemaless |
| Fit for Alan's load | writes are small and few per second | needed at multi-node scale | weak for relational reports |

{INF} SQLite was chosen for the local port because the hosted MySQL schema could be mirrored with `create_all` and the database backed up as one file; `README.md` documents MySQL support as unvalidated.

## J. Failure scenarios and edge cases

| Scenario | Behaviour | Weakness |
|---|---|---|
| Two writers | second waits ≤ 30 s, then "database is locked" | long write transactions would surface as errors |
| Crash mid-transaction | WAL replay discards the uncommitted frames | none (ACID) |
| Model gains a NOT NULL column without default | warning logged; queries on that column fail | needs a real migration |
| Snapshot sequence race | `seq = max + 1` without a unique constraint (architecture.md) | duplicate seq possible under concurrent snapshot posts |
| Orphaned rows | foreign keys not enforced | cleanup relies on code |

## K. Performance analysis

Measured: compact projections on the polling path brought the state-run lookup {{fact:bench_reads}} and activity loading from 8.05 to 1.09 ms (synthetic benchmark in `tools/benchmark_tech_reads.py`, documented in `docs/optimization-review.md`) {M}. The resume detail page's 13 queries were left as is by decision (Round 13). No database-level latency appears in the measured turn breakdowns; model time dominates by three orders of magnitude.

## L. Testing and verification

`test_gap_durable_jobs.py` (job rows across restarts), `test_locks.py` (lease takeover), `test_gap_stt_backup_metrics.py` (backup round trip including originals' hashes), `test_resume_workspace.py` (409 on stale base, provenance), `test_parity_entities.py` (Python models match the hosted entities). Missing: a test that forces two concurrent snapshot posts to expose the sequence race.

## M. Improvements and production considerations

{PROP} Enable `PRAGMA foreign_keys=ON` after a data audit; add a unique index on `(session_id, section_id, seq)` for code snapshots; introduce a migration tool before the first non-additive change; move media to object storage with lifecycle rules for retention.

## N. Common misconceptions

::: myth
**"WAL lets two writers commit at once."** No: WAL removes reader/writer blocking; writers still take turns.
:::

::: myth
**"Serializable transactions make my read-then-write safe."** Only if the read and the write are in the same transaction. Alan's guarded `UPDATE … WHERE status='waiting'` puts the check inside the write.
:::

## O. Key takeaways

::: takeaway
1. One SQLite file, WAL mode, 30 s busy timeout, explicit unit of work.
2. Composite indexes follow "equality before range" and match the hot queries.
3. Unique constraints encode invariants (turn order, job dedupe, one timing row).
4. Schema evolution is additive only; anything else needs a real migration.
5. Optimistic concurrency for human edits, lease locks for contended critical sections.
6. Backups: online backup API for the database plus a media archive.
:::

## P. Interview preparation

::: interview
**Q. How many page reads to find a session's turns with and without the index?** About 4 vs ~10<sup>5</sup> at 2 M rows (worked example above). Full treatment with index design: [[q:Q10]].

**Q. Why can SQLite be "serializable" yet Alan still needs compare-and-set?** Because a check in one transaction and an act in another are two transactions. [[q:Q11]] works it through.
:::

## Q. Practical laboratory

::: lab Lab 4 — read the query plan of the job claim
1. Copy the database first (never experiment on the live file): `python -m scripts.backup --dest %TEMP%\alanbk --no-media` from `backend`.
2. Open the copy with `sqlite3` and run `EXPLAIN QUERY PLAN SELECT id FROM alan_local_jobs WHERE status='waiting' AND next_run_at <= datetime('now') ORDER BY next_run_at LIMIT 10;`
3. Expected: `SEARCH alan_local_jobs USING INDEX idx_alan_local_jobs_status_next_run (status=? AND next_run_at<?)`.
4. Drop the index on the copy and repeat: the plan becomes `SCAN alan_local_jobs`.
5. Troubleshooting: if `sqlite3` is missing, use Python's `sqlite3` module and `cur.execute("EXPLAIN QUERY PLAN …").fetchall()`.
:::
