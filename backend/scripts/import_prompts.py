"""Import a production export of `alan_brain_prompts` (+ `alan_ai_models`).

Usage (from `backend/`):

    ../.venv/bin/python -m scripts.import_prompts EXPORT [EXPORT ...] [--as-global] [--model NAME]

EXPORT is either
  * a JSON file: a list of row dicts with DB column names (`id`, `prompt_key`,
    `category`, `subcategory`, `version`, `model_id`, `challenge_id`, `content`,
    `description`, `is_active`, `created_by`, `created_at`, `updated_at` for
    prompts; `id`, `model_name`, `display_name`, `provider`, `is_active`, ... for
    models). An object `{"alan_brain_prompts": [...], "alan_ai_models": [...]}`
    is accepted too. In a flat list, rows with `prompt_key` are prompts and rows
    with `model_name` are models.
  * a MySQL dump (`.sql`, e.g. `mysqldump --no-create-info --skip-extended-insert=false
    db alan_ai_models alan_brain_prompts`): every
    `INSERT INTO alan_brain_prompts|alan_ai_models [(cols)] VALUES (...),(...);`
    statement is parsed (with or without an explicit column list).

Rows are upserted by `id` (models first, so prompt `model_id`s resolve).

Options:
  --as-global    Set `challenge_id = NULL` on every imported prompt (the local
                 build has no production challenges). When several active rows
                 then collide on (prompt_key, subcategory, NULL), only the most
                 recently updated one stays active.
  --model NAME   Repoint every imported prompt at the local model NAME (an
                 `alan_ai_models` row is created if missing). Without it, prompts
                 keep the hosted model ids (e.g. Claude / GPT) and the brain will
                 try those providers.
  --deactivate-missing-models
                 Set `model_id = NULL` on prompts whose model id was not imported
                 (they then use BUDDY_LLM_MODEL / BUDDY_LLM_FAST_MODEL).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

if __package__ in (None, ""):  # allow `python scripts/import_prompts.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from buddy.db import db_session, init_db  # noqa: E402

logger = logging.getLogger("buddy.scripts.import_prompts")

PROMPT_TABLE = "alan_brain_prompts"
MODEL_TABLE = "alan_ai_models"


# ── MySQL dump parsing ───────────────────────────────────────────────────────
_INSERT_RE = re.compile(
    r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?(?P<table>\w+)`?\s*(?:\((?P<cols>[^)]*)\))?\s*VALUES\s*",
    re.I,
)
_ESCAPES = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a", "\\": "\\", "'": "'", '"': '"'}


def _parse_values(sql: str, pos: int) -> tuple[list[list[Any]], int]:
    """Parses `(v, v, ...), (...) ;` starting at `pos`. Returns rows + end pos."""
    rows: list[list[Any]] = []
    n = len(sql)
    while pos < n:
        while pos < n and sql[pos] in " \t\r\n,":
            pos += 1
        if pos >= n or sql[pos] == ";":
            return rows, pos + 1
        if sql[pos] != "(":
            raise ValueError(f"unexpected character {sql[pos]!r} at {pos} in VALUES list")
        pos += 1
        row: list[Any] = []
        while True:
            while sql[pos] in " \t\r\n":
                pos += 1
            ch = sql[pos]
            if ch in ("'", '"'):
                quote = ch
                pos += 1
                buf: list[str] = []
                while True:
                    c = sql[pos]
                    if c == "\\":
                        nxt = sql[pos + 1]
                        buf.append(_ESCAPES.get(nxt, nxt))
                        pos += 2
                    elif c == quote:
                        if pos + 1 < n and sql[pos + 1] == quote:  # '' escape
                            buf.append(quote)
                            pos += 2
                        else:
                            pos += 1
                            break
                    else:
                        buf.append(c)
                        pos += 1
                row.append("".join(buf))
            else:
                m = re.compile(r"[^,)]*").match(sql, pos)
                token = m.group(0).strip()
                pos = m.end()
                if token.upper() == "NULL":
                    row.append(None)
                elif re.fullmatch(r"-?\d+", token):
                    row.append(int(token))
                elif re.fullmatch(r"-?\d+\.\d*(e-?\d+)?", token, re.I):
                    row.append(float(token))
                elif token.lower().startswith("_binary"):
                    row.append(token)
                else:
                    row.append(token)
            while sql[pos] in " \t\r\n":
                pos += 1
            if sql[pos] == ",":
                pos += 1
                continue
            if sql[pos] == ")":
                pos += 1
                break
            raise ValueError(f"unexpected character {sql[pos]!r} at {pos} in row")
        rows.append(row)
    return rows, pos


def _table_columns(table: str) -> list[str]:
    from buddy.models.buddy import BuddyAiModel, BuddyBrainPrompt

    model = BuddyBrainPrompt if table == PROMPT_TABLE else BuddyAiModel
    return [c.name for c in model.__table__.columns]


def parse_sql_dump(text: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {PROMPT_TABLE: [], MODEL_TABLE: []}
    pos = 0
    while True:
        m = _INSERT_RE.search(text, pos)
        if not m:
            break
        table = m.group("table")
        rows, pos = _parse_values(text, m.end())
        if table not in out:
            continue
        cols = (
            [c.strip().strip("`") for c in m.group("cols").split(",")]
            if m.group("cols")
            else _table_columns(table)
        )
        for row in rows:
            if len(row) != len(cols):
                raise ValueError(f"{table}: row has {len(row)} values but {len(cols)} columns")
            out[table].append(dict(zip(cols, row)))
    return out


def parse_json_export(text: str) -> dict[str, list[dict[str, Any]]]:
    data = json.loads(text)
    out: dict[str, list[dict[str, Any]]] = {PROMPT_TABLE: [], MODEL_TABLE: []}
    if isinstance(data, dict):
        out[PROMPT_TABLE].extend(data.get(PROMPT_TABLE) or [])
        out[MODEL_TABLE].extend(data.get(MODEL_TABLE) or [])
        return out
    for row in data:
        if not isinstance(row, dict):
            continue
        if "prompt_key" in row:
            out[PROMPT_TABLE].append(row)
        elif "model_name" in row:
            out[MODEL_TABLE].append(row)
    return out


def load_export(path: Path) -> dict[str, list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json" or text.lstrip()[:1] in ("[", "{"):
        return parse_json_export(text)
    return parse_sql_dump(text)


# ── upsert ───────────────────────────────────────────────────────────────────
def _dt(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, datetime):
        return value
    s = str(value).strip().replace("T", " ").rstrip("Z")
    s = re.sub(r"[+-]\d{2}:\d{2}$", "", s)
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _int_flag(value: Any, default: int = 1) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        return 1 if value.strip().lower() in ("1", "true", "b'1'", "\x01") else 0
    return 1 if int(value) else 0


def _chunks(rows: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    yield from rows


def import_rows(
    exports: dict[str, list[dict[str, Any]]],
    as_global: bool = False,
    model_name: Optional[str] = None,
    deactivate_missing_models: bool = False,
) -> dict[str, int]:
    from buddy.models.buddy import BuddyAiModel, BuddyBrainPrompt
    from buddy.services.buddy.brain.brain_fallback_policy import infer_provider

    init_db()
    stats = {"modelsUpserted": 0, "promptsCreated": 0, "promptsUpdated": 0, "promptsDeactivated": 0}
    with db_session() as s:
        for row in _chunks(exports.get(MODEL_TABLE, [])):
            existing = s.get(BuddyAiModel, int(row["id"])) if row.get("id") is not None else None
            by_name = s.scalars(select(BuddyAiModel).where(BuddyAiModel.model_name == row["model_name"]).limit(1)).first()
            target = existing or by_name
            if target is None:
                target = BuddyAiModel(id=int(row["id"]) if row.get("id") is not None else None)
                s.add(target)
            target.model_name = row["model_name"]
            target.display_name = row.get("display_name")
            target.provider = row.get("provider") or infer_provider(row["model_name"])
            target.is_active = _int_flag(row.get("is_active"))
            s.flush()
            stats["modelsUpserted"] += 1

        local_model_id: Optional[int] = None
        if model_name:
            m = s.scalars(select(BuddyAiModel).where(BuddyAiModel.model_name == model_name).limit(1)).first()
            if m is None:
                m = BuddyAiModel(model_name=model_name, display_name=f"{model_name} (local)", provider=infer_provider(model_name), is_active=1)
                s.add(m)
                s.flush()
            local_model_id = m.id
        known_model_ids = {mid for mid in s.scalars(select(BuddyAiModel.id))}

        touched: list[str] = []
        for row in _chunks(exports.get(PROMPT_TABLE, [])):
            pid = str(row["id"])
            prompt = s.get(BuddyBrainPrompt, pid)
            created = prompt is None
            if created:
                prompt = BuddyBrainPrompt(id=pid)
                s.add(prompt)
            prompt.prompt_key = row["prompt_key"]
            prompt.category = row.get("category") or "system_prompt"
            prompt.subcategory = row.get("subcategory") or None
            prompt.version = str(row.get("version") or "imported")
            model_id = row.get("model_id")
            model_id = int(model_id) if model_id not in (None, "") else None
            if local_model_id is not None:
                model_id = local_model_id
            elif deactivate_missing_models and model_id is not None and model_id not in known_model_ids:
                model_id = None
            prompt.model_id = model_id
            challenge_id = row.get("challenge_id")
            prompt.challenge_id = None if as_global or challenge_id in (None, "") else int(challenge_id)
            prompt.content = row.get("content") or ""
            prompt.description = row.get("description")
            prompt.is_active = _int_flag(row.get("is_active"))
            prompt.created_by = row.get("created_by") or "import"
            if _dt(row.get("created_at")):
                prompt.created_at = _dt(row.get("created_at"))
            if _dt(row.get("updated_at")):
                prompt.updated_at = _dt(row.get("updated_at"))
            s.flush()
            touched.append(pid)
            stats["promptsCreated" if created else "promptsUpdated"] += 1

        if as_global:
            # One active row per (prompt_key, subcategory) at global scope: keep
            # the most recently updated active row.
            seen: set[tuple[str, Optional[str]]] = set()
            rows = s.scalars(
                select(BuddyBrainPrompt)
                .where(BuddyBrainPrompt.challenge_id.is_(None), BuddyBrainPrompt.is_active == 1)
                .order_by(BuddyBrainPrompt.updated_at.desc())
            )
            for p in rows:
                key = (p.prompt_key, p.subcategory)
                if key in seen:
                    p.is_active = 0
                    stats["promptsDeactivated"] += 1
                else:
                    seen.add(key)
            s.flush()

    try:
        from buddy.container import Container
        from buddy.services.buddy.brain.prompt_store import PromptStore

        Container.get(PromptStore).invalidate()
    except Exception:  # noqa: BLE001
        pass
    return stats


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import alan_brain_prompts / alan_ai_models exports.")
    parser.add_argument("exports", nargs="+", type=Path, help="JSON export(s) or MySQL dump(s)")
    parser.add_argument("--as-global", action="store_true", help="null every prompt's challenge_id")
    parser.add_argument("--model", dest="model_name", help="repoint every prompt at this local model")
    parser.add_argument("--deactivate-missing-models", action="store_true", help="null unknown model ids")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    merged: dict[str, list[dict[str, Any]]] = {PROMPT_TABLE: [], MODEL_TABLE: []}
    for path in args.exports:
        parsed = load_export(path)
        for table, rows in parsed.items():
            merged[table].extend(rows)
        logger.info("[import] %s: %s prompts, %s models", path, len(parsed[PROMPT_TABLE]), len(parsed[MODEL_TABLE]))
    stats = import_rows(merged, args.as_global, args.model_name, args.deactivate_missing_models)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
