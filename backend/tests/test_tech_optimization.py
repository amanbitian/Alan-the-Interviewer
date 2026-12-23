"""Regression coverage for payload projections, seeding, and run admission."""
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.tech import brain, problem_bank, workspace
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot, TechProblem, TechProblemTest


@pytest.fixture
def storage(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    for table in (BuddyCodeRun.__table__, BuddyCodeSnapshot.__table__, TechProblem.__table__, TechProblemTest.__table__):
        table.create(engine)
    monkeypatch.setattr(db, 'SessionLocal', sessionmaker(bind=engine, expire_on_commit=False))
    yield engine
    engine.dispose()


def test_activity_preserves_streak_progress_and_latest_failure(storage):
    start = datetime(2026, 1, 1)
    with db.db_session() as s:
        for i, (passed, failed) in enumerate([(1, 1), (2, 0), (1, 1), (1, 1)]):
            s.add(BuddyCodeRun(session_id='s', section_id='a', kind='visible', language='python',
                passed=passed, failed=failed, total=2, created_at=start + timedelta(seconds=i),
                results=[{'idx': 0, 'passed': False, 'args': [i], 'actual': 0, 'expected': 1}]))
        s.add(BuddyCodeRun(session_id='s', section_id='a', kind='hidden', language='python', passed=99, created_at=start + timedelta(seconds=10)))
        s.add(BuddyCodeRun(session_id='other', section_id='a', kind='visible', language='python', passed=99))
        for seq, code, changed, observer in [(1, 'old', 10, {'progress': .2}), (2, '  new code  ', 2, None)]:
            s.add(BuddyCodeSnapshot(session_id='s', section_id='a', seq=seq, language='python', code=code,
                chars_added=changed, observer=observer, created_at=start + timedelta(seconds=seq)))
    activity = brain.load_activity('s', 'a', {'lastCandidateAt': 50}, {})
    assert activity['codeChars'] == 8
    assert activity['failingRunStreak'] == 2
    assert activity['lastProgressRunAt'] == brain._ms(start + timedelta(seconds=1))
    assert activity['lastMeaningfulChangeAt'] == brain._ms(start + timedelta(seconds=1))
    assert activity['observer'] == {'progress': .2}
    assert activity['lastRun']['failingArgs'] == [3]
    assert activity['lastSpeechAt'] == 50
    statements = []
    event.listen(storage, 'before_cursor_execute', lambda conn, cursor, statement, *args: statements.append(statement))
    latest = brain._latest_run('s', 'a')
    assert (latest.passed, latest.failed, latest.total) == (1, 1, 2)
    assert len(statements) == 1 and 'LIMIT' in statements[0]
    assert 'alan_code_runs.results' not in statements[0]


def test_empty_activity(storage):
    activity = brain.load_activity('missing', 'missing', {}, {})
    assert activity['codeChars'] == activity['failingRunStreak'] == 0
    assert activity['lastRun'] == {} and activity['observer'] is None
    assert brain._latest_run('missing', 'missing') is None


def test_seed_refresh_preserves_admin_edit_and_noop_is_one_read(storage):
    assert problem_bank.seed_problem_bank() > 0
    with db.db_session() as s:
        row = s.get(TechProblem, 'pair_sum')
        row.title = 'Admin version'
        row.extra = {'source': 'admin'}
    statements = []
    event.listen(storage, 'before_cursor_execute', lambda conn, cursor, statement, *args: statements.append(statement))
    assert problem_bank.seed_problem_bank() == 0
    assert len(statements) == 1
    assert problem_bank.load_problem('pair_sum')['title'] == 'Admin version'


def test_run_rejects_oversized_utf8_before_storage(monkeypatch):
    service = workspace.TechWorkspace()
    monkeypatch.setattr(workspace, 'tech_config', lambda: SimpleNamespace(max_code_bytes=3))
    monkeypatch.setattr(service, '_current_code_section', lambda *args: pytest.fail('oversized code reached storage'))
    with pytest.raises(workspace.BadRequestError):
        service.run_visible('s', 1, section_id='a', language='python', code='éé')
    assert service._last_run == {}


def test_concurrent_run_admission_is_atomic(monkeypatch):
    service = workspace.TechWorkspace()
    barrier = threading.Barrier(2)
    def guard(*args):
        barrier.wait(timeout=3)
        return None, {}, {'sectionId': 'a', 'problemId': 'p'}
    monkeypatch.setattr(service, '_current_code_section', guard)
    class Admitted(Exception):
        pass
    def inserted(*args):
        raise Admitted()
    monkeypatch.setattr(service, '_insert_snapshot', inserted)
    def run():
        try:
            service.run_visible('s', 1, section_id='a', language='python', code='pass')
        except (Admitted, workspace.TooManyRequestsError) as err:
            return type(err)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results.count(Admitted) == results.count(workspace.TooManyRequestsError) == 1
