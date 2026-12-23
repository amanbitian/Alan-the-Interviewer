"""Parity: ChronologyEngineService rule pipeline (parseRange → runRules) vs chronology_engine_service.py.

The TS rules live in private methods of a DB-backed service. The bridge builds the
instance via `Object.create(prototype)` (the constructor needs TypeDI's LoggerService),
swaps `issueRepo.create` for identity so each issue row comes back as the plain
object literal, and runs exactly what `analyze()` runs between the DB read and the save.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

from buddy.services.buddy.chronology_engine_service import ChronologyEngineService
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/ChronologyEngineService"
PATCHES = [("import { v4 as uuidv4 } from 'uuid';", "const uuidv4 = () => undefined;")]

PRELUDE = """
self.issueRepo = { create: (x) => x };
self.__run = (sid, nodes) => self.runRules(
  sid,
  nodes.map((n) => ({ node: n, range: self.parseRange(n) })).filter((s) => s.range != null)
);
self.__fromMonths = (m) => self.fromMonths(m);
self.__toMonths = (s) => self.toMonths(s);
"""

LABELS = [
    "Software Engineer at Acme", "Junior Developer at Foo", "Senior Engineer at Bar",
    "Intern at Google", "Part-time Tutor at School", "Lead Architect at X", "Jr. Analyst at Y",
    "Associate Consultant at Z", "Head of Data at Q", "VP Engineering at W", "Entry-level Tester",
    "Entry level Clerk", "Contract Developer at C", "Freelance Designer", "BSc at MIT",
    "MSc Computer Science at Stanford", "éjunior engineer", "Staff Engineer", "sr. dev",
    "Director of Ops", "Principal at P", "internship at Meta", "parttime cashier", "Senior",
    "", "Ｓenior Engineer", "Ⓙunior dev", "Mid-level engineer", "Head ofSales",
]
TYPES = ["employment"] * 6 + ["education"] * 2 + ["freelance", "other"]


def _date(rng: random.Random, allow_null: bool):
    r = rng.random()
    if allow_null and r < 0.25:
        return None
    if r < 0.03:
        return rng.choice(["present", "2020-1", "2020-13", " 2020-01", "2020-01\n", "20-01", "２０２０-01", "", "2020/01", "2020"])
    year = rng.randint(2004, 2028)
    month = rng.randint(1, 12)
    return f"{year:04d}-{month:02d}"


def _nodes(rng: random.Random) -> list[dict]:
    out = []
    for k in range(rng.randint(0, 7)):
        start = _date(rng, allow_null=False)
        end = _date(rng, allow_null=True)
        out.append(
            {
                "nodeId": f"node_{rng.choice(['employment', 'education', 'x'])}_{k + 1:02d}",
                "type": rng.choice(TYPES),
                "label": rng.choice(LABELS),
                "startDate": start,
                "endDate": end,
            }
        )
    return out


def _dense_nodes(rng: random.Random) -> list[dict]:
    """Many short overlapping employments — exercises concurrency / sub-tenure / yoe rules."""
    out = []
    base = rng.randint(2015, 2024)
    for k in range(rng.randint(3, 8)):
        sy, sm = base + rng.randint(0, 2), rng.randint(1, 12)
        ey, em = sy + rng.randint(0, 1), rng.randint(1, 12)
        out.append(
            {
                "nodeId": f"n{k}",
                "type": rng.choice(["employment", "employment", "freelance", "education"]),
                "label": rng.choice(LABELS),
                "startDate": f"{sy}-{sm:02d}",
                "endDate": None if rng.random() < 0.3 else f"{ey}-{em:02d}",
            }
        )
    return out


def _py_run(session_id: str, nodes: list[dict]) -> list[dict]:
    svc = ChronologyEngineService()
    scoped = []
    from buddy.services.buddy.chronology_engine_service import ScopedNode

    for n in nodes:
        node = SimpleNamespace(
            node_id=n["nodeId"], type=n["type"], label=n["label"], start_date=n["startDate"], end_date=n["endDate"]
        )
        r = svc._parse_range(node)
        if r is not None:
            scoped.append(ScopedNode(node=node, range=r))
    issues = svc._run_rules(session_id, scoped)
    return [
        {
            "sessionId": i.session_id,
            "issueId": i.issue_id,
            "type": i.type,
            "severity": i.severity,
            "description": i.description,
            "relatedNodeIds": i.related_node_ids,
        }
        for i in issues
    ]


def _strip_ts(issue: dict) -> dict:
    return {k: issue[k] for k in ("sessionId", "issueId", "type", "severity", "description", "relatedNodeIds")}


@requires_ts
def test_chronology_rules_match_typescript():
    rng = random.Random(20261030)
    cases = []
    for i in range(500):
        sid = f"{rng.getrandbits(64):016x}-sess"
        cases.append([sid, _nodes(rng) if i % 2 else _dense_nodes(rng)])
    ts = ts_call_batch_ext(
        MODULE, "proto:ChronologyEngineService.__run", cases, prelude=PRELUDE, source_patches=PATCHES
    )
    fired = set()
    for (sid, nodes), expected in zip(cases, ts):
        assert not (isinstance(expected, dict) and "__error__" in expected), expected
        got = normalize(_py_run(sid, nodes))
        assert got == [_strip_ts(e) for e in expected], (nodes, got, expected)
        fired.update(e["type"] for e in expected)
    # the generator must actually exercise every rule
    assert fired >= {
        "employment_overlap", "timeline_gap", "education_employment_overlap", "concurrent_multi_employment",
        "sub_tenure_jumps", "yoe_inconsistency", "implausible_progression", "recent_trailing_gap",
        "concurrent_present_employment", "future_start_date",
    }, fired


@requires_ts
def test_month_helpers_match_typescript():
    svc = ChronologyEngineService()
    months = list(range(-30, 30)) + [2020 * 12, 2020 * 12 + 11, 24299]
    ts = ts_call_batch_ext(
        MODULE, "proto:ChronologyEngineService.__fromMonths",
        [[m] for m in months], prelude=PRELUDE, source_patches=PATCHES,
    )
    assert [svc._from_months(m) for m in months] == ts
    strs = ["2020-01", "0000-01", "2020-13", "2020-00", "2020-1", "2020-01\n", "x2020-01", "9999-99", "", "null"]
    ts = ts_call_batch_ext(
        MODULE, "proto:ChronologyEngineService.__toMonths",
        [[s] for s in strs], prelude=PRELUDE, source_patches=PATCHES,
    )
    assert [svc._to_months(s) for s in strs] == ts
