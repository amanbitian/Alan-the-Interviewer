"""Route + DTO parity between the ORIGINAL TypeScript Buddy API and the FastAPI port.

Everything expected here is derived by PARSING the TS sources
(`tests/ts_dto_parser.py`), so the test stays honest when either side changes:

1. route table — same (method, URL) set, same `auth` / `adminAuth` gating,
   same success status, same request-DTO / response-DTO classes wired in;
2. DTO rules — for every joiful class reachable from a route (body, query and
   response, recursively through objectClass / elementClass) the pydantic model
   of the same name accepts / rejects exactly what Joi would
   (`JoiRequestValidation` / `NewResponseBuilder` both run joiful with
   `convert: true`, `stripUnknown: { objects: true }`): required vs optional,
   `allow(null)`, `allow('')`, wrong primitive types, `.integer()`,
   `.positive()`, `.min()`/`.max()`, `.valid([...])`, `.guid()`, `.isoDate()`,
   `.uri()`, array item types;
3. path params — every `params` DTO (`.guid()`, positive integer) is enforced by
   the FastAPI route with Joi's 400 `API_VALIDATION_ERROR`.
"""
from __future__ import annotations

import importlib
import inspect
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ts_dto_parser import TS_ROOT, TsClass, TsField, parse_routes  # noqa: E402

pytestmark = pytest.mark.skipif(not TS_ROOT.exists(), reason="original TS repo not available")

# Local-only routes that replace hosted infrastructure (PORTING.md "Local
# replacements"): browser MediaRecorder upload instead of Dyte recording,
# local media files instead of GCS signed URLs, metrics snapshot instead of
# Prometheus. They have no TS counterpart by design.
LOCAL_EXTRA_ROUTES = {
    ("POST", "/api/buddy/sessions/:sessionId/recording"),
    ("GET", "/api/buddy/media/:path"),
    ("GET", "/api/buddy/_metrics"),
    # Device-check speech test and per-reply audio timing (local audio path).
    ("POST", "/api/buddy/sessions/:sessionId/speech_check"),
    ("POST", "/api/buddy/sessions/:sessionId/turn_timing"),
    # Microphone and voice failures seen by the browser.
    ("POST", "/api/buddy/sessions/:sessionId/technical_problem"),
}

SCHEMA_MODULES = [
    "buddy.api.schemas.buddy_sessions",
    "buddy.api.schemas.buddy_review",
    "buddy.api.schemas.admin_buddy",
    "buddy.api.schemas.buddy_interview",
]


# ── spread constants in `.valid([...NAME])` ──────────────────────────────────
# `ts_dto_parser` reads `.valid([...])` lists literally. Upstream now also
# writes `.valid([...STT_OUTAGE_REASONS])` (proctoring_event `reason`): a spread
# of an imported `export const NAME = [...] as const`. Resolve those here, from
# the TS source, so the expected value set is still derived from upstream
# rather than left as the unresolved token '...NAME'.
def _ts_const_array(ctx_file: Path, name: str, _depth: int = 0) -> list:
    import ts_dto_parser as tsp

    src = tsp._read(ctx_file)
    m = re.search(r"(?:export\s+)?const\s+" + re.escape(name) + r"\b[^=;]*=\s*\[", src)
    if m:
        open_idx = m.end() - 1
        return tsp._parse_literal_list(src[open_idx : tsp._match_paren(src, open_idx) + 1], ctx_file)
    imp = tsp._imports(ctx_file).get(name)
    target = tsp._resolve_module(ctx_file, imp[0]) if imp else None
    if target is None or _depth > 5:
        raise LookupError(f"const array {name} not found from {ctx_file}")
    return _ts_const_array(target, imp[1], _depth + 1)


def _expand_valid_spreads(cls: TsClass, seen: set) -> None:
    if id(cls) in seen:
        return
    seen.add(id(cls))

    def expand(f: TsField) -> None:
        if f.valid and any(isinstance(v, str) and v.startswith("...") for v in f.valid):
            out: list = []
            for v in f.valid:
                if isinstance(v, str) and v.startswith("..."):
                    out.extend(_ts_const_array(cls.file, v[3:].strip()))
                else:
                    out.append(v)
            f.valid = out
        if f.element_field is not None:
            expand(f.element_field)
        for sub in (f.object_class, f.element_class):
            if sub is not None:
                _expand_valid_spreads(sub, seen)

    for f in cls.fields:
        expand(f)


