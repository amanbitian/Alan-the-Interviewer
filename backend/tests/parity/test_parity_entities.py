"""Drift guard: TypeORM entity decorators (ORIGINAL TS) vs SQLAlchemy `Base.metadata`.

Parses every `server/domain/entities/alan/*.ts` file (and the platform
entities the port declares in `buddy/models/platform.py`) with regexes over the
decorators, and compares per table:

  * column names (every TS column exists in Python; for Buddy tables also the
    reverse — Python declares no extra columns),
  * nullability, char/varchar length, decimal precision/scale, type family,
  * defaults (presence, and the literal value where TS has one),
  * primary keys,
  * indexes and unique constraints (name, ordered column list, uniqueness),
  * every @JoinColumn target column exists.

Platform tables are a deliberate SUBSET of the hosted schema (only what Buddy
reads), so for them only Python ⊆ TS is enforced.
"""
from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path

import pytest
from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.schema import UniqueConstraint

from buddy.db import Base
from tests.parity.ts_bridge import VE_ROOT

ENTITY_DIR = VE_ROOT / "server" / "domain" / "entities"
ENUMS_TS = VE_ROOT / "server" / "services" / "buddy" / "types" / "enums.ts"


def _load_models():
    import buddy.models.buddy as pkg
    import buddy.models.platform  # noqa: F401

    for m in pkgutil.iter_modules(pkg.__path__):
        importlib.import_module(f"{pkg.__name__}.{m.name}")


# ── TS parsing ──────────────────────────────────────────────────────────────


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"(?m)^\s*//.*$|(?<=[,;{}()\s])//[^\n'\"]*$", "", src)


