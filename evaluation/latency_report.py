"""Per-part latency for every answer in a run, at p50 / p95 / p99.

  python evaluation/latency_report.py --db data/eval-x/alan.db [--sessions data/eval-x/sessions.json] [--out report.json]

Parts, per candidate answer (live turns only):
  transcription     Whisper time for a spoken answer       alan_local_turn_timings.stt_latency_ms
  queue             time live model calls waited            alan_llm_calls.queue_ms (sum per answer)
  inference         time live model calls ran               alan_llm_calls.latency_ms (sum per answer)
  orchestration     server time outside the model calls    brain_processing_duration_ms - queue - inference
  server total      from answer received to reply ready     brain_processing_duration_ms
  end-of-answer     browser waiting for the answer to end   alan_local_turn_timings.end_of_speech_wait_ms
  speech start      browser voice starting                  alan_local_turn_timings.speech_start_delay_ms
  silence           candidate's last word to Buddy's first   alan_local_turn_timings.total_silence_ms

The last three exist only for interviews run in a real browser; synthetic runs
(run_live.py, load_test.py) leave them empty. Read-only on the database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

LIVE_CALLS = ("m4_domain", "m4_evaluator_fast", "dynamic_followup", "m4_tech", "tech_hint", "classification",
              "tone_check", "m4_liveness")


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, round(p / 100 * len(v) + 0.5) - 1))]


def summary(values):
    values = [v for v in values if v is not None]
    return {"n": len(values), "p50": pct(values, 50), "p95": pct(values, 95), "p99": pct(values, 99),
            "max": max(values) if values else None}


def per_answer(db: sqlite3.Connection, session_ids: list[str]) -> list[dict]:
    rows = []
    for sid in session_ids:
        turns = db.execute("select id, role, created_at, brain_processing_duration_ms from alan_interview_turns "
                           "where session_id=? order by sequence_num", (sid,)).fetchall()
        calls = db.execute("select call_type, created_at, latency_ms, queue_ms from alan_llm_calls where session_id=? "
                           "order by created_at", (sid,)).fetchall()
        timings = {r[0]: r[1:] for r in db.execute(
            "select candidate_turn_id, stt_latency_ms, end_of_speech_wait_ms, speech_start_delay_ms, total_silence_ms "
            "from alan_local_turn_timings where session_id=?", (sid,))}
        last_buddy_at = None
        pending = None
        for tid, role, created, brain_ms in turns:
            if role == "candidate":
                pending = (tid, brain_ms)
                continue
            if pending and last_buddy_at:
                window = [c for c in calls if last_buddy_at < c[1] <= created and c[0] in LIVE_CALLS]
                queue = sum((c[3] or 0) for c in window)
                inference = sum((c[2] or 0) for c in window)
                t = timings.get(pending[0]) or (None, None, None, None)
                rows.append({"session": sid, "serverTotal": pending[1], "queue": queue, "inference": inference,
                             "orchestration": max(0, (pending[1] or 0) - queue - inference) if pending[1] is not None else None,
                             "modelCalls": len(window), "transcription": t[0], "endOfAnswer": t[1],
                             "speechStart": t[2], "silence": t[3]})
            pending = None
            last_buddy_at = created
    return rows


def report(db_path: str, session_ids: list[str] | None = None) -> dict:
    db = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    if not session_ids:
        session_ids = [r[0] for r in db.execute("select id from alan_interview_sessions")]
    rows = per_answer(db, session_ids)
    parts = ("transcription", "queue", "inference", "orchestration", "serverTotal", "endOfAnswer", "speechStart", "silence")
    out = {"answers": len(rows), "parts": {p: summary([r[p] for r in rows]) for p in parts}}
    by_call = defaultdict(lambda: {"latency": [], "queue": []})
    for ct, lat, q in db.execute("select call_type, latency_ms, queue_ms from alan_llm_calls where session_id in (%s)"
                                 % ",".join("?" * len(session_ids)), session_ids):
        by_call[ct]["latency"].append(lat)
        by_call[ct]["queue"].append(q)
    out["modelCalls"] = {ct: {"inference": summary(v["latency"]), "queue": summary(v["queue"])} for ct, v in sorted(by_call.items())}
    return out


def print_table(r: dict, title: str = "") -> None:
    print(f"\n{title} ({r['answers']} answers)\n| Part | n | p50 ms | p95 ms | p99 ms | max ms |\n|---|---|---|---|---|---|")
    for part, s in r["parts"].items():
        print(f"| {part} | {s['n']} | {s['p50']} | {s['p95']} | {s['p99']} | {s['max']} |")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--sessions", help="sessions.json from run_live.py (scenario id -> session id)")
    ap.add_argument("--out")
    args = ap.parse_args()
    ids = None
    if args.sessions:
        data = json.loads(Path(args.sessions).read_text(encoding="utf-8"))
        ids = [v for v in (data.values() if isinstance(data, dict) else (d.get("sessionId") for d in data)) if v]
    r = report(args.db, ids)
    print_table(r, Path(args.db).name)
    if args.out:
        Path(args.out).write_text(json.dumps(r, indent=1), encoding="utf-8")
