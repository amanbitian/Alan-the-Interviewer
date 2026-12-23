"""Parity: the DB-free cores of ClaimExtractionService.ts — the M0 user prompt (must be
byte-identical) and the regex fallback-claim extractor — vs claim_extraction_service.py."""
from __future__ import annotations

import random
from unittest import mock

from buddy.services.buddy import claim_extraction_service as ces
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/ClaimExtractionService"
PATCHES = [("import { v4 as uuidv4 } from 'uuid';", "const uuidv4 = () => undefined;")]
PRELUDE = """
self.logger = { info() {}, warn() {}, error() {} };
self.__prompt = (raw) => self.buildUserPrompt(raw);
// VE-5277: the service now upserts through
// `claimRepo.createQueryBuilder().insert().values(rows).orUpdate(cols).execute()`
// instead of `claimRepo.save(rows)`, so the stub captures the builder's inputs.
self.__fallback = async (sid, text) => {
  let saved = [];
  let orUpdate = null;
  let executed = false;
  const qb = {
    insert() { return qb; },
    values(rows) { saved = rows; return qb; },
    orUpdate(cols) { orUpdate = cols; return qb; },
    execute: async () => { executed = true; },
  };
  self.claimRepo = { create: (x) => x, createQueryBuilder: () => qb };
  await self.extractFallbackClaims(sid, text);
  return {
    rows: saved.map(({ updatedAt, ...row }) => row),
    stampedUpdatedAt: saved.every((row) => row.updatedAt instanceof Date),
    orUpdate,
    executed,
  };
};
"""

# DB column → TS entity property, for the rows handed to the upsert.
_COLUMN_TO_TS = {
    "session_id": "sessionId", "claim_id": "claimId", "category": "category", "subtype": "subtype",
    "claim_text": "claimText", "normalized": "normalized", "source_origin": "sourceOrigin",
    "importance": "importance", "confidence": "confidence",
}

SCALARS = [None, "", "x", 0, 2.0, 1.5, 1e-7, True, "Zoë — “q”", " ", "\x07", "😀", "2019-2023"]


def _val(rng, depth=0):
    r = rng.random()
    if depth < 3 and r < 0.2:
        return [_val(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    if depth < 3 and r < 0.4:
        return {rng.choice(["a", "b", "1", "0", "summary", "company"]): _val(rng, depth + 1) for _ in range(rng.randint(0, 4))}
    return rng.choice(SCALARS)


def _raw(rng):
    raw = {}
    if rng.random() < 0.7:
        raw["parsedResume"] = rng.choice([None, {}, [], "str", [1], {"experiences": [_val(rng)], "full_name": "A"}, _val(rng)])
    for k in ("applicationData", "roleApplied", "linkedinUrl", "2"):
        if rng.random() < 0.5:
            raw[k] = _val(rng)
    return raw


@requires_ts
def test_m0_user_prompt_is_byte_identical():
    rng = random.Random(12)
    cases = [[_raw(rng)] for _ in range(500)]
    ts = ts_call_batch_ext(MODULE, "proto:ClaimExtractionService.__prompt", cases, prelude=PRELUDE, source_patches=PATCHES)
    svc = ces.ClaimExtractionService.__new__(ces.ClaimExtractionService)
    for (raw,), expected in zip(cases, ts):
        assert isinstance(expected, str)
        assert svc._build_user_prompt(raw) == expected, raw


TEXTS = [
    "", "2019-2023", "2019 - 2023", "2019 to present", "2019 TO PRESENT", "2019–2021", "2019 - 2021", "2019\x1c-2021",
    "x2019-2023", "a 2019-2023 b 2020 to now 2021 - current", "1999-2005", "2019--2020", "2019 o 2020", "2019tt2020",
    "20199-2020", "2019-20201", "２０１９-2020", "2019 -present", "from 2015 to 2018, then 2018-now",
]


@requires_ts
def test_fallback_claims_match_typescript():
    rng = random.Random(13)
    texts = TEXTS + [" ".join(rng.choice(TEXTS + ["foo", "2020", "-", "to"]) for _ in range(rng.randint(1, 6))) for _ in range(300)]
    cases = [["sess-1", t] for t in texts]
    ts = ts_call_batch_ext(MODULE, "proto:ClaimExtractionService.__fallback", cases, prelude=PRELUDE, source_patches=PATCHES)
    svc = ces.ClaimExtractionService.__new__(ces.ClaimExtractionService)
    from sqlalchemy.dialects import sqlite as sqlite_dialect
    from types import SimpleNamespace

    for (sid, text), expected in zip(cases, ts):
        captured: list = []
        statements: list = []

        class _S:
            # The upsert picks its dialect-specific statement from `bind.dialect.name`.
            bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, stmt, params=None):
                statements.append(stmt)
                captured.extend(params or [])

        with mock.patch.object(ces, "db_session", lambda: _S()):
            svc._extract_fallback_claims(sid, text)
        got = [
            {**{_COLUMN_TO_TS[k]: v for k, v in r.items() if k in _COLUMN_TO_TS}, "confidence": str(r["confidence"])}
            for r in captured
        ]
        assert normalize(got) == expected["rows"], text
        # No rows → the TS never builds the upsert; with rows it stamps
        # `updatedAt` on every one and updates exactly these columns on conflict.
        assert expected["executed"] is bool(captured), text
        if captured:
            assert expected["stampedUpdatedAt"] is True
            assert all(r.get("updated_at") is not None for r in captured), text
            # Every captured column is one the TS row carries (plus the id /
            # updated_at the port sets explicitly).
            assert all(set(r) - set(_COLUMN_TO_TS) == {"id", "updated_at"} for r in captured), text
            sql = str(statements[0].compile(dialect=sqlite_dialect.dialect()))
            assert "ON CONFLICT (session_id, claim_id) DO UPDATE SET" in sql
            set_clause = sql.split("DO UPDATE SET", 1)[1]
            updated = [part.split("=")[0].strip() for part in set_clause.split(",")]
            assert updated == expected["orUpdate"], text
