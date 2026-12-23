"""Offline, disposable SQLite comparison with the archived pre-change code.
Run: .venv/bin/python tools/benchmark_tech_reads.py
This measures DB helpers, not end-to-end voice or model latency.
"""
import importlib.util
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from buddy import db
from buddy.tech import brain
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot

spec = importlib.util.spec_from_file_location('previous_tech_brain', ROOT / 'docs/history/pre-optimization-2026-10-31/backend/buddy/tech/brain.py')
previous = importlib.util.module_from_spec(spec)
spec.loader.exec_module(previous)


def measure(fn, repeats=50):
    fn()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    return {'median_ms': round(statistics.median(samples), 3), 'p95_ms': round(samples[int(.95 * (len(samples) - 1))], 3)}


def main():
    original_factory = db.SessionLocal
    with tempfile.TemporaryDirectory(prefix='buddy-read-benchmark-') as tmp:
        engine = create_engine(f'sqlite:///{tmp}/bench.db')
        for table in (BuddyCodeRun.__table__, BuddyCodeSnapshot.__table__):
            table.create(engine)
        db.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
        try:
            start = datetime(2026, 1, 1)
            with db.db_session() as s:
                for i in range(100):
                    s.add(BuddyCodeRun(session_id='bench', section_id='coding_1', kind='visible', language='python',
                        passed=i % 3, failed=1, total=3, created_at=start + timedelta(seconds=i),
                        results=[{'idx': j, 'passed': False, 'args': ['x' * 1000], 'actual': 'y' * 1000, 'expected': 'z' * 1000} for j in range(10)]))
                for i in range(40):
                    s.add(BuddyCodeSnapshot(session_id='bench', section_id='coding_1', seq=i + 1, language='python',
                        code='x' * 60000, chars_added=10, created_at=start + timedelta(seconds=i)))
            args = ('bench', 'coding_1')
            old_activity = lambda: previous.load_activity(*args, {}, {})
            new_activity = lambda: brain.load_activity(*args, {}, {})
            assert old_activity() == new_activity(), 'Activity semantics changed'
            result = {'fixture': {'snapshots': 40, 'code_bytes_per_snapshot': 60000, 'runs': 100,
                      'cases_per_run': 10, 'repetitions': 50, 'storage': 'temporary SQLite'},
                      'activity_identical': True,
                      'state_run_lookup': {'before': measure(lambda: previous._section_runs(*args)), 'after': measure(lambda: brain._latest_run(*args))},
                      'load_activity': {'before': measure(old_activity), 'after': measure(new_activity)}}
            print(json.dumps(result, indent=2))
        finally:
            db.SessionLocal = original_factory
            engine.dispose()


if __name__ == '__main__':
    main()
