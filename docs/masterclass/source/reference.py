"""Generated sections of the Engineering Reference, built from the code inventory and source files.
Values of settings are taken only from code defaults; secret-like names never show a value."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SECRETISH = re.compile(r"SECRET|KEY|TOKEN|PASSWORD|PASS\b", re.I)


def _inv() -> dict:
    return json.loads((HERE / "generated" / "inventory.json").read_text(encoding="utf-8"))


def cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").strip()


def _prefixes(files: list[dict]) -> dict[str, str]:
    out = {}
    for f in files:
        if f["path"].endswith(".py") and ("/api/" in f["path"] or f["path"] in ("voice/server.py", "backend/alan/main.py")):
            text = (ROOT / f["path"]).read_text(encoding="utf-8", errors="replace")
            m = re.search(r'router\s*=\s*APIRouter\(\s*prefix="([^"]*)"', text)
            out[f["path"]] = m.group(1) if m else ""
    return out


def _defaults() -> dict[str, str]:
    pat = re.compile(r'(?:_env|_int|_float|_bool|os\.environ\.get|_flag|getenv)\(\s*"([A-Z0-9_]+)"\s*,\s*("?[^",)]*"?)')
    out: dict[str, str] = {}
    for p in list((ROOT / "backend" / "alan").rglob("*.py")) + [ROOT / "voice" / "server.py"]:
        for m in pat.finditer(p.read_text(encoding="utf-8", errors="replace")):
            name, val = m.group(1), m.group(2).strip().strip('"')
            if name not in out:
                out[name] = "(not shown)" if SECRETISH.search(name) else val
    return out


def _call_types() -> list[tuple[str, str, str, str]]:
    text = (ROOT / "backend/alan/services/alan/brain/brain_llm_client.py").read_text(encoding="utf-8")
    block = text[text.index("CALL_TIMEOUTS_MS"):text.index("FAST_TIER_CALL_TYPES = (")]
    timeouts = re.findall(r'"([a-z0-9_]+)":\s*([\d_]+)', block)
    retries_block = text[text.index("CALL_RETRIES"):text.index("CALL_TIMEOUTS_MS")]
    retries = dict(re.findall(r'"([a-z0-9_]+)":\s*(\d+)', retries_block))
    fast_block = text[text.index("FAST_TIER_CALL_TYPES = ("):text.index("VISION_CALL_TYPES")]
    fast = set(re.findall(r'"([a-z0-9_]+)"', fast_block))
    rows = []
    for name, ms in timeouts:
        ms_i = int(ms.replace("_", ""))
        r = retries.get(name, "1" if ms_i <= 15000 else "3")
        rows.append((name, f"{ms_i / 1000:g} s", r, "live" if name in fast else "background"))
    return rows


def generated_markdown() -> str:
    inv = _inv()
    files = inv["files"]
    pre = _prefixes(files)
    out: list[str] = []

    # Module index
    out.append("# Module index (generated)\n")
    out.append("Every in-scope source file with its line count and the first line of its module docstring "
               "(blank where the file has none). Paths under `backend/alan/` are shortened.\n")
    groups = defaultdict(list)
    for f in files:
        if f["category"] in ("backend", "frontend", "voice", "script", "tool", "evaluation"):
            groups[f["category"]].append(f)
    names = {"backend": "Backend (backend/alan)", "frontend": "Frontend (frontend/src)", "voice": "Voice server",
             "script": "Operational scripts (backend/scripts)", "tool": "Tools", "evaluation": "Evaluation harnesses"}
    for cat in ("backend", "frontend", "voice", "script", "evaluation", "tool"):
        out.append(f"\n## {names[cat]} ({len(groups[cat])} files)\n")
        out.append("| File | Lines | Purpose (docstring) |\n|---|---|---|")
        for f in sorted(groups[cat], key=lambda x: x["path"]):
            out.append(f"| `{cell(f['path'].replace('backend/alan/', ''))}` | {f['lines']} | {cell(f.get('doc', ''))[:150]} |")

    # API
    out.append("\n# API route inventory (generated)\n")
    out.append(f"{len(inv['routes'])} route decorators. The full path is the router prefix plus the decorator path. "
               "The SPA fallback route in `main.py` serves the built frontend.\n")
    out.append("| Method | Full path | Module |\n|---|---|---|")
    for r in sorted(inv["routes"], key=lambda r: (r["file"], r["path"], r["method"])):
        prefix = pre.get(r["file"], "")
        full = (prefix + r["path"]) or "/"
        out.append(f"| {r['method']} | `{cell(full)}` | `{cell(r['file'].replace('backend/alan/', ''))}` |")

    # Tables
    out.append("\n# Database tables (generated)\n")
    out.append(f"{len(inv['tables'])} SQLAlchemy tables. Platform tables (`user_list_v4`, `dv2_*`, `ms2_*`, …) mirror the hosted platform's schema that Alan reads or writes.\n")
    out.append("| Table | Model class | Module |\n|---|---|---|")
    for t in sorted(inv["tables"], key=lambda t: t["table"]):
        out.append(f"| `{t['table']}` | `{t['class']}` | `{cell(t['file'].replace('backend/alan/', ''))}` |")

    # Settings
    out.append("\n# Settings (generated)\n")
    out.append("Environment variable names found in the code and `.env.example`. The default column shows the "
               "fallback written in the code where one could be read statically; secret-like names never show a value. "
               "`.env` itself was not read.\n")
    defaults = _defaults()
    where = defaultdict(set)
    for f in files:
        for e in f.get("env", []):
            where[e].add(Path(f["path"]).name)
    out.append("| Setting | Code default | Referenced in |\n|---|---|---|")
    for e in sorted(inv["env"]):
        d = defaults.get(e, "")
        refs = ", ".join(sorted(where[e]))[:90]
        out.append(f"| `{e}` | {cell(d)[:40] if d else '—'} | {cell(refs)} |")

    # Call types
    out.append("\n# LLM call types (generated)\n")
    out.append("From `CALL_TIMEOUTS_MS`, `CALL_RETRIES` and `FAST_TIER_CALL_TYPES` in `brain_llm_client.py`. Budgets are "
               "multiplied by `ALAN_LLM_TIMEOUT_MULTIPLIER` (default 4) for local models; résumé calls use 10 s, capped at "
               "45 s, with no retries.\n")
    out.append("| Call type | Budget | Retries | Tier |\n|---|---|---|---|")
    for name, b, r, tier in _call_types():
        out.append(f"| `{name}` | {b} | {r} | {tier} |")

    # Prompts
    out.append("\n# Seed prompts (generated)\n")
    out.append("| Prompt file | Lines |\n|---|---|")
    for f in sorted((x for x in files if x["category"] == "prompt"), key=lambda x: x["path"]):
        out.append(f"| `{cell(f['path'].replace('backend/prompts/', ''))}` | {f['lines']} |")

    # Tests
    out.append("\n# Test files (generated)\n")
    tests = [f for f in files if f["category"] == "test" and f.get("tests")]
    out.append(f"{sum(f['tests'] for f in tests)} test functions in {len(tests)} files (parametrised tests expand further at run time).\n")
    out.append("| Test file | Test functions |\n|---|---|")
    for f in sorted(tests, key=lambda x: x["path"]):
        out.append(f"| `{cell(f['path'].replace('backend/tests/', ''))}` | {f['tests']} |")
    return "\n".join(out) + "\n"
