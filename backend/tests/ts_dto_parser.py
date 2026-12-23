"""Static parser for the ORIGINAL TypeScript Buddy routes and their joiful DTOs.

Used by `tests/test_route_parity.py` so the expected route table and the
request/response validation rules are always derived from the TS source
(`/Users/.../vetting_engine`, read-only) instead of a hand-copied list.

* `parse_routes()` → one `TsRoute` per `router.<method>(...)` call in the Buddy
  router files: method, full URL (`/api` + the exported/imported `url` constant
  or the string literal), whether `auth` / `adminAuth` are in the chain, the
  `JoiRequestValidation({...})` classes, the `NewResponseBuilder(...)` class and
  status code (or `raw` for the res.json/res.send bypass routes).
* `resolve_class(file, name)` → `TsClass` with its joiful fields (`TsField`),
  following imports / re-exports / `extends`.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

TS_ROOT = Path(
    os.environ.get(
        "BUDDY_TS_REPO",
        str(Path(__file__).resolve().parents[3] / "vetting_engine"),
    )
)

ROUTE_GLOBS = [
    "server/router/api/alan/**/*.ts",
    "server/router/api/alan_interview/**/*.ts",
    "server/router/api/admin/alan/**/*.ts",
    "server/router/api/admin/alan_prompts/**/*.ts",
    "server/router/api/challenge/alan_interview/**/*.ts",
    "server/router/api/challenge/[[]trackChallengeId]/network_probe.ts",
]


# ── low-level scanning helpers ───────────────────────────────────────────────
def _match_paren(src: str, start: int) -> int:
    """index of the bracket closing the one at `start` (handles strings)."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = [pairs[src[start]]]
    i = start + 1
    while i < len(src):
        ch = src[i]
        if ch in "'\"`":
            q = ch
            i += 1
            while i < len(src) and src[i] != q:
                if src[i] == "\\":
                    i += 1
                i += 1
        elif ch == "/" and src[i : i + 2] == "//":
            i = src.index("\n", i)
        elif ch == "/" and src[i : i + 2] == "/*":
            i = src.index("*/", i) + 1
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in ")]}":
            if ch != stack[-1]:
                raise ValueError(f"unbalanced at {i}")
            stack.pop()
            if not stack:
                return i
        i += 1
    raise ValueError("unterminated")


def _split_top(args: str) -> list[str]:
    """split a call's argument text on top-level commas."""
    out, depth, cur, i = [], 0, "", 0
    while i < len(args):
        ch = args[i]
        if ch in "'\"`":
            j = i + 1
            while args[j] != ch:
                j += 2 if args[j] == "\\" else 1
            cur += args[i : j + 1]
            i = j + 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    if cur.strip():
        out.append(cur.strip())
    return out


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", lambda m: " " * len(m.group(0)), src, flags=re.S)
    return re.sub(r"(?m)(^|[^:'\"])//[^\n]*", lambda m: m.group(1), src)


@lru_cache(maxsize=None)
def _read(path: Path) -> str:
    return _strip_comments(path.read_text())


def _resolve_module(from_file: Path, spec: str) -> Optional[Path]:
    if spec.startswith("."):
        base = (from_file.parent / spec).resolve()
    elif spec.startswith("server/") or spec.startswith("shared/"):
        base = TS_ROOT / spec
    else:
        return None
    for cand in (base.with_suffix(".ts"), base / "index.ts", Path(str(base) + ".ts")):
        if cand.exists():
            return cand
    return None


def _imports(path: Path) -> dict[str, tuple[str, str]]:
    """local name → (module spec, exported name)."""
    out: dict[str, tuple[str, str]] = {}
    for m in re.finditer(r"import\s+(?:type\s+)?\{([^}]*)\}\s*from\s*'([^']+)'", _read(path)):
        for part in m.group(1).split(","):
            part = part.strip()
            if not part:
                continue
            if " as " in part:
                orig, local = [p.strip() for p in part.split(" as ")]
            else:
                orig = local = part
            out[local] = (m.group(2), orig)
    return out


# ── joiful field model ───────────────────────────────────────────────────────
@dataclass
class TsField:
    name: str
    base: str  # string | number | boolean | object | array | date | any
    required: bool = False
    allow_null: bool = False
    allow_empty: bool = False
    integer: bool = False
    positive: bool = False
    min: Optional[float] = None
    max: Optional[float] = None
    valid: Optional[list] = None
    guid: bool = False
    iso_date: bool = False
    trim: bool = False
    uri: bool = False
    object_class: Optional["TsClass"] = None
    element_class: Optional["TsClass"] = None
    element_base: Optional[str] = None  # array items primitive: string|number
    element_field: Optional["TsField"] = None  # parsed `.items((j) => j.<chain>)`
    chain: str = ""