# ── fixtures ─────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def ts_routes():
    routes = parse_routes()
    seen: set = set()
    for r in routes:
        for cls in list(r.validation.values()) + ([r.response] if r.response is not None else []):
            _expand_valid_spreads(cls, seen)
    return routes


@pytest.fixture(scope="module")
def app():
    tmp = tempfile.mkdtemp(prefix="buddy_route_parity_")
    saved_env = {k: os.environ.get(k) for k in ("BUDDY_DATABASE_URL", "BUDDY_SKIP_SEED", "BUDDY_DISABLE_SWEEPER")}
    if "alan.db" not in sys.modules:
        os.environ.setdefault("BUDDY_DATABASE_URL", f"sqlite:///{tmp}/alan.db")
    os.environ.setdefault("BUDDY_SKIP_SEED", "1")
    os.environ.setdefault("BUDDY_DISABLE_SWEEPER", "1")
    import buddy.db as _db
    from buddy.config import PROJECT_ROOT

    # Never let these requests reach the real local DB (data/alan.db).
    if str(PROJECT_ROOT / "data" / "alan.db") in str(_db.engine.url):
        from sqlalchemy import create_engine

        _db.engine = create_engine(
            f"sqlite:///{tmp}/alan.db", future=True, connect_args={"check_same_thread": False, "timeout": 30}
        )
        _db.SessionLocal.configure(bind=_db.engine)
        _db.init_db()
    from buddy.api.auth import get_current_user
    from buddy.main import app as fastapi_app

    # A user that owns nothing: handlers that get past validation stop at their
    # ownership / not-found checks, so the probes below never write anything.
    fastapi_app.dependency_overrides[get_current_user] = lambda: {"userId": 987654321, "admin": True, "roleId": None}
    yield fastapi_app
    fastapi_app.dependency_overrides.pop(get_current_user, None)
    # Don't leak the env tweaks into later test modules (e.g. the API smoke
    # test relies on the startup seed).
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _walk(routes):
    for r in routes:
        if hasattr(r, "original_router"):
            yield from _walk(r.original_router.routes)
        else:
            yield r


@pytest.fixture(scope="module")
def py_routes(app):
    out = {}
    for r in _walk(app.routes):
        path = getattr(r, "path", "")
        if not path.startswith("/api") or path.startswith("/api/local"):
            continue
        url = re.sub(r"\{(\w+)(?::path)?\}", r":\1", path)
        for m in getattr(r, "methods", []) or []:
            out[(m, url)] = r
    return out


@pytest.fixture(scope="module")
def py_classes():
    out = {}
    for mod in SCHEMA_MODULES:
        m = importlib.import_module(mod)
        for name, obj in vars(m).items():
            if inspect.isclass(obj) and getattr(obj, "model_fields", None) is not None:
                out.setdefault(name, obj)
    return out


def _deps(route) -> set[str]:
    names = set()

    def visit(dep):
        if dep.call is not None:
            names.add(getattr(dep.call, "__name__", str(dep.call)))
        for d in dep.dependencies:
            visit(d)

    for d in route.dependant.dependencies:
        visit(d)
    return names


# ── 1. route table ───────────────────────────────────────────────────────────
def test_route_table_matches(ts_routes, py_routes):
    ts_keys = {r.key for r in ts_routes}
    from tests.buddy_tech_extensions import EXTRA_ROUTES

    py_keys = set(py_routes) - LOCAL_EXTRA_ROUTES - EXTRA_ROUTES
    assert sorted(ts_keys - py_keys) == [], "TS routes missing in the port"
    assert sorted(py_keys - ts_keys) == [], "port routes with no TS counterpart"


def test_route_auth_gating(ts_routes, py_routes):
    problems = []
    for r in ts_routes:
        deps = _deps(py_routes[r.key])
        if r.admin_auth and not r.auth:
            # `adminAuth` without `auth`: req.decodedJwt is never populated, so
            # the TS route rejects every request (401).
            expected = "reject_admin_without_auth"
        elif r.admin_auth:
            expected = "require_admin"
        elif r.auth:
            expected = "get_current_user"
        else:
            expected = None
        if expected and expected not in deps:
            problems.append((r.method, r.url, expected, sorted(deps)))
        if not r.admin_auth and "require_admin" in deps:
            problems.append((r.method, r.url, "unexpected require_admin", sorted(deps)))
    assert problems == []


