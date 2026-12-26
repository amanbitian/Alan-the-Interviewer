"""The practice interviews Buddy had with made-up candidates in its tests, to read in the admin pages.

`scripts/blueprint_gpu_sim.py` writes them as files. They are read from `<data>/simulated-interviews/<run>/<name>.json`
and never enter the database, so they don't count as sessions, scores or progress. `about.txt` in a run says what it was for.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from buddy.config import get_properties
from buddy.errors import NotFoundError
from buddy.services.buddy.blueprint import rules

logger = logging.getLogger(__name__)

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
CANDIDATES = {
    "strong": "Strong candidate", "average": "Average candidate", "weak": "Weak candidate", "vague": "Vague candidate",
    "wrong": "Sure but wrong", "tricky": "Tricky candidate",
}


def _folder() -> Path:
    return Path(get_properties().data_dir) / "simulated-interviews"


@lru_cache(maxsize=256)
def _read(path: Path, changed: float) -> dict[str, Any]:
    """`changed` is part of the key, so a file that was written again is read again."""
    return json.loads(path.read_text(encoding="utf-8"))


def _load(path: Path) -> dict[str, Any] | None:
    """None for a broken file, and for an interview that stopped before the first question."""
    try:
        data = _read(path, path.stat().st_mtime)
    except (OSError, ValueError):
        logger.warning("[test-interviews] %s can't be read", path.name)
        return None
    return data if isinstance(data, dict) and data.get("turns") and data.get("plan") else None


def _summary(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    setup, report = data.get("setup") or {}, data.get("report") or {}
    result = report.get("result") or {}
    return {
        "name": path.stem, "title": data["plan"].get("title") or path.stem,
        "candidate": CANDIDATES.get(data.get("persona"), str(data.get("persona") or "")),
        "sections": list(dict.fromkeys(rules.SECTIONS[turn["section"]] for turn in data["turns"] if turn.get("section") in rules.SECTIONS)),
        "level": rules.LEVELS.get(setup.get("level"), ""), "mode": setup.get("interviewMode") or "",
        "answers": len(data["turns"]), "minutes": data.get("minutesUsed"),
        "verdict": result.get("verdict"), "result": result.get("label"), "score": result.get("performance"),
        "finishedAt": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
    }


def runs() -> list[dict[str, Any]]:
    """The newest run first. Runs without a readable interview are left out."""
    root, out = _folder(), []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True) if root.is_dir() else []:
        interviews = [_summary(path, data) for path in sorted(folder.glob("*.json")) if (data := _load(path))]
        if interviews and _NAME.fullmatch(folder.name):
            about = folder / "about.txt"
            out.append({
                "run": folder.name, "about": about.read_text(encoding="utf-8").strip()[:200] if about.is_file() else folder.name,
                "date": folder.name[:10] if re.match(r"\d{4}-\d\d-\d\d", folder.name) else interviews[0]["finishedAt"][:10],
                "interviews": interviews,
            })
    return out


def _lines(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The conversation as it was spoken. `question` is set where a new prepared question starts."""
    stages = {stage["id"]: stage for stage in data["plan"].get("stages") or []}
    out, before = [], None
    for turn in data["turns"]:
        stage = stages.get(turn.get("stage"), {})
        points = [point.get("point", "") for point in stage.get("points") or []]
        new = turn.get("stage") != before
        before = turn.get("stage")
        out.append({
            "buddy": turn.get("asked") or "", "candidate": turn.get("answer") or "",
            "section": rules.SECTIONS.get(turn.get("section"), ""), "skill": stage.get("skill") or "",
            "question": stage.get("question") if new else None,
            "points": points if new else [],
            "shown": [points[n - 1] for n in turn.get("said") or [] if isinstance(n, int) and 0 < n <= len(points)],
            "seconds": turn.get("seconds"),
        })
    return out


def one(run: str, name: str) -> dict[str, Any]:
    path = _folder() / run / f"{name}.json"
    data = _load(path) if _NAME.fullmatch(run) and _NAME.fullmatch(name) and path.is_file() else None
    if data is None:
        raise NotFoundError("Test interview not found.")
    report = data.get("report") or {}
    return {
        **_summary(path, data), "run": run, "lines": _lines(data), "goodbye": data["turns"][-1].get("reply") or "",
        "why": (report.get("result") or {}).get("why") or [],
        "scores": [{
            "section": part.get("label") or "", "score": part.get("score"),
            "items": [{key: item.get(key) for key in ("label", "score", "quote", "reason")} for item in part.get("items") or []],
        } for part in report.get("sections") or []],
    }
