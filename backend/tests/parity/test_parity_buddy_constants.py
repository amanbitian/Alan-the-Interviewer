"""Parity: every exported NON-function constant of the in-scope Buddy TS modules
(enums, lookup tables, thresholds, stage lists, EVAL_CONFIG, event names…)
equals its Python port. Read straight off the ORIGINAL module via the
tools/ts_parity/shims/exports.ts shim, so any drift in the TS is caught.
"""
from __future__ import annotations

import enum
import importlib
import re

import pytest

from tests.parity.ts_bridge import normalize, requires_ts, ts_call

TS = "server/services/alan/"
PY = "buddy.services.buddy."

MODULES = [
    ("brain/types/claims", "brain.types.claims"),
    ("brain/types/claimScore", "brain.types.claim_score"),
    ("brain/types/evaluation", "brain.types.evaluation"),
    ("brain/types/integrity", "brain.types.integrity"),
    ("brain/types/domainScore", "brain.types.domain_score"),
    ("brain/types/plan", "brain.types.plan"),
    ("brain/types/score", "brain.types.score"),
    ("types/enums", "types.enums"),
    ("brain/DomainInterview", "brain.domain_interview"),
    ("brain/DomainToolRuleout", "brain.domain_tool_ruleout"),
    ("brain/EvalConfig", "brain.eval_config"),
    ("brain/BuildInfo", "brain.build_info"),
    ("constants", "constants"),
    ("BuddyMixpanelService", "buddy_mixpanel_service"),
]

# Values that legitimately differ by environment (local stand-ins).
ENV_DEPENDENT = {"BUDDY_BUILD_INFO": {"serviceVersion", "buildSha", "nodeVersion"}, "BUDDY_BUILD_TAG": {"buildSha"}}


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _py_value(v):
    if isinstance(v, type) and issubclass(v, enum.Enum):
        return {m.name: m.value for m in v}
    if isinstance(v, (set, frozenset)):
        return {"__set__": sorted(normalize(list(v)))}
    return normalize(v)


def _ts_value(v):
    if isinstance(v, dict) and set(v) == {"__set__"}:
        return {"__set__": sorted(v["__set__"])}
    return v


@requires_ts
@pytest.mark.parametrize("ts_mod,py_mod", MODULES, ids=[m[0] for m in MODULES])
def test_exported_constants_match(ts_mod, py_mod):
    mod = importlib.import_module(PY + py_mod)
    names = ts_call(TS + ts_mod, "__shim.names", shim="exports")
    checked = 0
    for name in names:
        ts_v = ts_call(TS + ts_mod, "__shim.value", name, shim="exports")
        if ts_v in ("__function__", "__zod__"):
            continue
        py_obj = getattr(mod, name, getattr(mod, _snake(name), None))
        assert py_obj is not None, f"{ts_mod}.{name} missing in {py_mod}"
        got, exp = _py_value(py_obj), _ts_value(ts_v)
        for key in ENV_DEPENDENT.get(name, ()):
            got.pop(key, None)
            exp.pop(key, None)
        assert got == exp, f"{ts_mod}.{name}: py={got!r} ts={exp!r}"
        checked += 1
    assert checked or ts_mod in ("brain/types/claims", "brain/types/integrity", "brain/types/plan"), ts_mod


def test_json_repair_classifications_mirror_schema():
    from buddy.services.buddy.brain.json_repair import VALID_CLASSIFICATIONS as repair_set
    from buddy.services.buddy.brain.types.evaluation import VALID_CLASSIFICATIONS as schema_set

    assert set(repair_set) == set(schema_set)