def test_route_dto_wiring_and_status(ts_routes, py_routes):
    problems = []
    for r in ts_routes:
        route = py_routes[r.key]
        src = inspect.getsource(route.endpoint)
        if r.response is not None:
            if not re.search(r"respond\(\s*" + re.escape(r.response.name) + r"\b", src):
                problems.append((r.key, "response DTO", r.response.name))
            if r.status != 200 and not re.search(r"status_code=%d\b" % r.status, src):
                problems.append((r.key, "status", r.status))
        for loc in ("body", "query"):
            cls = r.validation.get(loc)
            if cls is not None and cls.name not in src:
                problems.append((r.key, loc, cls.name))
    assert problems == []


def test_admin_without_auth_route_rejects(app):
    from fastapi.testclient import TestClient

    client = TestClient(app)
    res = client.get("/api/buddy/review/_ping")
    assert res.status_code == 401


# ── 2. DTO rules ─────────────────────────────────────────────────────────────
def _reachable_classes(ts_routes) -> dict[str, TsClass]:
    seen: dict[str, TsClass] = {}

    def visit(cls: TsClass, kind: str):
        if cls.name in seen:
            return
        seen[cls.name] = cls
        for f in cls.fields:
            for sub in (f.object_class, f.element_class):
                if sub is not None:
                    visit(sub, kind)

    for r in ts_routes:
        for loc, cls in r.validation.items():
            if loc in ("body", "query"):
                visit(cls, loc)
        if r.response is not None:
            visit(r.response, "response")
    return seen


GUID = "3f1f2b4e-8c1d-4a51-9b6e-2f0e4c3b9a10"


def _valid_value(f: TsField):
    if f.valid:
        return f.valid[0]
    if f.base == "string":
        if f.guid:
            return GUID
        if f.iso_date:
            return "2024-05-01T10:00:00.000Z"
        if f.uri:
            return "https://example.com/x"
        return "x"
    if f.base == "number":
        if f.min is not None:
            return int(f.min) if float(f.min).is_integer() else f.min
        return 1
    if f.base == "boolean":
        return True
    if f.base == "object":
        return _valid_payload(f.object_class) if f.object_class else {"k": 1}
    if f.base == "array":
        if f.element_class is not None:
            return [_valid_payload(f.element_class)]
        if f.element_base == "number":
            return [1]
        if f.element_base == "string":
            return ["x"]
        return []
    if f.base == "date":
        return "2024-05-01T10:00:00.000Z"
    return "x"


def _valid_payload(cls: TsClass) -> dict:
    return {f.name: _valid_value(f) for f in cls.fields if f.required}


def _probes(f: TsField):
    """(label, value | MISSING, joi_accepts)"""
    yield ("missing", MISSING, not f.required)
    yield ("null", None, f.allow_null)
    yield ("valid", _valid_value(f), True)
    if f.base == "string":
        yield ("empty", "", f.allow_empty)
        yield ("number", 123, False)
        yield ("bool", True, False)
        if f.trim:
            yield ("whitespace", "   ", f.allow_empty)
        if f.valid:
            yield ("not-valid", "zz_not_a_valid_value", False)
            for v in f.valid:
                yield (f"valid:{v}", v, True)
        if f.guid:
            yield ("not-guid", "not-a-guid", False)
        if f.iso_date:
            yield ("not-iso", "yesterday", False)
            yield ("iso-date-only", "2024-05-01", True)
        if f.uri:
            yield ("not-uri", "not a uri", False)
    elif f.base == "number":
        yield ("string-num", str(_valid_value(f)), True)
        yield ("garbage", "abc", False)
        yield ("bool", True, False)
        yield ("float", 0.5, not f.integer and not f.positive is None and (f.min is None or 0.5 >= f.min) and (f.max is None or 0.5 <= f.max) and not (f.positive and 0.5 <= 0))
        if f.positive:
            yield ("zero", 0, False)
            yield ("negative", -1, False)
        if f.min is not None:
            yield ("below-min", f.min - 1, False)
        if f.max is not None:
            yield ("above-max", f.max + 1, False)
            yield ("at-max", int(f.max) if float(f.max).is_integer() else f.max, True)
    elif f.base == "boolean":
        yield ("string-true", "true", True)
        yield ("string-false", "false", True)
        yield ("int-1", 1, False)
        yield ("yes", "yes", False)
    elif f.base == "object":
        yield ("array", [], False)
        yield ("string", "x", False)
    elif f.base == "array":
        yield ("object", {}, False)
        yield ("empty-array", [], True)
        if f.element_base == "string":
            yield ("non-string-item", [1], False)
        if f.element_base == "number":
            yield ("non-number-item", ["abc"], False)
    elif f.base == "date":
        yield ("not-date", "nope", False)


