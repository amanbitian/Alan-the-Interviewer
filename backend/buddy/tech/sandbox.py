"""Code execution for the shared editor.

Function-style problems: the candidate writes one function (or a `Solution`
class method) named in the problem's `signature`; a fixed harness calls it
once per test case with JSON arguments and prints one JSON line per case, so a
timeout still reports every case that finished.

Backends (BUDDY_TECH_SANDBOX):

* ``local``  — a subprocess in a fresh temp dir with a scrubbed environment,
  CPU / file-size / open-file rlimits, an output cap and a wall-clock timeout.
  On macOS it runs under ``sandbox-exec`` with network denied and writes
  allowed only inside the temp dir. Fine for one machine; use docker when
  the server is shared.
* ``docker`` — ``docker run --rm --network none --memory 256m --pids-limit 64
  --read-only`` with the temp dir mounted read-only.

The harness never sees expected outputs; comparison happens here.
"""
from __future__ import annotations

import json
import logging
import math
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from buddy.tech.config import tech_config

logger = logging.getLogger("buddy.tech.sandbox")

SUPPORTED_LANGUAGES = ("python", "javascript", "sql")
# Local addition: SQL problems run the candidate's query on a fresh in-memory
# SQLite database per test case, built from the problem's schema
# (signature["schema"]) and the case's rows (args[0] = {table: [[values]]}).
# It runs in the Python runner, so it needs no extra image.
SQL_CORE = r'''
import sqlite3

def _sql_db(schema, tables):
    con = sqlite3.connect(":memory:")
    con.executescript(schema)
    for table, rows in (tables or {}).items():
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
        if rows:
            marks = ",".join("?" for _ in cols)
            con.executemany(f'INSERT INTO "{table}" VALUES ({marks})', [list(r) for r in rows])
    con.commit()
    con.execute("PRAGMA query_only = ON")
    return con

def _sql_value(v):
    if isinstance(v, float):
        v = round(v, 4)
        return int(v) if v.is_integer() else v
    if isinstance(v, bytes):
        return v.hex()
    return v

def _sql_rows(con, query):
    cur = con.execute(query)
    return [[_sql_value(v) for v in row] for row in cur.fetchall()]
'''

SQL_HARNESS = SQL_CORE + r'''
import json, sqlite3, sys, time

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

emit({"harnessStarted": True})
query = open(sys.argv[1], encoding="utf-8").read().strip()
cases = json.load(open(sys.argv[2], encoding="utf-8"))
schema = open(sys.argv[3], encoding="utf-8").read()
while query.endswith(";"):
    query = query[:-1].rstrip()
if not query:
    emit({"fatal": "compile_error", "error": "Write one SQL query (a SELECT statement)."})
    sys.exit(0)
try:
    probe = _sql_db(schema, {})
    probe.execute("EXPLAIN " + query)
except (sqlite3.Error, sqlite3.Warning) as e:
    emit({"fatal": "compile_error", "error": f"SQL error: {e}"})
    sys.exit(0)
for case in cases:
    t0 = time.perf_counter()
    try:
        con = _sql_db(schema, case["args"][0] if case["args"] else {})
        actual = _sql_rows(con, query)
        emit({"idx": case["idx"], "ok": True, "actual": actual, "stdout": "",
              "ms": round((time.perf_counter() - t0) * 1000, 2)})
    except (sqlite3.Error, sqlite3.Warning) as e:
        emit({"idx": case["idx"], "ok": False, "error": f"SQL error: {e}", "stdout": "",
              "ms": round((time.perf_counter() - t0) * 1000, 2)})
'''
_probe_lock = threading.Lock()
_runner_probes: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}