@dataclass
class TsClass:
    name: str
    file: Path
    fields: list[TsField] = field(default_factory=list)

    def field_map(self) -> dict[str, TsField]:
        return {f.name: f for f in self.fields}


def _parse_literal_list(text: str, ctx_file: Path) -> list:
    text = text.strip()
    m = re.fullmatch(r"Object\.values\((\w+)\)", text)
    if m:
        return _enum_values(ctx_file, m.group(1))
    if text.startswith("["):
        text = text[1:-1]
    vals = []
    for item in _split_top(text):
        item = item.strip()
        if item[:1] in "'\"":
            vals.append(item[1:-1])
        elif re.fullmatch(r"-?\d+(\.\d+)?", item):
            vals.append(float(item) if "." in item else int(item))
        elif item == "null":
            vals.append(None)
        elif item:
            vals.append(item)
    return vals


def _enum_values(ctx_file: Path, enum_name: str) -> list:
    src = _read(ctx_file)
    m = re.search(r"enum\s+" + enum_name + r"\s*\{([^}]*)\}", src)
    if not m:
        imp = _imports(ctx_file).get(enum_name)
        if not imp:
            raise LookupError(f"enum {enum_name} not found from {ctx_file}")
        target = _resolve_module(ctx_file, imp[0])
        return _enum_values(target, imp[1])
    vals = []
    for entry in _split_top(m.group(1)):
        if "=" in entry:
            v = entry.split("=", 1)[1].strip()
            vals.append(v[1:-1] if v[:1] in "'\"" else v)
        elif entry.strip():
            vals.append(entry.strip())
    return vals


def _parse_chain(chain_src: str) -> list[tuple[str, str]]:
    """'.string().guid().required()' → [('string',''), ('guid',''), ('required','')]"""
    calls = []
    i = 0
    while i < len(chain_src):
        m = re.compile(r"\s*\.\s*(\w+)\s*\(").match(chain_src, i)
        if not m:
            break
        open_idx = m.end() - 1
        close = _match_paren(chain_src, open_idx)
        calls.append((m.group(1), chain_src[open_idx + 1 : close].strip()))
        i = close + 1
    return calls


def _field_from_chain(name: str, calls: list[tuple[str, str]], ctx_file: Path) -> TsField:
    f = TsField(name=name, base=calls[0][0], chain=".".join(c for c, _ in calls))
    first_args = calls[0][1]
    if first_args:
        m = re.search(r"objectClass\s*:\s*(\w+)", first_args)
        if m:
            f.object_class = resolve_class(ctx_file, m.group(1))
        m = re.search(r"elementClass\s*:\s*(\w+)", first_args)
        if m:
            if m.group(1) in ("Number", "String", "Boolean"):
                f.element_base = m.group(1).lower()
            else:
                f.element_class = resolve_class(ctx_file, m.group(1))
    for call, args in calls[1:]:
        if call == "required":
            f.required = True
        elif call == "optional":
            f.required = False
        elif call == "allow":
            for v in _parse_literal_list(args, ctx_file):
                if v is None:
                    f.allow_null = True
                elif v == "":
                    f.allow_empty = True
        elif call == "valid":
            f.valid = _parse_literal_list(args, ctx_file)
        elif call == "integer":
            f.integer = True
        elif call == "positive":
            f.positive = True
        elif call == "min":
            f.min = float(args)
        elif call == "max":
            f.max = float(args)
        elif call == "guid":
            f.guid = True
        elif call == "isoDate":
            f.iso_date = True
        elif call == "trim":
            f.trim = True
        elif call == "uri":
            f.uri = True
        elif call == "items":
            m = re.search(r"=>\s*\w+", args)
            if m:
                item_calls = _parse_chain(args[m.end():])
                f.element_field = _field_from_chain(name + "[]", item_calls, ctx_file)
                f.element_base = f.element_field.base
        elif call == "empty":
            pass
        else:
            raise ValueError(f"unhandled joiful call .{call}() on {name} in {ctx_file}")
    return f