class _Missing:
    pass


MISSING = _Missing()


def _accepts(model, payload) -> bool:
    from pydantic import ValidationError

    try:
        model.model_validate(payload)
        return True
    except ValidationError:
        return False


def test_dto_classes_exist(ts_routes, py_classes):
    missing = sorted(set(_reachable_classes(ts_routes)) - set(py_classes))
    assert missing == [], "TS DTO classes with no pydantic model of the same name"


def test_dto_fields_match(ts_routes, py_classes):
    problems = []
    for name, cls in sorted(_reachable_classes(ts_routes).items()):
        model = py_classes.get(name)
        if model is None:
            continue
        py_fields = {
            (finfo.alias or fname) for fname, finfo in model.model_fields.items()
        }
        ts_fields = {f.name for f in cls.fields}
        from tests.buddy_tech_extensions import EXTRA_DTO_FIELDS

        py_fields -= EXTRA_DTO_FIELDS.get(name, set())
        if py_fields != ts_fields:
            problems.append((name, "ts-only", sorted(ts_fields - py_fields), "py-only", sorted(py_fields - ts_fields)))
    assert problems == []


def test_dto_validation_rules(ts_routes, py_classes):
    problems = []
    for name, cls in sorted(_reachable_classes(ts_routes).items()):
        model = py_classes.get(name)
        if model is None:
            continue
        base = _valid_payload(cls)
        if not _accepts(model, base):
            problems.append((name, "<minimal valid payload rejected>", base))
            continue
        for f in cls.fields:
            for label, value, joi_ok in _probes(f):
                if joi_ok is None:
                    continue
                payload = dict(base)
                if value is MISSING:
                    payload.pop(f.name, None)
                else:
                    payload[f.name] = value
                py_ok = _accepts(model, payload)
                if py_ok != joi_ok:
                    problems.append((name, f.name, label, f"joi={joi_ok}", f"py={py_ok}", f.chain))
    assert problems == [], "\n" + "\n".join(map(str, problems))


# ── 3. path params ───────────────────────────────────────────────────────────
def _param_cases(f: TsField):
    if f.base == "string" and f.guid:
        return [("not-a-guid", False), (GUID, True)]
    if f.base == "string":
        return [("anything", True)]
    if f.base == "number":
        cases = [("abc", False), ("7", True)]
        if f.positive:
            cases += [("0", False), ("-3", False)]
        if f.integer:
            cases += [("1.5", False)]
        return cases
    return []


def test_path_param_validation(ts_routes, app):
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    problems = []
    for r in ts_routes:
        params_cls = r.validation.get("params")
        if params_cls is None:
            continue
        for f in params_cls.fields:
            for raw, joi_ok in _param_cases(f):
                url = r.url.replace(":" + f.name, raw)
                for other in re.findall(r":(\w+)", url):
                    url = url.replace(":" + other, GUID if other != "trackChallengeId" else "7")
                res = client.request(r.method, url, json={})
                body = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
                rejected_as_param = (
                    res.status_code == 400
                    and body.get("error_code") == "API_VALIDATION_ERROR"
                    and any(
                        (e.get("loc") or [None])[0] == "path" for e in body.get("errors", [])
                    )
                )
                if rejected_as_param == joi_ok:
                    problems.append((r.method, r.url, f.name, raw, f"joi_ok={joi_ok}", res.status_code))
    assert problems == []
