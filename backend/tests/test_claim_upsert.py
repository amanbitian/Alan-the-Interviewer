"""VE-5277 — claim / timeline-node / timeline-issue upserts.

Upstream replaced `repo.save(rows)` with
`repo.createQueryBuilder().insert().values(rows).orUpdate([...]).execute()` in
`ClaimExtractionService.ts` (claims, timeline nodes) and
`ChronologyEngineService.ts` (timeline issues): extraction jobs for one session
can overlap, and a second insert on the same `(session_id, claim_id)` /
`(session_id, node_id)` / `(session_id, issue_id)` key must refresh the row
instead of failing the whole extraction. The existing row keeps its id and
every column that is not in the `orUpdate` list.

Runs on a private temp SQLite DB (the real statements execute); the MySQL
statement is checked by compiling what the same code builds for that dialect.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# The exact `orUpdate([...])` column lists of the TS sources.
CLAIM_UPDATE_COLUMNS = [
    "category", "subtype", "claim_text", "normalized", "source_origin", "source_field", "source_text",
    "importance", "verification_strategy", "updated_at",
]
NODE_UPDATE_COLUMNS = ["type", "label", "start_date", "end_date"]
ISSUE_UPDATE_COLUMNS = ["type", "severity", "description", "related_node_ids"]


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("buddy-claim-upsert")
    saved_env = {k: os.environ.get(k) for k in ("BUDDY_DATA_DIR",)}
    os.environ["BUDDY_DATA_DIR"] = str(tmp)

    from sqlalchemy import create_engine

    import buddy.db as _db
    from buddy.config import get_properties
    from buddy.container import Container

    get_properties.cache_clear()
    saved_engine = _db.engine
    engine = create_engine(
        f"sqlite:///{tmp / 'alan.db'}", future=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    _db.engine = engine
    _db.SessionLocal.configure(bind=engine)
    _db.init_db()
    saved_instances = dict(Container._instances)
    Container.reset()
    try:
        yield SimpleNamespace(tmp=tmp, engine=engine)
    finally:
        Container.reset()
        Container._instances.update(saved_instances)
        _db.engine = saved_engine
        _db.SessionLocal.configure(bind=saved_engine)
        engine.dispose()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_properties.cache_clear()


_tc = [5000]


def _make_session(raw_profile: dict | None = None, challenge_id: int = 1) -> str:
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession, BuddyProfileSnapshot
    from buddy.models.platform import Dv2ChallengeSubmit, Dv2TrackChallenge

    _tc[0] += 1
    sid = str(uuid.uuid4())
    with db_session() as s:
        sub = Dv2ChallengeSubmit(user_id=1, challenge_id=challenge_id)
        s.add(sub)
        s.flush()
        s.add(Dv2TrackChallenge(track_challenge_id=_tc[0], user_id=1, challenge_id=challenge_id, submit_id=sub.submit_id))
        snap = BuddyProfileSnapshot(user_id=1, source_types=["resume"], raw_profile=raw_profile or {}, checksum=uuid.uuid4().hex)
        s.add(snap)
        s.flush()
        s.add(
            BuddyInterviewSession(
                id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=sub.submit_id,
                track_challenge_id=_tc[0], status="created",
            )
        )
    return sid


def _rows(model, sid: str, order):
    from sqlalchemy import select

    from buddy.db import db_session

    with db_session() as s:
        return list(s.scalars(select(model).where(model.session_id == sid).order_by(order)).all())


def _claims(sid):
    from buddy.models.buddy import BuddyClaim

    return _rows(BuddyClaim, sid, BuddyClaim.claim_id)


def _nodes(sid):
    from buddy.models.buddy import BuddyTimelineNode

    return _rows(BuddyTimelineNode, sid, BuddyTimelineNode.node_id)


def _issues(sid):
    from buddy.models.buddy import BuddyTimelineIssue

    return _rows(BuddyTimelineIssue, sid, BuddyTimelineIssue.issue_id)


def _service():
    """ClaimExtractionService without its collaborators (the persist helpers use none)."""
    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService

    return ClaimExtractionService.__new__(ClaimExtractionService)


def _claim(claim_id: str, **over) -> dict:
    base = {
        "claim_id": claim_id,
        "category": "employment",
        "subtype": "role",
        "claim_text": f"text of {claim_id}",
        "normalized": {"company": "Acme", "title": "Engineer"},
        "source_origin": "resume",
        "source_field": "experiences[0]",
        "source_text": "Engineer at Acme",
        "importance": "high",
        "verification_strategy": {"requires_manual_followup_if_unclear": True},
    }
    base.update(over)
    return base


# ── the unique keys the upsert relies on ─────────────────────────────────────
def test_models_declare_the_unique_keys_the_upsert_targets(db):
    from buddy.models.buddy import BuddyClaim, BuddyTimelineIssue, BuddyTimelineNode
    from buddy.repositories.buddy.buddy_claim_repository import BuddyClaimRepository
    from buddy.repositories.buddy.buddy_timeline_issue_repository import BuddyTimelineIssueRepository
    from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository

    assert BuddyClaimRepository()._unique_key_columns() == ["session_id", "claim_id"]
    assert BuddyTimelineNodeRepository()._unique_key_columns() == ["session_id", "node_id"]
    assert BuddyTimelineIssueRepository()._unique_key_columns() == ["session_id", "issue_id"]
    # None of the updated columns is part of a key or the primary key.
    for model, cols, repo in (
        (BuddyClaim, CLAIM_UPDATE_COLUMNS, BuddyClaimRepository()),
        (BuddyTimelineNode, NODE_UPDATE_COLUMNS, BuddyTimelineNodeRepository()),
        (BuddyTimelineIssue, ISSUE_UPDATE_COLUMNS, BuddyTimelineIssueRepository()),
    ):
        table = model.__table__
        assert all(c in table.c for c in cols)
        assert not set(cols) & ({"id", "created_at"} | set(repo._unique_key_columns()))


# ── claims ───────────────────────────────────────────────────────────────────
def test_persisting_the_same_claims_twice_updates_in_place(db):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyClaim

    sid = _make_session()
    svc = _service()
    svc._persist_claims(sid, [_claim("clm_employment_01"), _claim("clm_education_01", category="education")])
    first = {c.claim_id: c for c in _claims(sid)}
    assert set(first) == {"clm_employment_01", "clm_education_01"}

    # The interview / scoring pipeline fills these in between the two runs.
    with db_session() as s:
        row = s.get(BuddyClaim, first["clm_employment_01"].id)
        row.status = "verified"
        row.score = 4
        row.confidence = Decimal("0.875")
        row.followup_questions = ["Which team?"]
        row.external_verification_recommended = 1
        # Make the clock difference visible whatever the timer resolution.
        row.updated_at = row.updated_at - timedelta(hours=1)
        row.created_at = row.created_at - timedelta(hours=1)
    before = {c.claim_id: c for c in _claims(sid)}

    # Second, overlapping extraction: same ids, different content, one new claim.
    svc._persist_claims(
        sid,
        [
            _claim(
                "clm_employment_01",
                category="project",
                subtype="ownership",
                claim_text="rewritten",
                normalized={"company": "Acme Corp"},
                source_origin="linkedin",
                source_field=None,
                source_text=None,
                importance="low",
                verification_strategy=None,
            ),
            _claim("clm_education_01", category="education"),
            _claim("clm_credential_01", category="credential"),
        ],
    )
    after = {c.claim_id: c for c in _claims(sid)}
    assert set(after) == {"clm_employment_01", "clm_education_01", "clm_credential_01"}

    emp = after["clm_employment_01"]
    # The row is the SAME row…
    assert emp.id == first["clm_employment_01"].id
    assert after["clm_education_01"].id == first["clm_education_01"].id
    assert emp.created_at == before["clm_employment_01"].created_at
    # …with exactly the orUpdate columns refreshed (NULLs included)…
    assert (emp.category, emp.subtype, emp.claim_text, emp.normalized, emp.source_origin, emp.importance) == (
        "project", "ownership", "rewritten", {"company": "Acme Corp"}, "linkedin", "low",
    )
    assert emp.source_field is None and emp.source_text is None and emp.verification_strategy is None
    assert emp.updated_at > before["clm_employment_01"].updated_at
    # …and the interview / scoring fields untouched.
    assert (emp.status, emp.score, emp.confidence, emp.followup_questions, emp.external_verification_recommended) == (
        "verified", 4, Decimal("0.875"), ["Which team?"], 1,
    )
    # A brand-new claim is a plain insert with the column defaults.
    new = after["clm_credential_01"]
    assert new.id not in {c.id for c in first.values()} and new.status is None and new.score is None
    assert new.external_verification_recommended == 0 and new.created_at is not None and new.updated_at is not None


def test_empty_inputs_write_nothing(db):
    sid = _make_session()
    svc = _service()
    svc._persist_claims(sid, [])
    svc._upsert_claim_rows([])
    svc._persist_timeline_nodes(sid, [])
    svc._persist_timeline_nodes(sid, [{"node_id": "n1", "type": "employment", "label": "x", "start_date": None}])
    assert _claims(sid) == [] and _nodes(sid) == []


def test_fallback_heuristic_claims_can_be_extracted_twice(db):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyClaim

    sid = _make_session()
    svc = _service()
    text = "Engineer at Acme 2019-2023, then Lead at Globex 2023 to present"
    svc._extract_fallback_claims(sid, text)
    first = _claims(sid)
    assert [c.claim_id for c in first] == ["clm_employment_fb01", "clm_employment_fb02"]
    assert [c.confidence for c in first] == [Decimal("0.4"), Decimal("0.4")]
    assert all(c.source_origin == "heuristic" and c.importance == "medium" for c in first)

    with db_session() as s:
        s.get(BuddyClaim, first[0].id).confidence = Decimal("0.9")

    # A different text maps different ranges onto the same fb01/fb02 ids.
    svc._extract_fallback_claims(sid, "2011 - 2015 MIT; 2015–2019 Initech")
    second = _claims(sid)
    assert [c.id for c in second] == [c.id for c in first]
    assert [c.claim_text for c in second] == ["2011 - 2015", "2015–2019"]
    assert second[0].normalized == {"raw": "2011 - 2015", "start": "2011", "end": "2015"}
    # `confidence` is inserted but NOT in the orUpdate list → the existing value stays.
    assert second[0].confidence == Decimal("0.9") and second[1].confidence == Decimal("0.4")


# ── timeline nodes ───────────────────────────────────────────────────────────
def test_timeline_nodes_are_upserted_on_session_and_node_id(db):
    sid = _make_session()
    other = _make_session()
    svc = _service()
    nodes = [
        {"node_id": "node_employment_01", "type": "employment", "label": "Engineer at Acme", "start_date": "2019-01", "end_date": "2021-06"},
        {"node_id": "node_education_01", "type": "education", "label": "BSc at MIT", "start_date": "2011-09", "end_date": None},
    ]
    svc._persist_timeline_nodes(sid, nodes)
    svc._persist_timeline_nodes(other, nodes)  # same node ids, another session: no collision
    first = {n.node_id: n for n in _nodes(sid)}

    svc._persist_timeline_nodes(
        sid,
        [
            {"node_id": "node_employment_01", "type": "freelance", "label": "Contractor at Acme", "start_date": "2019-03", "end_date": None},
            {"node_id": "node_employment_02", "type": "employment", "label": "Lead at Globex", "start_date": "2021-07", "end_date": "2024-01"},
            # No start_date → dropped before the write (column is NOT NULL).
            {"node_id": "node_credential_01", "type": "credential", "label": "AWS SAA", "start_date": ""},
        ],
    )
    after = {n.node_id: n for n in _nodes(sid)}
    assert set(after) == {"node_employment_01", "node_education_01", "node_employment_02"}
    n1 = after["node_employment_01"]
    assert n1.id == first["node_employment_01"].id
    assert (n1.type, n1.label, n1.start_date, n1.end_date) == ("freelance", "Contractor at Acme", "2019-03", None)
    assert after["node_education_01"].id == first["node_education_01"].id
    assert after["node_education_01"].label == "BSc at MIT"
    # The other session's rows were not touched.
    assert {n.node_id: n.label for n in _nodes(other)} == {
        "node_employment_01": "Engineer at Acme", "node_education_01": "BSc at MIT",
    }


# ── chronology issues ────────────────────────────────────────────────────────
def test_chronology_analysis_can_run_twice_and_keeps_issue_ids(db):
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyRiskFlag, BuddyTimelineNode
    from buddy.services.buddy.chronology_engine_service import ChronologyEngineService

    sid = _make_session()
    _service()._persist_timeline_nodes(
        sid,
        [
            # Two full-time employments overlapping by years + a long gap before the third.
            {"node_id": "node_employment_01", "type": "employment", "label": "Engineer at Acme", "start_date": "2015-01", "end_date": "2019-12"},
            {"node_id": "node_employment_02", "type": "employment", "label": "Engineer at Globex", "start_date": "2016-01", "end_date": "2018-12"},
            {"node_id": "node_employment_03", "type": "employment", "label": "Lead at Initech", "start_date": "2022-06", "end_date": "2024-01"},
        ],
    )
    chronology = ChronologyEngineService()
    returned_first = chronology.analyze(sid)
    first = _issues(sid)
    assert first, "the fixture timeline must produce at least one issue"
    assert sorted(i.issue_id for i in returned_first) == [i.issue_id for i in first]

    # Second run (the resume path of extract_claims, or an overlapping job):
    # same issue ids → must not raise on uq_timeline_issues_session_id.
    with db_session() as s:
        node = s.scalars(
            select(BuddyTimelineNode).where(
                BuddyTimelineNode.session_id == sid, BuddyTimelineNode.node_id == "node_employment_02"
            )
        ).first()
        node.label = "Senior Engineer at Globex Intl"
    returned_second = chronology.analyze(sid)
    second = _issues(sid)
    assert [(i.issue_id, i.id) for i in second] == [(i.issue_id, i.id) for i in first]
    assert len(returned_second) == len(second)
    # The refreshed columns reflect the second run's rows.
    by_id = {i.issue_id: i for i in returned_second}
    for row in second:
        fresh = by_id[row.issue_id]
        assert (row.type, row.severity, row.description, row.related_node_ids) == (
            fresh.type, fresh.severity, fresh.description, fresh.related_node_ids,
        )
    # High-severity issues surface as risk flags: replaced, not duplicated.
    high = [i for i in second if i.severity == "high"]
    with db_session() as s:
        flags = s.scalars(
            select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == sid)
        ).all()
    assert len(flags) == len(high)


# ── the whole job, twice ─────────────────────────────────────────────────────
RESUME = {
    "roleApplied": "Data Scientist",
    "parsedResume": {
        "full_name": "Ada Lovelace",
        "experiences": [
            {"company": "Acme", "title": "Senior Engineer", "starts_at": {"year": 2015, "month": 1},
             "ends_at": {"year": 2019, "month": 12}, "description": "Grew revenue 35% across 3 regions"},
            {"company": "Globex", "title": "Engineer", "starts_at": {"year": 2016, "month": 1},
             "ends_at": {"year": 2018, "month": 12}},
        ],
        "education": [{"school": "MIT", "degree_name": "BSc", "starts_at": {"year": 2011}, "ends_at": {"year": 2015}}],
        "certifications": [{"name": "AWS SAA", "authority": "Amazon"}],
    },
}
LEGACY_PLAN = {
    "candidateName": "Ada", "role": "Engineer", "openingMessage": "Hi Ada.", "closingMessage": "Thanks.",
    "stages": [
        {"stageId": "opening", "stageLabel": "Welcome", "stageType": "openingClosing", "targetClaim": None,
         "depthBudget": 0, "primaryQuestion": "Where are you based?", "branches": {}},
        {"stageId": "employment0", "stageLabel": "Acme", "stageType": "substantive", "targetClaim": "Acme",
         "depthBudget": 2, "primaryQuestion": "Tell me about Acme.", "branches": {"ifTooGeneric": "Specifics?"}},
        {"stageId": "closing", "stageLabel": "Wrap", "stageType": "openingClosing", "targetClaim": None,
         "depthBudget": 0, "primaryQuestion": "Anything to add?", "branches": {}},
    ],
}


class _FakeBrain:
    def __init__(self) -> None:
        self.calls: list = []

    def call(self, args):
        self.calls.append(args)
        return SimpleNamespace(
            text=json.dumps(LEGACY_PLAN), usage=SimpleNamespace(inputTokens=100, outputTokens=50), latencyMs=42
        )


def test_running_extraction_twice_for_one_session_does_not_raise_and_keeps_row_ids(db, caplog):
    from buddy.container import Container
    from buddy.db import db_session
    from buddy.models.buddy import BuddyBrainPrompt
    from buddy.models.platform import Dv2Challenge
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

    with db_session() as s:
        s.add(Dv2Challenge(challenge_id=77, challenge_type_id=1, challenge_name="general", alan_configuration={}))
        for key in ("m0_claim_extractor", "m1_plan"):
            s.add(BuddyBrainPrompt(prompt_key=key, category="system_prompt", version="1", content=f"SYS:{key}", is_active=1))
    Container.set(BrainLlmClient, _FakeBrain())

    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService

    svc = ClaimExtractionService()
    sid = _make_session(RESUME, challenge_id=77)

    svc.extract_claims(sid)
    claims1, nodes1, issues1 = _claims(sid), _nodes(sid), _issues(sid)
    assert claims1 and nodes1 and issues1, (len(claims1), len(nodes1), len(issues1))

    # 1) The queue runs the same job again: extraction resumes downstream and
    #    re-runs the chronology on the same issue ids. Nothing may fail quietly.
    with caplog.at_level("WARNING"):
        svc.extract_claims(sid)
    assert "chronology re-run failed" not in caplog.text, caplog.text

    # 2) Two jobs overlapped (both saw "no claims yet"): the second one's
    #    deterministic persist runs on top of the first one's rows.
    normalized = svc.turing_normalizer.normalize(RESUME)
    svc._persist_claims(sid, normalized["llmShapeClaims"])
    svc._persist_timeline_nodes(sid, normalized["llmShapeTimelineNodes"])
    svc.chronology.analyze(sid)

    claims2, nodes2, issues2 = _claims(sid), _nodes(sid), _issues(sid)
    assert [(c.claim_id, c.id, c.created_at) for c in claims2] == [(c.claim_id, c.id, c.created_at) for c in claims1]
    assert [(n.node_id, n.id) for n in nodes2] == [(n.node_id, n.id) for n in nodes1]
    assert [(i.issue_id, i.id) for i in issues2] == [(i.issue_id, i.id) for i in issues1]
    # Same content in, same content out.
    assert [(c.category, c.subtype, c.claim_text, c.normalized) for c in claims2] == [
        (c.category, c.subtype, c.claim_text, c.normalized) for c in claims1
    ]
    assert all(c2.updated_at >= c1.updated_at for c1, c2 in zip(claims1, claims2))


# ── dialects ─────────────────────────────────────────────────────────────────
class _CapturingSession:
    def __init__(self, dialect: str) -> None:
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.executed: list = []

    def execute(self, stmt, params=None):
        self.executed.append((stmt, params))


def _claim_entity(sid: str):
    from buddy.models.buddy import BuddyClaim

    return BuddyClaim(
        id=str(uuid.uuid4()), session_id=sid, claim_id="clm_employment_01", category="employment", subtype="role",
        claim_text="t", normalized={"a": 1}, source_origin="resume", importance="high",
        updated_at=datetime(2026, 11, 1, 10, 0, 0),
    )


def test_mysql_gets_on_duplicate_key_update_with_the_same_columns(db):
    from sqlalchemy.dialects import mysql

    from buddy.repositories.buddy.buddy_claim_repository import BuddyClaimRepository

    fake = _CapturingSession("mysql")
    BuddyClaimRepository().insert_or_update(fake, [_claim_entity("s1")], CLAIM_UPDATE_COLUMNS)
    ((stmt, params),) = fake.executed
    sql = " ".join(str(stmt.compile(dialect=mysql.dialect())).split())
    assert sql.startswith("INSERT INTO alan_claims (")
    tail = sql.split("ON DUPLICATE KEY UPDATE", 1)[1]
    assert [part.split("=")[0].strip() for part in tail.split(",")] == CLAIM_UPDATE_COLUMNS
    assert all(f"{c} = VALUES({c})" in tail for c in CLAIM_UPDATE_COLUMNS)
    # Only what the entity carries is sent; `id` rides along for the INSERT and is never updated.
    assert set(params[0]) == {
        "id", "session_id", "claim_id", "category", "subtype", "claim_text", "normalized", "source_origin",
        "importance", "updated_at",
    }


def test_sqlite_and_postgresql_get_on_conflict_do_update_on_the_unique_key(db):
    from sqlalchemy.dialects import postgresql, sqlite

    from buddy.models.buddy import BuddyTimelineIssue, BuddyTimelineNode
    from buddy.repositories.buddy.buddy_timeline_issue_repository import BuddyTimelineIssueRepository
    from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository

    node = BuddyTimelineNode(id="n-1", session_id="s1", node_id="node_employment_01", type="employment",
                            label="x", start_date="2019-01", end_date=None)
    issue = BuddyTimelineIssue(id="i-1", session_id="s1", issue_id="iss_overlap_01", type="overlapping_employment",
                              severity="high", description="d", related_node_ids=["a", "b"])
    for name, dialect in (("sqlite", sqlite.dialect()), ("postgresql", postgresql.dialect())):
        for repo, row, key, cols in (
            (BuddyTimelineNodeRepository(), node, "(session_id, node_id)", NODE_UPDATE_COLUMNS),
            (BuddyTimelineIssueRepository(), issue, "(session_id, issue_id)", ISSUE_UPDATE_COLUMNS),
        ):
            fake = _CapturingSession(name)
            repo.insert_or_update(fake, [row], cols)
            ((stmt, _params),) = fake.executed
            sql = " ".join(str(stmt.compile(dialect=dialect)).split())
            assert f"ON CONFLICT {key} DO UPDATE SET" in sql, sql
            tail = sql.split("DO UPDATE SET", 1)[1]
            assert [part.split("=")[0].strip() for part in tail.split(",")] == cols
            assert all(f"{c} = excluded.{c}" in tail for c in cols)


def test_unknown_dialects_fall_back_to_select_then_write(db):
    """Same outcome through the portable path (real SQLite, dialect name masked)."""
    from buddy.db import db_session
    from buddy.models.buddy import BuddyTimelineNode
    from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository

    sid = _make_session()
    repo = BuddyTimelineNodeRepository()

    class _Masked:
        def __init__(self, real) -> None:
            self._real = real
            self.bind = SimpleNamespace(dialect=SimpleNamespace(name="mssql"))

        def execute(self, *a, **kw):
            return self._real.execute(*a, **kw)

    def node(label, start):
        return BuddyTimelineNode(id=str(uuid.uuid4()), session_id=sid, node_id="node_employment_01",
                                type="employment", label=label, start_date=start, end_date=None)

    with db_session() as s:
        repo.insert_or_update(_Masked(s), [node("first", "2019-01")], NODE_UPDATE_COLUMNS)
    (first,) = _nodes(sid)
    with db_session() as s:
        repo.insert_or_update(_Masked(s), [node("second", "2020-02")], NODE_UPDATE_COLUMNS)
    (second,) = _nodes(sid)
    assert second.id == first.id and (second.label, second.start_date) == ("second", "2020-02")
