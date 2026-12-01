"""Phase 1 repository inventory for the Alan masterclass.

Walks the repository, records every relevant source file with its symbols, and writes
generated/inventory.json. Excluded categories are recorded with a reason. The script reads
names only: it never copies values from .env or any data folder.

Run:  python docs/masterclass/source/inventory.py
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / "generated" / "inventory.json"

# (glob, category) for files that are in scope.
INCLUDE = [
    ("backend/alan/**/*.py", "backend"),
    ("backend/scripts/*.py", "script"),
    ("backend/prompts/**/*.md", "prompt"),
    ("backend/tests/**/*.py", "test"),
    ("frontend/src/**/*.ts", "frontend"),
    ("frontend/src/**/*.tsx", "frontend"),
    ("voice/server.py", "voice"),
    ("voice/start_voice.ps1", "voice"),
    ("evaluation/**/*.py", "evaluation"),
    ("evaluation/**/*.mjs", "evaluation"),
    ("evaluation/**/*.js", "evaluation"),
    ("evaluation/**/*.ps1", "evaluation"),
    ("evaluation/**/*.md", "evaluation-report"),
    ("evaluation/**/results/*.json", "evaluation-result"),
    ("evaluation/latency/bench-result.json", "evaluation-result"),
    ("tools/*.py", "tool"),
    ("tools/ts_parity/shims/*.ts", "tool"),
    ("tools/ts_parity/package.json", "config"),
    ("pyproject.toml", "config"),
    ("run.sh", "config"),
    (".env.example", "config"),
    (".env.amd.example", "config"),
    (".gitignore", "config"),
    ("frontend/package.json", "config"),
    ("frontend/vite.config.ts", "config"),
    ("frontend/tsconfig.json", "config"),
    ("frontend/index.html", "config"),
    ("*.md", "doc"),
    ("docs/*.md", "doc"),
    ("docs/*.json", "doc"),
    ("docs/*.html", "doc"),
]

EXCLUDED = [
    (".env", "Contains local secrets and machine settings. Only variable names from .env.example are used."),
    (".venv/, .venv-win/, voice/.venv*", "Third-party packages (vendored dependency source)."),
    ("frontend/node_modules/, tools/ts_parity/node_modules/", "Third-party JavaScript packages."),
    ("frontend/dist/", "Generated production build of frontend/src."),
    ("tools/ts_parity/.bundles/", "Generated esbuild bundles of the upstream TypeScript used by parity tests."),
    ("**/__pycache__/, .pytest_cache/, backend/alan_local.egg-info/", "Build and test caches."),
    ("data/", "Databases, media and candidate test data. May hold personal data; never quoted."),
    ("voice/voices/, voice/server.log", "Recorded voice samples (biometric data) and runtime logs."),
    ("backups/", "Byte copies of earlier code versions; the live tree is the source of truth."),
    ("docs/history/", "Pre-edit snapshots kept for rollback; superseded by the live tree."),
    ("output/, outputs/, tmp/", "Generated reports and scratch output of earlier runs."),
    ("conversation/", "Earlier design conversations and Word documents; not implementation."),
    ("docs/video/", "Binary video, image and subtitle files of an earlier explainer."),
    ("docs/*.patch", "Patch files that duplicate changes already present in the live tree."),
    ("docs/masterclass/", "This documentation set itself."),
]

SKIP_PARTS = {"__pycache__", "node_modules", ".venv", ".venv-win", "dist", ".bundles", "masterclass", "history"}

ROUTE_RE = re.compile(r"@(\w+)\.(get|post|put|patch|delete|websocket)\(\s*[\"']([^\"']*)[\"']")
ENV_RE = re.compile(r"\b(ALAN_[A-Z0-9_]+|JWT_SECRET)\b")
TS_SYM_RE = re.compile(
    r"^\s*export\s+(?:default\s+)?(?:async\s+)?(function|const|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)",
    re.M,
)
TS_FN_RE = re.compile(r"^\s*(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", re.M)


def first_line(doc: str | None) -> str:
    if not doc:
        return ""
    return doc.strip().splitlines()[0][:200]


def py_info(path: Path, text: str) -> dict:
    info: dict = {"symbols": [], "routes": [], "tables": [], "tests": 0, "doc": ""}
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:  # pragma: no cover - reported, not fatal
        info["parse_error"] = str(exc)
        return info
    info["doc"] = first_line(ast.get_docstring(tree))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            info["symbols"].append({"name": node.name, "kind": "function", "line": node.lineno,
                                    "doc": first_line(ast.get_docstring(node))})
        elif isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            info["symbols"].append({"name": node.name, "kind": "class", "line": node.lineno,
                                    "doc": first_line(ast.get_docstring(node)), "methods": methods})
            for n in node.body:
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name) and t.id == "__tablename__" and isinstance(n.value, ast.Constant):
                            info["tables"].append({"table": n.value.value, "class": node.name})
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.isupper():
                    info["symbols"].append({"name": t.id, "kind": "constant", "line": node.lineno, "doc": ""})
    for m in ROUTE_RE.finditer(text):
        info["routes"].append({"router": m.group(1), "method": m.group(2).upper(), "path": m.group(3)})
    info["tests"] = len(re.findall(r"^\s*(?:async\s+)?def test_", text, re.M))
    return info


def ts_info(text: str) -> dict:
    syms = [{"name": m.group(2), "kind": m.group(1), "doc": ""} for m in TS_SYM_RE.finditer(text)]
    names = {s["name"] for s in syms}
    for m in TS_FN_RE.finditer(text):
        if m.group(1) not in names:
            syms.append({"name": m.group(1), "kind": "function", "doc": ""})
            names.add(m.group(1))
    return {"symbols": syms, "routes": [], "tables": [], "tests": 0, "doc": ""}


def collect() -> list[dict]:
    seen: dict[str, dict] = {}
    for pattern, cat in INCLUDE:
        for p in sorted(ROOT.glob(pattern)):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT).as_posix()
            if any(part in SKIP_PARTS for part in p.relative_to(ROOT).parts[:-1]):
                continue
            if rel in seen or rel == ".env":
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            entry = {"path": rel, "category": cat, "lines": text.count("\n") + 1}
            if p.suffix == ".py":
                entry.update(py_info(p, text))
            elif p.suffix in {".ts", ".tsx"}:
                entry.update(ts_info(text))
            else:
                entry.update({"symbols": [], "routes": [], "tables": [], "tests": 0, "doc": ""})
            if cat in {"backend", "config", "script", "voice", "frontend", "tool"}:
                entry["env"] = sorted(set(ENV_RE.findall(text)))
            # Subsystem = second-to-last meaningful folder.
            parts = rel.split("/")
            entry["subsystem"] = "/".join(parts[:-1]) or "(root)"
            seen[rel] = entry
    return list(seen.values())


def main() -> int:
    files = collect()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    routes = [dict(r, file=f["path"]) for f in files for r in f.get("routes", [])]
    tables = [dict(t, file=f["path"]) for f in files for t in f.get("tables", [])]
    env = sorted({e for f in files for e in f.get("env", [])})
    summary = {
        "files": len(files),
        "lines": sum(f["lines"] for f in files),
        "by_category": {},
        "routes": len(routes),
        "tables": len(tables),
        "env_vars": len(env),
        "test_functions": sum(f.get("tests", 0) for f in files),
    }
    for f in files:
        c = summary["by_category"].setdefault(f["category"], {"files": 0, "lines": 0})
        c["files"] += 1
        c["lines"] += f["lines"]
    OUT.write_text(json.dumps({"summary": summary, "excluded": EXCLUDED, "files": files,
                               "routes": routes, "tables": tables, "env": env}, indent=1),
                   encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
