"""Company packs: the rounds, style and values of 10 companies for 8 jobs. Two more jobs use the closest of them.

`company_packs.json` is a copy of docs/company-packs.json. Every pack says how
sure it is, so the start screen never shows an estimate as a fact.
"""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from buddy.services.buddy.blueprint import rules

PACKS_FILE = Path(__file__).with_name("company_packs.json")
STALE_MONTHS = 6
# Other names people type for the same company.
_ALIASES = {"facebook": "meta", "meta platforms": "meta", "aws": "amazon", "amazon web services": "amazon",
            "alphabet": "google", "google deepmind": "google", "open ai": "openai"}
_COMPANY_ENDINGS = re.compile(r"\b(?:inc|llc|ltd|limited|corp|corporation|company|com|technologies|india|pvt)\b\.?")


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    """The whole file. Do not change the result: it is shared."""
    return json.loads(PACKS_FILE.read_text(encoding="utf-8"))


def clean_name(name: Optional[str]) -> str:
    text = _COMPANY_ENDINGS.sub(" ", re.sub(r"[.,]", " ", (name or "").lower()))
    return re.sub(r"\s+", " ", text).strip()


def company_key(name: Optional[str]) -> Optional[str]:
    """The pack key for a key or a typed name, or None for a company without a pack."""
    text = clean_name(name)
    text = _ALIASES.get(text, text)
    return text if text in load()["companies"] else None


# Jobs without rounds of their own use those of the closest job. That is our guess, so it is shown as an estimate.
_CLOSEST = {"data_engineer": "software_developer", "data_analyst": "business_analyst"}


def _nearest(roles: dict[str, Any], role: Optional[str]) -> Optional[dict[str, Any]]:
    if role in _CLOSEST and role not in roles:
        closest = _CLOSEST[role]
        return {**roles[closest], "basis": "estimate", "sources": [], "note": f"Based on the rounds for a {rules.ROLES[closest].lower()}, the closest job with known rounds."}
    return roles.get(role or "")


def pack_for(company: Optional[str], role: Optional[str]) -> Optional[dict[str, Any]]:
    """The pack for one company and job, with its label and source links filled in. None when there is no such
    company. A job without a pack (role "other") gives the company's style and values with no rounds."""
    key = company_key(company)
    if key is None:
        return None
    data = load()
    info = data["companies"][key]
    pack = _nearest(info["roles"], role)
    basis = pack["basis"] if pack else "estimate"
    ai = info["aiTools"]
    return {
        "company": key,
        "name": info["name"],
        "group": info["group"],
        "style": info["style"],
        "values": list(info["values"]),
        "aiRule": "" if ai["basis"] == "not_found" else ai["rule"],
        "usualMinutes": info["usualMinutes"],
        "rounds": [dict(r) for r in pack["rounds"]] if pack else [],
        "note": pack["note"] if pack else "",
        "basis": {
            "key": basis,
            "label": data["basisLabels"][basis],
            "sources": [data["sources"][s] for s in (pack["sources"] if pack else [])],
        },
        "version": data["version"],
        "checked": data["checked"],
    }


def usual_rounds(role: Optional[str]) -> list[dict[str, Any]]:
    """The rounds most companies have for this job."""
    roles = load()["roles"]
    info = roles.get(role or "") or roles.get(_CLOSEST.get(role or "", ""))
    return [dict(r) for r in info["usualRounds"]] if info else []


def stale(pack: dict[str, Any], today: date) -> bool:
    """True when the pack was last checked more than 6 months ago, so the screen can say "check again"."""
    checked = date.fromisoformat(pack["checked"])
    months = (today.year - checked.year) * 12 + today.month - checked.month
    return months > STALE_MONTHS or (months == STALE_MONTHS and today.day > checked.day)


def options() -> list[dict[str, str]]:
    """Companies for the start screen."""
    result = []
    for key in rules.COMPANIES:
        pack = pack_for(key, None)
        result.append({"key": key, "label": pack["name"], "group": pack["group"], "style": pack["style"], "aiRule": pack["aiRule"]})
    return result