def _balanced(src: str, open_idx: int) -> int:
    depth = 0
    quote = None
    i = open_idx
    while i < len(src):
        c = src[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced")


def _opt(args: str, key: str):
    m = re.search(r"\b" + key + r"\s*:\s*", args)
    if not m:
        return None
    i = m.end()
    depth = 0
    quote = None
    j = i
    while j < len(args):
        c = args[j]
        if quote:
            if c == "\\":
                j += 2
                continue
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c == "," and depth == 0:
            break
        j += 1
    return args[i:j].strip()


def _ts_enums() -> dict:
    src = ENUMS_TS.read_text()
    out = {}
    for m in re.finditer(r"export enum (\w+)\s*\{([^}]*)\}", src):
        for mm in re.finditer(r"(\w+)\s*=\s*'([^']*)'", m.group(2)):
            out[f"{m.group(1)}.{mm.group(1)}"] = mm.group(2)
    return out


def _local_enums(src: str) -> dict:
    out = {}
    for m in re.finditer(r"enum (\w+)\s*\{([^}]*)\}", src):
        for mm in re.finditer(r"(\w+)\s*=\s*'([^']*)'", m.group(2)):
            out[f"{m.group(1)}.{mm.group(1)}"] = mm.group(2)
    return out


def _default_value(raw: str, enums: dict):
    raw = raw.strip()
    if re.fullmatch(r"\(\)\s*=>\s*null", raw):
        return None
    m = re.fullmatch(r"\(\)\s*=>\s*(['\"])(.*)\1", raw)
    if m:
        inner = m.group(2).strip()
        if inner.upper().startswith("CURRENT_TIMESTAMP") or inner.upper() == "NOW()":
            return "__now__"
        return inner.strip("'")
    m = re.fullmatch(r"'(.*)'", raw)
    if m:
        return m.group(1)
    if raw in enums:
        return enums[raw]
    if re.fullmatch(r"-?\d+(\.\d+)?", raw):
        return str(float(raw)) if "." in raw else raw
    if raw in ("true", "false"):
        return "1" if raw == "true" else "0"
    if raw == "null":
        return None
    return "__expr__:" + raw


def parse_entity(path: Path) -> dict:
    src = _strip_comments(path.read_text())
    enums = {**_ts_enums(), **_local_enums(src)}
    em = re.search(r"@Entity\(\s*(?:\{\s*name:\s*)?'([^']+)'", src)
    if not em:
        return {}
    cls_start = re.search(r"export class \w+", src).start()
    decorators = []
    for m in re.finditer(r"@(\w+)\(", src):
        end = _balanced(src, m.end() - 1)
        decorators.append((m.start(), m.group(1), src[m.end(): end], end + 1))
    columns, props, indexes, joins = {}, {}, [], []
    pending_prop_index = []
    for start, name, args, end in decorators:
        if start < cls_start:
            if name in ("Index", "Unique"):
                im = re.match(r"\s*'([^']+)'\s*,\s*\[([^\]]*)\]", args)
                fields = re.findall(r"'(\w+)'", im.group(2)) if im else re.findall(r"'(\w+)'", args)
                indexes.append(
                    {
                        "name": im.group(1) if im else None,
                        "props": fields,
                        "unique": name == "Unique" or bool(re.search(r"unique:\s*true", args)),
                        "kind": name,
                    }
                )
            continue
        # property this decorator applies to
        rest = src[end:]
        pm = re.match(r"(?:\s*@\w+\((?:[^()]|\([^()]*\))*\))*\s*(\w+)\s*[!?]?\s*[:(]", rest)
        prop = pm.group(1) if pm else None
        if name in ("Column", "PrimaryColumn", "PrimaryGeneratedColumn", "CreateDateColumn", "UpdateDateColumn"):
            pos = re.match(r"\s*'(\w+)'", args)
            col_type = pos.group(1) if pos else (_opt(args, "type") or "").strip("'\"") or None
            cname = (_opt(args, "name") or "").strip("'\"") or None
            if name in ("CreateDateColumn", "UpdateDateColumn"):
                col_type = col_type or "datetime"
            if name == "PrimaryGeneratedColumn":
                col_type = col_type or "int"
            default = _opt(args, "default")
            col = {
                "prop": prop,
                "name": cname or prop,
                "type": col_type,
                "length": int(_opt(args, "length")) if _opt(args, "length") else None,
                "precision": int(_opt(args, "precision")) if _opt(args, "precision") else None,
                "scale": int(_opt(args, "scale")) if _opt(args, "scale") else None,
                "nullable": (_opt(args, "nullable") == "true"),
                "primary": name in ("PrimaryColumn", "PrimaryGeneratedColumn") or _opt(args, "primary") == "true",
                "default": _default_value(default, enums) if default is not None else None,
                "has_default": (default is not None and _default_value(default, enums) is not None)
                or name in ("CreateDateColumn", "UpdateDateColumn"),
                "enum": _opt(args, "enum"),
                "decorator": name,
            }
            columns[col["name"]] = col
            props[prop] = col["name"]
        elif name == "Index":
            pending_prop_index.append(
                {"name": (re.match(r"\s*'([^']+)'", args) or [None, None])[1], "prop": prop,
                 "unique": bool(re.search(r"unique:\s*true", args)), "kind": "Index"}
            )
        elif name == "JoinColumn":
            jn = (_opt(args, "name") or "").strip("'\"")
            if jn:
                joins.append(jn)
    for ix in indexes:
        ix["columns"] = [props.get(p, p) for p in ix["props"]]
    for pix in pending_prop_index:
        indexes.append({"name": pix["name"], "columns": [props.get(pix["prop"], pix["prop"])],
                        "unique": pix["unique"], "kind": "Index"})
    return {"table": em.group(1), "columns": columns, "indexes": indexes, "joins": joins, "file": path.name}


BUDDY_ENTITIES = sorted(p for p in (ENTITY_DIR / "buddy").glob("*.ts") if p.name != "index.ts")


def _platform_entity_files() -> dict:
    out = {}
    if not ENTITY_DIR.exists():
        return out
    for p in ENTITY_DIR.glob("*.ts"):
        m = re.search(r"@Entity\(\s*(?:\{\s*name:\s*)?'([^']+)'", p.read_text())
        if m:
            out[m.group(1)] = p
    return out


# ── Python side ─────────────────────────────────────────────────────────────

TYPE_FAMILIES = {
    "char": (String,),
    "varchar": (String,),
    "uuid": (String,),
    "int": (Integer,),
    "integer": (Integer,),
    "bigint": (BigInteger, Integer),
    "smallint": (SmallInteger, Integer),
    "tinyint": (Integer, SmallInteger, Boolean),
    "json": (JSON,),
    "text": (Text,),
    "mediumtext": (Text,),
    "longtext": (Text,),
    "datetime": (DateTime,),
    "timestamp": (DateTime,),
    "date": (DateTime,),
    "decimal": (Numeric,),
    "float": (Float, Numeric),
    "double": (Float, Numeric),
    "enum": (String,),
    "boolean": (Boolean, Integer),
}


def _py_default(col):
    d = col.default
    sd = col.server_default
    if d is not None:
        if d.is_callable:
            return "__callable__"
        if d.is_clause_element:
            return "__clause__"
        v = d.arg
        if hasattr(v, "value"):
            v = v.value
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, float):
            return str(float(v))
        return str(v)
    if sd is not None:
        txt = str(getattr(sd.arg, "text", sd.arg)).strip("'")
        return "__now__" if "CURRENT_TIMESTAMP" in txt.upper() or "now" in txt.lower() else txt
    return None


