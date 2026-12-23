"""Parity: BuddyMonitoringService pure pieces vs the ORIGINAL TypeScript.

* rates.ts / sql-fragments.ts constants (read through an appended accessor —
  a source patch that only *exports* existing consts, no logic change).
* LLM_CALL_COST_EXPR: the TS SQL string is executed on SQLite (MySQL
  `GREATEST(a, b)` → SQLite scalar `MAX(a, b)`, identical semantics; SQLite
  `LIKE` is ASCII case-insensitive like MySQL's default collation) over
  randomized alan_llm_calls rows, and compared with the Python
  `llm_call_cost_usd`, the Python `LLM_CALL_COST_EXPR` string and the
  SQLAlchemy `llm_call_cost_expr()`.
* `round4` (module-private, exported via `private_exports`).
* `computePercentile` / `computePercentiles` (async private methods, run on a
  prototype instance whose `query` returns the fixture rows).
"""
from __future__ import annotations

import random
import sqlite3

import pytest

from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import requires_ts

FRAG = "server/services/admin/AlanMonitoringService/sql-fragments"
INDEX = "server/services/admin/AlanMonitoringService/index"

CONSTS_PATCH = [
    (
        "export const RTK_RECORDING_COST_PER_SECOND",
        "export function __consts(){ return {LLM_CALL_COST_EXPR, STT_INPUT_COST_PER_SECOND, "
        "STT_OUTPUT_CHARS_PER_TOKEN, STT_OUTPUT_COST_PER_CHAR, TTS_COST_PER_CHAR, "
        "RTK_VIDEO_COST_PER_SECOND, RTK_RECORDING_COST_PER_SECOND, OPENAI_RATES, STT_RATES, TTS_RATES, "
        "RTK_RATES}; }\nexport const RTK_RECORDING_COST_PER_SECOND",
    ),
]

ASYNC_PRELUDE = """
self.query = async (sql, params) => params;
const P = [];
const wrap = (name) => { const orig = self[name]; self[name] = function(...a){ P.push(orig.apply(this, a)); return P.length - 1; }; };
wrap('computePercentiles'); wrap('computePercentile');
const w = process.stdout.write.bind(process.stdout);
process.stdout.write = () => true;
let done = false;
process.on('beforeExit', async () => { if (done) return; done = true; const r = await Promise.all(P); w(JSON.stringify(r)); });
"""


@pytest.fixture(scope="module")
def ts_consts():
    return ts_call_batch_ext(FRAG, "__consts", [[]], source_patches=CONSTS_PATCH)[0]


@requires_ts
def test_constants_match(ts_consts):
    from buddy.services.admin.buddy_monitoring_service import rates, sql_fragments as f

    assert ts_consts["OPENAI_RATES"] == rates.OPENAI_RATES
    assert ts_consts["STT_RATES"] == rates.STT_RATES
    assert ts_consts["TTS_RATES"] == rates.TTS_RATES
    assert ts_consts["RTK_RATES"] == rates.RTK_RATES
    assert rates.DEFAULT_BRAIN_RATE == rates.OPENAI_RATES["gpt-5.4"]
    for k in (
        "STT_INPUT_COST_PER_SECOND",
        "STT_OUTPUT_CHARS_PER_TOKEN",
        "STT_OUTPUT_COST_PER_CHAR",
        "TTS_COST_PER_CHAR",
        "RTK_VIDEO_COST_PER_SECOND",
        "RTK_RECORDING_COST_PER_SECOND",
    ):
        assert getattr(f, k) == ts_consts[k], k  # bit-identical floats (same op order)


def _random_rows(n: int) -> list[tuple]:
    rnd = random.Random(20261030)
    models = [
        "gpt-5.4", "gpt-5.4-mini", "gpt-5.4-2026-01-01", "GPT-5.4-MINI-x", "gpt-4o", "gpt-4o-mini",
        "gpt-4o-2024-08-06", "Gpt-4O-Mini-tts", "claude-3-5-sonnet", "llama3.1:8b", "", "gpt-5", "gpt-4",
        "gpt-5.4mini", "xgpt-4o", "gpt_4o",
    ]

    def tok():
        r = rnd.random()
        if r < 0.15:
            return None
        if r < 0.25:
            return 0
        return rnd.choice([rnd.randint(1, 99), rnd.randint(100, 50000), rnd.randint(50000, 3_000_000)])

    rows = [(rnd.choice(models), tok(), tok(), tok()) for _ in range(n)]
    rows += [("gpt-5.4", 500, 800, None), ("gpt-4o", None, 10, 0), ("x", 0, 0, 0), ("gpt-4o-mini", 1, 2, 3)]
    return rows