PY_HARNESS = r'''
import contextlib, copy, io, json, sys, time, traceback
sys.setrecursionlimit(20000)
NAME = sys.argv[3]
src = open(sys.argv[1], encoding="utf-8").read()
cases = json.load(open(sys.argv[2], encoding="utf-8"))

def emit(obj):
    sys.__stdout__.write(json.dumps(obj, default=_default) + "\n")
    sys.__stdout__.flush()

def _default(o):
    if isinstance(o, (set, frozenset)):
        return sorted(o, key=repr)
    if isinstance(o, tuple):
        return list(o)
    if hasattr(o, "__dict__"):
        return repr(o)
    return str(o)

def _tb(exc):
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == "solution.py"]
    where = f" (line {frames[-1].lineno})" if frames else ""
    return f"{type(exc).__name__}: {exc}{where}"

ns = {"__name__": "__candidate__"}
emit({"harnessStarted": True})
try:
    exec(compile(src, "solution.py", "exec"), ns)
except SyntaxError as e:
    emit({"fatal": "compile_error", "error": f"SyntaxError: {e.msg} (line {e.lineno})"})
    sys.exit(0)
except BaseException as e:
    emit({"fatal": "runtime_error", "error": _tb(e)})
    sys.exit(0)

fn = ns.get(NAME)
if fn is None and isinstance(ns.get("Solution"), type):
    fn = getattr(ns["Solution"](), NAME, None)
if not callable(fn):
    emit({"fatal": "compile_error", "error": f"Define a function named `{NAME}`."})
    sys.exit(0)

for case in cases:
    buf = io.StringIO()
    t0 = time.perf_counter()
    try:
        with contextlib.redirect_stdout(buf):
            actual = fn(*copy.deepcopy(case["args"]))
        emit({"idx": case["idx"], "ok": True, "actual": actual, "stdout": buf.getvalue()[-2000:],
              "ms": round((time.perf_counter() - t0) * 1000, 2)})
    except RecursionError as e:
        emit({"idx": case["idx"], "ok": False, "error": "RecursionError: maximum recursion depth exceeded",
              "stdout": buf.getvalue()[-2000:], "ms": round((time.perf_counter() - t0) * 1000, 2)})
    except BaseException as e:
        emit({"idx": case["idx"], "ok": False, "error": _tb(e), "stdout": buf.getvalue()[-2000:],
              "ms": round((time.perf_counter() - t0) * 1000, 2)})
'''

JS_HARNESS = r'''
const fs = require("fs");
const vm = require("vm");
const [, , srcPath, casesPath, NAME] = process.argv;
const src = fs.readFileSync(srcPath, "utf8");
const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));
const out = (o) => process.stdout.write(JSON.stringify(o, (k, v) => (v instanceof Set ? [...v] : v instanceof Map ? Object.fromEntries(v) : v === undefined ? null : v)) + "\n");
const logs = [];
const sandbox = { console: { log: (...a) => logs.push(a.map(String).join(" ")), error: (...a) => logs.push(a.map(String).join(" ")) }, Math, JSON, Map, Set, Array, Object, Number, String, Boolean, BigInt, Infinity, NaN, parseInt, parseFloat, isNaN, isFinite, Symbol, Error, TypeError, RangeError };
vm.createContext(sandbox);
let fn;
out({ harnessStarted: true });
try {
  vm.runInContext(src + `\n;globalThis.__buddy_fn = (typeof ${NAME} !== "undefined") ? ${NAME} : ((typeof Solution !== "undefined") ? (new Solution())[${JSON.stringify(NAME)}] : undefined);`, sandbox, { filename: "solution.js" });
  fn = sandbox.__buddy_fn;
} catch (e) {
  out({ fatal: e instanceof SyntaxError ? "compile_error" : "runtime_error", error: `${e.name}: ${e.message}` });
  process.exit(0);
}
if (typeof fn !== "function") { out({ fatal: "compile_error", error: `Define a function named \`${NAME}\`.` }); process.exit(0); }
for (const c of cases) {
  logs.length = 0;
  const t0 = process.hrtime.bigint();
  try {
    const actual = fn(...JSON.parse(JSON.stringify(c.args)));
    out({ idx: c.idx, ok: true, actual, stdout: logs.join("\n").slice(-2000), ms: Number(process.hrtime.bigint() - t0) / 1e6 });
  } catch (e) {
    const line = String(e && e.stack || "").match(/solution\.js:(\d+)/);
    out({ idx: c.idx, ok: false, error: `${e && e.name || "Error"}: ${e && e.message || e}${line ? ` (line ${line[1]})` : ""}`, stdout: logs.join("\n").slice(-2000), ms: Number(process.hrtime.bigint() - t0) / 1e6 });
  }
}
'''