def _compare_table(ts: dict, strict: bool) -> list:
    errs = []
    table = Base.metadata.tables.get(ts["table"])
    if table is None:
        return [f"table {ts['table']} missing in Base.metadata"]
    py_cols = {c.name: c for c in table.columns}
    ts_cols = ts["columns"]
    if strict:
        for n in ts_cols:
            if n not in py_cols:
                errs.append(f"{ts['table']}.{n}: missing in Python")
        from tests.buddy_tech_extensions import EXTRA_COLUMNS

        for n in py_cols:
            if n not in ts_cols and n not in EXTRA_COLUMNS.get(ts["table"], set()):
                errs.append(f"{ts['table']}.{n}: extra column in Python")
    else:
        for n in py_cols:
            if n not in ts_cols:
                errs.append(f"{ts['table']}.{n}: Python column not in TS entity")
    for n, tc in ts_cols.items():
        pc = py_cols.get(n)
        if pc is None:
            continue
        where = f"{ts['table']}.{n}"
        ts_null = tc["nullable"] and not tc["primary"]
        if pc.nullable != ts_null:
            errs.append(f"{where}: nullable py={pc.nullable} ts={ts_null}")
        if pc.primary_key != tc["primary"]:
            errs.append(f"{where}: primary py={pc.primary_key} ts={tc['primary']}")
        fam = TYPE_FAMILIES.get((tc["type"] or "").lower())
        if fam and not isinstance(pc.type, fam):
            errs.append(f"{where}: type py={pc.type!r} ts={tc['type']}")
        if tc["type"] in ("char", "varchar") and tc["length"] is not None:
            if getattr(pc.type, "length", None) != tc["length"]:
                errs.append(f"{where}: length py={getattr(pc.type, 'length', None)} ts={tc['length']}")
        if tc["type"] == "decimal":
            if (getattr(pc.type, "precision", None), getattr(pc.type, "scale", None)) != (tc["precision"], tc["scale"]):
                errs.append(f"{where}: decimal py=({pc.type.precision},{pc.type.scale}) ts=({tc['precision']},{tc['scale']})")
        pd = _py_default(pc)
        if tc["has_default"]:
            if pd is None and not (tc["primary"] and tc["decorator"] == "PrimaryGeneratedColumn"):
                errs.append(f"{where}: TS has default {tc['default']!r}, Python none")
            elif tc["default"] not in (None, "__now__") and not str(tc["default"]).startswith("__expr__"):
                if pd not in ("__callable__", "__clause__") and pd != str(tc["default"]):
                    errs.append(f"{where}: default py={pd!r} ts={tc['default']!r}")
        elif pd is not None and not tc["primary"] and strict:
            errs.append(f"{where}: Python default {pd!r} but TS has none")
    # indexes / unique constraints
    py_ix = {}
    for ix in table.indexes:
        py_ix[ix.name] = ([c.name for c in ix.columns], bool(ix.unique))
    for con in table.constraints:
        if isinstance(con, UniqueConstraint) and con.name:
            py_ix[con.name] = ([c.name for c in con.columns], True)
    for ix in ts["indexes"]:
        if not ix["name"]:
            match = [k for k, v in py_ix.items() if v == (ix["columns"], ix["unique"])]
            if not match:
                errs.append(f"{ts['table']}: unnamed {ix['kind']} {ix['columns']} missing")
            continue
        got = py_ix.get(ix["name"])
        if got is None:
            errs.append(f"{ts['table']}: index {ix['name']} missing")
        elif got != (ix["columns"], ix["unique"]):
            errs.append(f"{ts['table']}: index {ix['name']} py={got} ts={(ix['columns'], ix['unique'])}")
    if strict:
        ts_names = {ix["name"] for ix in ts["indexes"]}
        for name in py_ix:
            if name not in ts_names:
                errs.append(f"{ts['table']}: extra index/unique {name} in Python")
    for j in ts["joins"]:
        if strict and j not in py_cols:
            errs.append(f"{ts['table']}: join column {j} missing")
    return errs


