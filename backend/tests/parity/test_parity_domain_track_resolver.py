"""Parity: DomainTrackResolver.ts `resolve` / `resolveForSession` vs domain_track_resolver.py,
with PromptStore scripted identically on both sides (config + prompt-readiness + failures)."""
from __future__ import annotations

import random

from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MODULE = "server/services/alan/DomainTrackResolver"
PRELUDE = """
self.logger = { info() {}, warn() {}, error() {} };
self.__resolve = async (fn, a, b, config, ready) => {
  const probes = [];
  self.promptStore = {
    getChallengeBuddyConfiguration: async (tc) => { if (config === 'THROW') throw new Error('cfg'); return config; },
    hasActiveSystemPrompts: async (keys, tc) => { probes.push([keys, tc]); if (ready === 'THROW') throw new Error('probe'); return ready; },
  };
  try {
    const out = fn === 'resolve' ? await self.resolve(a) : await self.resolveForSession(a, b);
    return { out, probes };
  } catch (e) { return { threw: true, probes }; }
};
"""


class _Store:
    def __init__(self, config, ready):
        self.config, self.ready, self.probes = config, ready, []

    def get_challenge_buddy_configuration(self, tc):
        if self.config == "THROW":
            raise RuntimeError("cfg")
        return self.config

    def has_active_system_prompts(self, keys, tc):
        self.probes.append([list(keys), tc])
        if self.ready == "THROW":
            raise RuntimeError("probe")
        return self.ready


def _py(fn, a, b, config, ready):
    r = DomainTrackResolver.__new__(DomainTrackResolver)
    r.prompt_store = _Store(config, ready)
    try:
        out = r.resolve(a) if fn == "resolve" else r.resolve_for_session(a, b)
        return {"out": out, "probes": r.prompt_store.probes}
    except Exception:  # noqa: BLE001
        return {"threw": True, "probes": r.prompt_store.probes}


def _config(rng: random.Random):
    if rng.random() < 0.1:
        return rng.choice([None, {}, "THROW", {"domain_interview": None}, {"domain_interview": "x"}, {"embed_job_description": True}])
    di = {}
    for k, choices in {
        "domain": [None, "", "  ", "Business Intelligence", " Data Eng ", "﻿", 5],
        "application": [None, "", "Apache Superset", "Superset, dbt ,Airflow", " , ", "dbt,dbt", 3],
        "applications": [None, [], ["dbt", " Airflow "], "Superset, dbt", [3, "x"], ["", " "]],
        "hiring_policy": [None, {}, "strict", {"mode": "lenient"}, 3],
    }.items():
        if rng.random() < 0.75:
            di[k] = rng.choice(choices)
    return {"domain_interview": di, "other": 1}


@requires_ts
def test_domain_track_resolver_matches_typescript():
    rng = random.Random(55)
    cases = []
    for _ in range(1500):
        fn = rng.choice(["resolve", "resolveForSession"])
        if fn == "resolve":
            a, b = rng.choice([None, 7, 7, 0]), None
        else:
            a, b = rng.choice([None, "domain_expertise_screen", "domain_expertise_screen", "general_screen", ""]), rng.choice([None, 7, 7])
        cases.append([fn, a, b, _config(rng), rng.choice([True, True, True, False, "THROW"])])
    ts = ts_call_batch_ext(MODULE, "proto:DomainTrackResolver.__resolve", cases, prelude=PRELUDE)
    resolved = 0
    for case, expected in zip(cases, ts):
        assert normalize(_py(*case)) == expected, case
        resolved += bool(expected.get("out"))
    assert resolved > 30, resolved
