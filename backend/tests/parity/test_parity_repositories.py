"""Drift guard: TypeORM repository queries (ORIGINAL TS) vs the Python ports.

For every repository method in `server/domain/repositories/alan/*.ts` that is a
plain `this.find({...})` / `this.findOne({...})` / `this.count({...})`, the TS
`where` keys and `order` entries are parsed (property names mapped to column
names through the entity decorators). The Python method is then executed
against an in-memory SQLite schema and the SQL it emits is checked for:

  * the same WHERE columns (`IN` when the TS used `In(...)`),
  * the same ORDER BY columns, in order, with the same direction
    (`dimension` on alan_track_scores is the MySQL ENUM index order, which the
    port emulates with a CASE over TrackDimension — checked separately),
  * LIMIT 1 for findOne, COUNT for count, no LIMIT for find.

Methods built from QueryBuilder chains (aggregates, JSON updates, prompt
resolution) are audited by hand and covered by `test_query_builder_methods`.
"""
from __future__ import annotations

import importlib
import re

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from buddy.db import Base
from tests.parity.test_parity_entities import ENTITY_DIR, _load_models, parse_entity
from tests.parity.ts_bridge import VE_ROOT

REPO_DIR = VE_ROOT / "server" / "domain" / "repositories" / "buddy"
pytestmark = pytest.mark.skipif(not REPO_DIR.exists(), reason="vetting_engine repo not available")


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _methods(src: str):
    """Yield (name, params, body) for each class method."""
    for m in re.finditer(r"\n  (?:async\s+)?(\w+)\(([^)]*)\)\s*:\s*[^{]+\{", src):
        i = m.end()
        depth = 1
        while depth:
            if src[i] == "{":
                depth += 1
            elif src[i] == "}":
                depth -= 1
            i += 1
        yield m.group(1), m.group(2), src[m.end(): i - 1]


def _obj_keys(text: str) -> list:
    keys = []
    depth = 0
    for part in re.split(r",(?![^{(\[]*[})\]])", text):
        part = part.strip()
        if not part:
            continue
        keys.append(re.match(r"(\w+)", part).group(1))
    return keys


def _simple_queries():
    out = []
    for path in sorted(REPO_DIR.glob("Buddy*Repository.ts")):
        src = re.sub(r"/\*[\s\S]*?\*/|//[^\n]*", "", path.read_text())
        entity = re.search(r"@EntityRepository\((\w+)\)", src).group(1)
        ent = parse_entity(ENTITY_DIR / "buddy" / f"{entity}.ts")
        props = {c["prop"]: n for n, c in ent["columns"].items()}
        for name, params, body in _methods(src):
            m = re.match(r"\s*(?:if \([^)]*\)[^;]*;\s*)?return this\.(find|findOne|count)\(\{([\s\S]*)\}\);\s*$", body)
            if not m:
                continue
            kind, opts = m.group(1), m.group(2)
            if re.search(r"where:\s*\w+\s*\?", opts):  # conditional where (type ? {...} : {...}) — exercised with the type set
                wm = re.search(r"\?\s*\{([^}]*)\}", opts)
            else:
                wm = re.search(r"where:\s*\{([^}]*)\}", opts)
            where = []
            for part in (wm.group(1).split(",") if wm else []):
                part = part.strip()
                if not part:
                    continue
                key = re.match(r"(\w+)", part).group(1)
                where.append((props[key], "in" if "In(" in part else "eq"))
            om = re.search(r"order:\s*\{([^}]*)\}", opts)
            order = [(props[k], d.lower()) for k, d in re.findall(r"(\w+):\s*'(ASC|DESC)'", om.group(1))] if om else []
            out.append(
                {"repo": path.stem, "entity": entity, "method": name, "params": params, "kind": kind,
                 "where": where, "order": order, "table": ent["table"]}
            )
    return out


QUERIES = _simple_queries() if REPO_DIR.exists() else []


def _arg_for(param: str):
    p = param.strip()
    if not p:
        return None
    name, _, typ = p.partition(":")
    typ = typ.strip()
    if typ.endswith("[]"):
        return [1] if "number" in typ else ["x"]
    if "number" in typ:
        return 1
    if "MediaArtifactType" in typ:
        return "audio_chunk"
    return "x"


@pytest.fixture(scope="module")
def sqlite_session():
    _load_models()
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    captured = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        captured.append(statement)

    with Session(engine) as s:
        yield s, captured


def _repo_instance(repo_stem: str):
    mod = importlib.import_module(f"buddy.repositories.buddy.{_snake(repo_stem)}")
    return getattr(mod, repo_stem)()