pytestmark = pytest.mark.skipif(not ENTITY_DIR.exists(), reason="vetting_engine repo not available")


@pytest.mark.parametrize("path", BUDDY_ENTITIES, ids=[p.stem for p in BUDDY_ENTITIES])
def test_buddy_entity_matches_metadata(path):
    _load_models()
    ts = parse_entity(path)
    assert ts and ts["columns"], f"could not parse {path.name}"
    errs = _compare_table(ts, strict=True)
    assert not errs, "\n".join(errs)


# Hosted tables that have NO TypeORM entity: the hosted code reaches them only
# through a raw join in a query builder, so there is no entity file to compare
# the local model with. `tpm_countries` is joined by
# `DeveloperDetailRepository.getProfileCountryByUserId` (M5 v4 Location v2).
RAW_TABLES_WITHOUT_ENTITY = {"tpm_countries"}


def test_platform_entities_match_metadata():
    _load_models()
    files = _platform_entity_files()
    buddy_tables = {parse_entity(p)["table"] for p in BUDDY_ENTITIES}
    errs = []
    checked = 0
    for name in Base.metadata.tables:
        if name in buddy_tables or name in RAW_TABLES_WITHOUT_ENTITY:
            continue
        path = files.get(name)
        if path is None:
            from tests.buddy_tech_extensions import EXTRA_TABLES

            if name in EXTRA_TABLES:
                continue
            errs.append(f"{name}: no TS entity found")
            continue
        errs += _compare_table(parse_entity(path), strict=False)
        checked += 1
    assert checked > 0
    assert not errs, "\n".join(errs)


def test_parser_sanity():
    ts = parse_entity(ENTITY_DIR / "buddy" / "AlanInterviewSession.ts")
    assert ts["table"] == "alan_interview_sessions"
    assert ts["columns"]["status"]["default"] == "created"
    assert ts["columns"]["role_applied"]["length"] == 500 and ts["columns"]["role_applied"]["nullable"]
    assert {"name": "idx_sessions_user", "columns": ["user_id"]}.items() <= {
        k: v for k, v in next(i for i in ts["indexes"] if i["name"] == "idx_sessions_user").items()
    }.items()