@dataclass
class TestCase:
    idx: int
    args: list[Any]
    expected: Any
    visible: bool = False
    category: str = "basic"
    weight: float = 1.0


@dataclass
class CaseResult:
    idx: int
    passed: bool
    category: str
    visible: bool
    weight: float
    runtime_ms: float = 0.0
    error: Optional[str] = None
    # Visible cases only — hidden inputs/outputs never leave the server.
    args: Any = None
    expected: Any = None
    actual: Any = None
    stdout: str = ""


@dataclass
class RunResult:
    passed: int = 0
    failed: int = 0
    total: int = 0
    pass_rate: float = 0.0
    results: list[CaseResult] = field(default_factory=list)
    error_kind: Optional[str] = None  # compile_error | runtime_error | timeout | sandbox_error
    error: Optional[str] = None
    runtime_ms: int = 0

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["results"] = [asdict(r) for r in self.results]
        return d

    @property
    def first_failure(self) -> Optional[CaseResult]:
        return next((r for r in self.results if not r.passed), None)


# ── comparison ───────────────────────────────────────────────────────────────
def _norm(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_norm(v) for v in value]
    if isinstance(value, list):
        return [_norm(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _norm(v) for k, v in value.items()}
    return value


def _sort_key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def outputs_match(actual: Any, expected: Any, mode: str = "exact") -> bool:
    a, e = _norm(actual), _norm(expected)
    if mode == "float":
        try:
            return math.isclose(float(a), float(e), rel_tol=1e-6, abs_tol=1e-6)
        except (TypeError, ValueError):
            return False
    if mode == "unordered" and isinstance(a, list) and isinstance(e, list):
        return sorted(map(_sort_key, a)) == sorted(map(_sort_key, e))
    if mode == "unordered_nested" and isinstance(a, list) and isinstance(e, list):
        def canon(xs: list) -> list[str]:
            return sorted(_sort_key(sorted(x, key=_sort_key) if isinstance(x, list) else x) for x in xs)

        return canon(a) == canon(e)
    if mode == "any_of" and isinstance(e, list):
        return any(a == option for option in e)
    return a == e


# ── execution ────────────────────────────────────────────────────────────────
def _limits(cpu_s: int):
    def apply() -> None:  # pragma: no cover - runs in the child
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        except (ValueError, OSError):
            pass
        if platform.system() == "Linux":
            resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
        os.setsid()

    return apply


def _macos_profile(workdir: str) -> str:
    real = os.path.realpath(workdir)
    return (
        "(version 1)(allow default)(deny network*)"
        "(deny file-write*)"
        f'(allow file-write* (subpath "{real}"))'
        '(allow file-write* (literal "/dev/null"))'
    )


class Sandbox:
    def __init__(self) -> None:
        self.cfg = tech_config()
        self._sandbox_exec = shutil.which("sandbox-exec") if platform.system() == "Darwin" else None

    def _unjailed(self) -> bool:
        """Local fix: the `local` runner is only isolated on macOS (sandbox-exec).
        Elsewhere it would run candidate code with network and file access, so
        it is refused unless BUDDY_TECH_ALLOW_UNJAILED=true (a single-user box)."""
        if self.cfg.sandbox == "docker" or self._sandbox_exec:
            return False
        if os.name == "nt":
            return True
        return os.environ.get("BUDDY_TECH_ALLOW_UNJAILED", "").strip().lower() not in ("1", "true", "yes")

    def available_languages(self) -> list[str]:
        if self._unjailed():
            return []
        langs = []
        if shutil.which(self.cfg.python_bin) or self.cfg.sandbox == "docker":
            langs.append("python")
        if shutil.which(self.cfg.node_bin) or self.cfg.sandbox == "docker":
            langs.append("javascript")
        if "python" in langs:
            langs.append("sql")   # SQL runs in the Python runner
        return langs

    def readiness(self) -> dict[str, Any]:
        if self.cfg.sandbox != "docker":
            return {"backend": self.cfg.sandbox, "languages": {
                lang: lang in self.available_languages() for lang in SUPPORTED_LANGUAGES
            }}
        # Probe the engine and both configured images using the real harness.
        # Serialize probes shared by the health page and new interviews.
        images = (self.cfg.docker_python_image, self.cfg.docker_node_image)
        with _probe_lock:
            cached = _runner_probes.get(images)
            if cached and cached[0] > time.monotonic():
                return cached[1]
            programs = {"python": "def solve(x): return x", "javascript": "function solve(x) { return x; }"}
            languages = {}
            for lang, code in programs.items():
                result = self.run(lang, code, {"name": "solve"}, [
                    TestCase(idx=0, args=[42], expected=42),
                ], timeout_s=20)  # a cold Docker start on Windows can take over 5 s
                languages[lang] = result.passed == 1 and result.error_kind is None
            languages["sql"] = languages["python"]   # same image
            status = {"backend": "docker", "languages": languages}
            _runner_probes[images] = (time.monotonic() + (30 if all(languages.values()) else 5), status)
            return status

    def run(
        self,
        language: str,
        code: str,
        signature: dict[str, Any],
        cases: list[TestCase],
        timeout_s: float,
    ) -> RunResult:
        started = time.perf_counter()
        if self._unjailed():
            return RunResult(error_kind="sandbox_error", error=(
                "The Windows code runner requires Docker." if os.name == "nt" else
                "Running candidate code outside Docker needs macOS, or BUDDY_TECH_ALLOW_UNJAILED=true."))
        if language not in SUPPORTED_LANGUAGES:
            return RunResult(error_kind="sandbox_error", error=f"Unsupported language: {language}")
        if len(code.encode()) > self.cfg.max_code_bytes:
            return RunResult(error_kind="compile_error", error="The code is too large to run.")
        name = signature.get(language) or signature.get("name") or "solve"
        compare = signature.get("compare", "exact")
        payload = [{"idx": c.idx, "args": c.args} for c in cases]

        if language == "sql":
            name = "schema.sql"
            if not signature.get("schema"):
                return RunResult(error_kind="sandbox_error", error="This problem is not a SQL problem.")
        with tempfile.TemporaryDirectory(prefix="buddy-run-") as workdir:
            if language == "sql":
                src, harness = "solution.sql", "harness.py"
                harness_src, interp = SQL_HARNESS, [self.cfg.python_bin, "-I", "-B"]
                with open(os.path.join(workdir, "schema.sql"), "w", encoding="utf-8") as fh:
                    fh.write(signature["schema"])
            elif language == "python":
                src, harness = "solution.py", "harness.py"
                harness_src, interp = PY_HARNESS, [self.cfg.python_bin, "-I", "-B"]
            else:
                src, harness = "solution.js", "harness.js"
                harness_src, interp = JS_HARNESS, [self.cfg.node_bin, "--max-old-space-size=256", "--stack-size=4000"]
            for fname, content in ((src, code), (harness, harness_src), ("cases.json", json.dumps(payload))):
                with open(os.path.join(workdir, fname), "w", encoding="utf-8") as fh:
                    fh.write(content)
            argv_tail = [harness, src, "cases.json", name]
            lines, error_kind, error = self._execute(language, interp, argv_tail, workdir, timeout_s)

        if error_kind == "sandbox_error":
            logger.warning("[CodeRunner] %s: %s", language, error)
            return RunResult(
                error_kind=error_kind, error="The code runner is temporarily unavailable. Please try again.",
                runtime_ms=int((time.perf_counter() - started) * 1000),
            )
        result = self._grade(cases, lines, compare)
        if error_kind and not result.error_kind:
            result.error_kind, result.error = error_kind, error
        result.runtime_ms = int((time.perf_counter() - started) * 1000)
        return result

    def _execute(
        self, language: str, interp: list[str], argv_tail: list[str], workdir: str, timeout_s: float
    ) -> tuple[list[dict], Optional[str], Optional[str]]:
        container_name = None
        if self.cfg.sandbox == "docker":
            image = self.cfg.docker_node_image if language == "javascript" else self.cfg.docker_python_image
            binary = "node" if language == "javascript" else "python"
            container_name = f"buddy-run-{uuid.uuid4().hex}"
            cmd = [
                "docker", "run", "--rm", "--pull=never", "--name", container_name,
                "--network", "none", "--memory", "256m", "--cpus", "1",
                "--pids-limit", "64", "--read-only", "--tmpfs", "/tmp:size=16m", "--security-opt", "no-new-privileges",
                "-v", f"{os.path.realpath(workdir)}:/work:ro", "-w", "/work", image, binary, *interp[1:], *argv_tail,
            ]
            preexec = None
        else:
            cmd = [*interp, *argv_tail]
            if self._sandbox_exec:
                cmd = [self._sandbox_exec, "-p", _macos_profile(workdir), *cmd]
            preexec = _limits(int(math.ceil(timeout_s)) + 1)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "HOME": workdir, "PYTHONHASHSEED": "0"}
        if container_name:
            env = os.environ.copy()
        try:
            proc = subprocess.run(
                cmd, cwd=workdir, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                timeout=timeout_s, preexec_fn=preexec,  # noqa: PLW1509 - limits must apply pre-exec
            )
            out, err, timed_out = proc.stdout, proc.stderr, False
        except subprocess.TimeoutExpired as exc:
            out, err, timed_out = exc.stdout or b"", exc.stderr or b"", True
            if container_name:
                try:
                    subprocess.run(["docker", "rm", "-f", container_name], env=env, capture_output=True, timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    logger.warning("[CodeRunner] Cleanup failed for %s", container_name)
        except OSError as exc:
            return [], "sandbox_error", str(exc)
        out = out[: self.cfg.max_output_bytes]
        lines: list[dict] = []
        for raw in out.decode("utf-8", "replace").splitlines():
            try:
                item = json.loads(raw)
                if isinstance(item, dict):
                    lines.append(item)
            except json.JSONDecodeError:
                continue
        if not any(line.get("harnessStarted") is True for line in lines):
            detail = err.decode("utf-8", "replace").strip()
            return [], "sandbox_error", detail[-500:] or "Runner harness did not start."
        if timed_out:
            return lines, "timeout", f"Time limit exceeded ({timeout_s:g}s)."
        fatal = next((ln for ln in lines if ln.get("fatal")), None)
        if fatal:
            return lines, fatal["fatal"], fatal.get("error")
        if proc.returncode:
            text = err.decode("utf-8", "replace").strip().splitlines()
            return lines, "runtime_error", (text[-1] if text else "The program crashed.")[:500]
        return lines, None, None

    @staticmethod
    def _grade(cases: list[TestCase], lines: list[dict], compare: str) -> RunResult:
        by_idx = {ln["idx"]: ln for ln in lines if isinstance(ln.get("idx"), int)}
        result = RunResult(total=len(cases))
        weight_total = sum(c.weight for c in cases) or 1.0
        weight_passed = 0.0
        for case in cases:
            line = by_idx.get(case.idx)
            if line is None:
                cr = CaseResult(case.idx, False, case.category, case.visible, case.weight, error="Not run (time limit or crash).")
            elif not line.get("ok"):
                cr = CaseResult(case.idx, False, case.category, case.visible, case.weight, line.get("ms", 0.0), line.get("error"), stdout=line.get("stdout", ""))
            else:
                ok = outputs_match(line.get("actual"), case.expected, compare)
                cr = CaseResult(case.idx, ok, case.category, case.visible, case.weight, line.get("ms", 0.0), stdout=line.get("stdout", ""), actual=line.get("actual"))
            if case.visible:
                cr.args, cr.expected = case.args, case.expected
            else:
                cr.actual, cr.stdout = None, ""
            if cr.passed:
                result.passed += 1
                weight_passed += case.weight
            else:
                result.failed += 1
            result.results.append(cr)
        result.pass_rate = round(weight_passed / weight_total, 4)
        return result