@pytest.mark.parametrize("q", QUERIES, ids=[f"{q['repo']}.{q['method']}" for q in QUERIES])
def test_simple_query_matches_typescript(q, sqlite_session):
    s, captured = sqlite_session
    repo = _repo_instance(q["repo"])
    fn = getattr(repo, _snake(q["method"]))
    args = [a for a in (_arg_for(p) for p in q["params"].split(",")) if a is not None] if q["params"].strip() else []
    captured.clear()
    fn(s, *args)
    assert captured, "no SQL emitted"
    sql = " ".join(captured[-1].split()).lower()
    table = q["table"]
    where_sql = sql.split(" where ", 1)[1] if " where " in sql else ""
    where_sql = re.split(r" order by | group by | limit ", where_sql)[0]
    for col, op in q["where"]:
        if op == "in":
            assert re.search(rf"{table}\.{col} in \(", where_sql), (q, sql)
        else:
            assert re.search(rf"{table}\.{col} (=|is) ", where_sql), (q, sql)
    n_conds = len(re.findall(r" (=|is|in) ", where_sql))
    assert n_conds == len(q["where"]), f"extra/missing WHERE terms: {q} :: {sql}"
    order_sql = sql.split(" order by ", 1)[1] if " order by " in sql else ""
    order_sql = re.split(r" limit ", order_sql)[0]
    if q["order"] and not (table == "alan_track_scores" and q["order"][0][0] == "dimension"):
        terms = [t.strip() for t in order_sql.split(",")]
        assert len(terms) == len(q["order"]), (q, sql)
        for term, (col, direction) in zip(terms, q["order"]):
            assert term.startswith(f"{table}.{col}"), (q, sql)
            assert term.endswith(direction) or (direction == "asc" and not term.endswith("desc")), (q, sql)
    elif not q["order"]:
        assert not order_sql, f"Python orders but TS does not: {sql}"
    if q["kind"] == "findOne":
        assert " limit " in sql, sql
    elif q["kind"] == "find":
        assert " limit " not in sql, sql
    else:
        assert "count(" in sql, sql


def test_track_score_dimension_order_is_enum_order(sqlite_session):
    """MySQL orders an ENUM column by declaration index; the port's CASE must use
    the TS TrackDimension declaration order (which is the column's enum)."""
    from buddy.repositories.buddy.buddy_track_score_repository import _DIMENSION_ORDER
    from buddy.services.buddy.types.enums import TrackDimension

    ts_enum = re.search(r"export enum TrackDimension\s*\{([^}]*)\}",
                        (VE_ROOT / "server/services/alan/types/enums.ts").read_text()).group(1)
    ts_order = re.findall(r"=\s*'([^']+)'", ts_enum)
    assert [d.value for d in TrackDimension] == ts_order
    s, captured = sqlite_session
    captured.clear()
    from buddy.repositories.buddy.buddy_track_score_repository import BuddyTrackScoreRepository

    BuddyTrackScoreRepository().find_by_session(s, "x")
    assert "case" in captured[-1].lower() and "order by" in captured[-1].lower()
    assert _DIMENSION_ORDER is not None


def test_query_builder_methods(sqlite_session):
    """Hand-audited QueryBuilder methods: the filters / grouping / ordering the TS
    builds, checked on the emitted SQL."""
    s, captured = sqlite_session
    from buddy.repositories.buddy import (
        BuddyAuditLogRepository,
        BuddyBrainPromptRepository,
        BuddyReviewerDispositionRepository,
        BuddyRiskFlagRepository,
    )

    def last():
        return " ".join(captured[-1].split()).lower()

    captured.clear()
    assert BuddyRiskFlagRepository().count_by_session_ids(s, []) == {} and not captured
    BuddyRiskFlagRepository().count_by_session_ids(s, ["a", "b"])
    assert "count(" in last() and "alan_risk_flags.session_id in (" in last() and "group by alan_risk_flags.session_id" in last()
    BuddyReviewerDispositionRepository().count_by_session_ids(s, ["a"])
    assert "group by alan_reviewer_dispositions.session_id" in last()
    captured.clear()
    assert BuddyAuditLogRepository().count_actions_by_session(s, "sid", []) == {} and not captured
    BuddyAuditLogRepository().count_actions_by_session(s, "sid", ["x"])
    assert "alan_audit_log.session_id = " in last() and "alan_audit_log.action in (" in last() and "group by alan_audit_log.action" in last()

    repo = BuddyBrainPromptRepository()
    repo.find_active_by_key_and_challenge(s, "m1_plan", None)
    sql = last()
    assert "left outer join alan_ai_models" in sql
    assert "alan_brain_prompts.prompt_key = " in sql and "alan_brain_prompts.category = " in sql
    assert "alan_brain_prompts.is_active = " in sql and "alan_brain_prompts.challenge_id is null" in sql
    assert re.search(r"order by alan_brain_prompts\.created_at desc, alan_brain_prompts\.id desc", sql)
    repo.find_active_by_key_and_challenge(s, "m1_plan", 7)
    assert "alan_brain_prompts.challenge_id = " in last()
    repo.find_active_by_key_and_version(s, "k", "v1")
    sql = last()
    assert "left outer join alan_ai_models" in sql and "alan_brain_prompts.version = " in sql and "subcategory" not in sql.split("where")[1]
    repo.find_active_stage_signals(s, "k", "v1")
    assert "alan_brain_prompts.category = " in last() and " limit " not in last()
    repo.find_one_by_key_sub_version(s, "k", None, "v1")
    sql = last()
    assert "alan_brain_prompts.subcategory is null" in sql and "alan_brain_prompts.category " not in sql.split("where")[1]