def _class_fields(body: str, ctx_file: Path) -> list[TsField]:
    fields: list[TsField] = []
    for m in re.finditer(r"@jf\b", body):
        i = m.end()
        calls = []
        # first call is `.type(...)`
        j = i
        while True:
            mm = re.compile(r"\s*\.\s*(\w+)\s*\(").match(body, j)
            if not mm:
                break
            close = _match_paren(body, mm.end() - 1)
            calls.append((mm.group(1), body[mm.end() : close].strip()))
            j = close + 1
        fm = re.compile(r"\s*(?:readonly\s+)?(\w+)\s*[?!]?\s*[:;]").match(body, j)
        if not fm or not calls:
            raise ValueError(f"could not parse decorator near {body[i:i+80]!r} in {ctx_file}")
        fields.append(_field_from_chain(fm.group(1), calls, ctx_file))
    return fields


@lru_cache(maxsize=None)
def resolve_class(ctx_file: Path, name: str) -> TsClass:
    src = _read(ctx_file)
    m = re.search(r"(?:export\s+)?class\s+" + re.escape(name) + r"\b\s*(?:extends\s+(\w+)\s*)?\{", src)
    if m:
        body_start = m.end() - 1
        body = src[body_start + 1 : _match_paren(src, body_start)]
        cls = TsClass(name=name, file=ctx_file)
        if m.group(1):
            parent = resolve_class(ctx_file, m.group(1))
            cls.fields.extend(parent.fields)
        cls.fields.extend(_class_fields(body, ctx_file))
        return cls
    imp = _imports(ctx_file).get(name)
    if imp:
        target = _resolve_module(ctx_file, imp[0])
        if target is None:
            raise LookupError(f"cannot resolve module {imp[0]} from {ctx_file}")
        resolved = resolve_class(target, imp[1])
        return TsClass(name=name, file=resolved.file, fields=resolved.fields)
    raise LookupError(f"class {name} not found from {ctx_file}")


# ── route parsing ────────────────────────────────────────────────────────────
@dataclass
class TsRoute:
    method: str
    url: str  # '/api/buddy/sessions/:sessionId/start'
    file: Path
    auth: bool
    admin_auth: bool
    validation: dict[str, TsClass]  # loc → class
    response: Optional[TsClass]  # None for raw routes
    status: int = 200
    raw: bool = False
    rate_limited: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.method, self.url)


def _url_const(path: Path) -> Optional[str]:
    m = re.search(r"export\s+const\s+url\s*=\s*'([^']+)'", _read(path))
    return m.group(1) if m else None


def _resolve_url(path: Path, expr: str) -> str:
    expr = expr.strip()
    if expr[:1] in "'\"":
        return expr[1:-1]
    if expr == "url":
        local = _url_const(path)
        if local:
            return local
        imp = _imports(path).get("url")
        target = _resolve_module(path, imp[0])
        value = _url_const(target)
        if value is None:
            raise LookupError(f"no url const in {target}")
        return value
    raise ValueError(f"unsupported url expr {expr!r} in {path}")


def parse_routes() -> list[TsRoute]:
    routes: list[TsRoute] = []
    files: list[Path] = []
    for g in ROUTE_GLOBS:
        files.extend(sorted(TS_ROOT.glob(g)))
    for path in files:
        src = _read(path)
        for m in re.finditer(r"router\s*\.\s*(get|post|put|patch|delete)\s*\(", src):
            close = _match_paren(src, m.end() - 1)
            args = _split_top(src[m.end() : close])
            url = "/api" + _resolve_url(path, args[0])
            chain = args[1:]
            names = [a.strip() for a in chain]
            validation: dict[str, TsClass] = {}
            response = None
            status = 200
            raw = False
            for a in chain:
                jm = re.match(r"JoiRequestValidation\s*\(\s*\{(.*)\}\s*\)\s*$", a, re.S)
                if jm:
                    for part in _split_top(jm.group(1)):
                        loc, cls = [p.strip() for p in part.split(":")]
                        validation[loc] = resolve_class(path, cls)
                rm = re.match(r"NewResponseBuilder\s*\((.*)\)\s*$", a, re.S)
                if rm:
                    rargs = _split_top(rm.group(1))
                    response = resolve_class(path, rargs[0])
                    if len(rargs) >= 4:
                        status = int(rargs[3])
            if response is None:
                raw = True
            routes.append(
                TsRoute(
                    method=m.group(1).upper(),
                    url=url,
                    file=path,
                    auth="auth" in names,
                    admin_auth="adminAuth" in names,
                    validation=validation,
                    response=response,
                    status=status,
                    raw=raw,
                    rate_limited=any("RateLimit" in n or n.startswith("rateLimit") for n in names),
                )
            )
    return routes
