"""Runs our own solutions in plain subprocesses, with the harness and comparison the real sandbox uses."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from buddy.tech.sandbox import JS_HARNESS, PY_HARNESS, outputs_match  # noqa: E402,F401

WORKERS = 8
FAILED = object()   # crashed, timed out or never ran


def run(code: str, name: str, inputs: list[list[Any]], timeout: float = 10, language: str = "python") -> tuple[list[Any], list[float], str]:
    """(output per input, milliseconds per input, first error). A case that did not finish gives FAILED."""
    with tempfile.TemporaryDirectory(prefix="blind-") as tmp:
        files = {"solution": code, "harness": PY_HARNESS if language == "python" else JS_HARNESS,
                 "cases": json.dumps([{"idx": i, "args": a} for i, a in enumerate(inputs)])}
        for key, text in files.items():
            Path(tmp, key).write_text(text, "utf8")
        # A set must not get its order from the hash seed, or a problem could pass on one run only.
        head = [sys.executable, "-I", "-B"] if language == "python" else ["node", "--stack-size=4000"]
        try:
            proc = subprocess.run([*head, "harness", "solution", "cases", name], cwd=tmp, capture_output=True, timeout=timeout,
                                  env={**os.environ, "PYTHONUTF8": "1"})
            raw, err = proc.stdout, proc.stderr.decode("utf8", "replace")[-300:]
        except subprocess.TimeoutExpired as exc:
            raw, err = exc.stdout or b"", "time limit"
    out: list[Any] = [FAILED] * len(inputs)
    took = [0.0] * len(inputs)
    for line in raw.decode("utf8", "replace").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if item.get("fatal"):
            err = item["error"]
        elif "idx" in item:
            took[item["idx"]] = item.get("ms", 0.0)
            if item["ok"]:
                out[item["idx"]] = item["actual"]
            else:
                err = err or f"input {item['idx']}: {item['error']}"
    return out, took, err


def same(a: Any, b: Any, mode: str) -> bool:
    return a is not FAILED and b is not FAILED and outputs_match(a, b, mode)