@requires_ts
def test_llm_call_cost_expr_parity(ts_consts):
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, select

    from buddy.services.admin.buddy_monitoring_service import sql_fragments as f

    rows = _random_rows(600)
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE alan_llm_calls (id INTEGER PRIMARY KEY, model TEXT, input_tokens INT, "
                "cache_read_input_tokens INT, output_tokens INT)")
    con.executemany("INSERT INTO alan_llm_calls (model, input_tokens, cache_read_input_tokens, output_tokens) "
                    "VALUES (?,?,?,?)", rows)
    ts_sql = ts_consts["LLM_CALL_COST_EXPR"].replace("GREATEST(", "MAX(")
    ts_vals = [r[0] for r in con.execute(f"SELECT {ts_sql} FROM alan_llm_calls ORDER BY id")]
    py_sql_vals = [r[0] for r in con.execute(f"SELECT {f.LLM_CALL_COST_EXPR} FROM alan_llm_calls ORDER BY id")]
    py_fn_vals = [f.llm_call_cost_usd(*r) for r in rows]

    engine = create_engine("sqlite://")
    md = MetaData()
    t = Table("alan_llm_calls", md, Column("id", Integer, primary_key=True), Column("model", String),
              Column("input_tokens", Integer), Column("cache_read_input_tokens", Integer),
              Column("output_tokens", Integer))
    md.create_all(engine)
    with engine.begin() as c:
        c.execute(t.insert(), [dict(zip(("model", "input_tokens", "cache_read_input_tokens", "output_tokens"), r))
                               for r in rows])
        sa_vals = [r[0] for r in c.execute(select(f.llm_call_cost_expr(t.c)).order_by(t.c.id))]

    for i, (ts_v, a, b, s) in enumerate(zip(ts_vals, py_sql_vals, py_fn_vals, sa_vals)):
        assert a == pytest.approx(ts_v, rel=1e-12, abs=1e-15), (rows[i], ts_v, a)
        assert b == pytest.approx(ts_v, rel=1e-12, abs=1e-15), (rows[i], ts_v, b)
        assert s == pytest.approx(ts_v, rel=1e-12, abs=1e-15), (rows[i], ts_v, s)


@requires_ts
def test_round4_parity():
    from buddy.services.admin.buddy_monitoring_service import round4

    rnd = random.Random(7)
    cases = [0.00005, 0.00015, 1.23445, 2.5355 / 4, 0.49999999999999994 / 10000, -0.00005, -1.23445, 0,
             3.0542725, 1e-9, 123456.78905, 0.1 + 0.2]
    cases += [rnd.uniform(-5, 5) for _ in range(300)]
    cases += [round(rnd.uniform(0, 10), 5) for _ in range(300)]  # many exact .5 ties at the 4th decimal
    cases += [rnd.randint(0, 100000) / 20000 for _ in range(200)]
    ts = ts_call_batch_ext(INDEX, "round4", [[c] for c in cases], private_exports=["round4"])
    for c, t in zip(cases, ts):
        assert round4(c) == t, c


@requires_ts
def test_percentile_helpers_parity():
    from buddy.services.admin.buddy_monitoring_service import _percentile, _percentiles

    rnd = random.Random(11)
    lists = [[], [5], [1, 2], [3, 1, 2], [0, 0, 0, 1]]
    lists += [[rnd.randint(0, 5000) for _ in range(rnd.randint(1, 60))] for _ in range(150)]
    lists += [[round(rnd.uniform(0, 60000), 3) for _ in range(rnd.randint(1, 40))] for _ in range(50)]
    qs = [0.5, 0.75, 0.95, 0.0, 0.99]

    multi = ts_call_batch_ext(INDEX, "proto:BuddyMonitoringService.computePercentiles",
                              [["", [{"v": v} for v in vals]] for vals in lists],
                              prelude=ASYNC_PRELUDE, private_exports=["round4"])
    for vals, t in zip(lists, multi):
        assert _percentiles(vals) == t, vals

    single_args = [(vals, rnd.choice(qs)) for vals in lists]
    single = ts_call_batch_ext(INDEX, "proto:BuddyMonitoringService.computePercentile",
                               [["", [{"v": v} for v in vals], q] for vals, q in single_args],
                               prelude=ASYNC_PRELUDE, private_exports=["round4"])
    for (vals, q), t in zip(single_args, single):
        assert _percentile(vals, q) == t, (vals, q)
