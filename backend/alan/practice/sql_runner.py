"""Runs practice SQL on throw-away in-memory SQLite databases.

Never touches the app's own database: every run opens a new `:memory:`
connection. Because the SQL is whatever the user typed, the connection is
locked down before it runs:

* ATTACH / DETACH / VACUUM INTO are refused (they could reach files on disk);
* only read-only schema PRAGMAs are allowed;
* a run is interrupted after `TIMEOUT_S`, and value, script and database sizes
  are capped.

SQLite is the engine, so a few functions people know from MySQL / PostgreSQL
interviews are added on top (`_register_functions`).
"""
from __future__ import annotations

import math
import re
import sqlite3
import statistics
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable, Optional

TIMEOUT_S = 3.0
MAX_SQL_CHARS = 50_000
MAX_STATEMENTS = 100
MAX_ROWS = 500
MAX_CHECK_ROWS = 5_000
_MAX_VALUE_BYTES = 1_000_000
_MAX_DB_PAGES = 2_000  # 4 KB pages: 8 MB
_MAX_REPEAT = 100_000
FLOAT_TOLERANCE = 0.006  # two-decimal answers, rounded or not

_ALLOWED_PRAGMAS = {
    "table_info", "table_xinfo", "table_list", "index_list", "index_info", "index_xinfo", "foreign_key_list",
}


class SqlRunError(Exception):
    """The user's SQL failed; the message is shown to them."""


# ── functions SQLite lacks ───────────────────────────────────────────────────
def _day(value: Any) -> Optional[date]:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).strip()).date()
    except ValueError:
        return None


def _date_part(pick: Callable[[date], int]) -> Callable[[Any], Optional[int]]:
    def part(value: Any) -> Optional[int]:
        d = _day(value)
        return None if d is None else pick(d)

    return part


def _datediff(a: Any, b: Any) -> Optional[int]:
    x, y = _day(a), _day(b)
    return None if x is None or y is None else (x - y).days


def _date_trunc(unit: Any, value: Any) -> Optional[str]:
    d = _day(value)
    if d is None or unit is None:
        return None
    u = str(unit).lower()
    if u == "year":
        d = d.replace(month=1, day=1)
    elif u == "quarter":
        d = d.replace(month=3 * ((d.month - 1) // 3) + 1, day=1)
    elif u == "month":
        d = d.replace(day=1)
    elif u == "week":  # ISO weeks start on Monday, as in PostgreSQL
        d = d - timedelta(days=d.weekday())
    elif u != "day":
        return None
    return d.isoformat()


def _text(fn: Callable[..., Any]) -> Callable[..., Any]:
    """NULL in, NULL out."""

    def wrapped(*args: Any) -> Any:
        return None if any(a is None for a in args) else fn(*args)

    return wrapped


def _left(s: Any, n: Any) -> str:
    return str(s)[: int(n)]


def _right(s: Any, n: Any) -> str:
    n = int(n)
    return str(s)[-n:] if n > 0 else ""


def _pad(left: bool) -> Callable[[Any, Any, Any], str]:
    def pad(s: Any, n: Any, fill: Any) -> str:
        text, size, fill = str(s), min(max(int(n), 0), _MAX_REPEAT), str(fill)
        if len(text) >= size or not fill:
            return text[:size]
        extra = (fill * (size // len(fill) + 1))[: size - len(text)]
        return extra + text if left else text + extra

    return pad


def _repeat(s: Any, n: Any) -> str:
    text, n = str(s), max(int(n), 0)
    if len(text) * n > _MAX_REPEAT:
        raise ValueError("REPEAT result is too long")
    return text * n


def _split_part(s: Any, sep: Any, n: Any) -> str:
    parts, n = (str(s).split(str(sep)) if str(sep) else [str(s)]), int(n)
    return parts[n - 1] if 1 <= n <= len(parts) else ""


def _spread(compute: Callable[[list[float]], float], minimum: int) -> type:
    """An aggregate that also works as a window function."""

    class Aggregate:
        def __init__(self) -> None:
            self.values: list[float] = []

        def step(self, value: Any) -> None:
            if value is not None:
                self.values.append(float(value))

        def inverse(self, value: Any) -> None:
            if value is not None:
                self.values.remove(float(value))

        def value(self) -> Optional[float]:
            return compute(self.values) if len(self.values) >= minimum else None

        finalize = value

    return Aggregate


def _register_functions(con: sqlite3.Connection) -> None:
    scalar: list[tuple[str, int, Callable[..., Any]]] = [
        ("YEAR", 1, _date_part(lambda d: d.year)),
        ("MONTH", 1, _date_part(lambda d: d.month)),
        ("DAY", 1, _date_part(lambda d: d.day)),
        ("QUARTER", 1, _date_part(lambda d: (d.month - 1) // 3 + 1)),
        ("DATEDIFF", 2, _datediff),
        ("DATE_TRUNC", 2, _date_trunc),
        ("LEFT", 2, _text(_left)),
        ("RIGHT", 2, _text(_right)),
        ("LPAD", 3, _text(_pad(True))),
        ("RPAD", 3, _text(_pad(False))),
        ("REVERSE", 1, _text(lambda s: str(s)[::-1])),
        ("REPEAT", 2, _text(_repeat)),
        ("SPLIT_PART", 3, _text(_split_part)),
        ("GREATEST", -1, _text(lambda *a: max(a))),
        ("LEAST", -1, _text(lambda *a: min(a))),
    ]
    for name, narg, fn in scalar:
        con.create_function(name, narg, fn, deterministic=True)
    for name, compute, minimum in (
        ("STDDEV", statistics.stdev, 2), ("STDDEV_SAMP", statistics.stdev, 2), ("STDDEV_POP", statistics.pstdev, 1),
        ("VARIANCE", statistics.variance, 2), ("VAR_SAMP", statistics.variance, 2), ("VAR_POP", statistics.pvariance, 1),
        ("MEDIAN", statistics.median, 1),
    ):
        con.create_window_function(name, 1, _spread(compute, minimum))


# ── connections ──────────────────────────────────────────────────────────────
def _authorize(action: int, arg1: Optional[str], _arg2: Optional[str], _db: Optional[str], _source: Optional[str]) -> int:
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() not in _ALLOWED_PRAGMAS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def open_database(script: str = "", image: Optional[bytes] = None) -> sqlite3.Connection:
    """A locked-down in-memory database, from trusted setup SQL or a saved image."""
    con = sqlite3.connect(":memory:", isolation_level=None)
    if image:
        con.deserialize(image)
    con.execute("PRAGMA temp_store = MEMORY")
    con.execute(f"PRAGMA max_page_count = {_MAX_DB_PAGES}")
    con.execute("PRAGMA foreign_keys = ON")
    if script:
        con.executescript(script)
    _register_functions(con)
    con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE_BYTES)
    con.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    con.set_authorizer(_authorize)
    return con


def _start_clock(con: sqlite3.Connection, seconds: Optional[float] = None) -> None:
    deadline = time.monotonic() + (TIMEOUT_S if seconds is None else seconds)
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5_000)


def _explain(err: Exception) -> str:
    text = str(err)
    if "interrupted" in text:
        return f"Stopped after {TIMEOUT_S:g} seconds. Check for a missing join condition or an endless recursion."
    if "not authorized" in text or "too many attached" in text:
        return "This statement is not available here (ATTACH, VACUUM and most PRAGMAs are switched off)."
    if "database or disk is full" in text:
        return "The practice database is full (8 MB). Delete some rows or reset it."
    return text


def _cell(value: Any) -> Any:
    if isinstance(value, bytes):
        return "x'" + value[:64].hex() + ("…'" if len(value) > 64 else "'")
    if isinstance(value, float) and not math.isfinite(value):
        return "Infinity" if value > 0 else "-Infinity"
    return value


# ── statements ───────────────────────────────────────────────────────────────
_COMMENTS = re.compile(r"--[^\n]*|/\*.*?(?:\*/|\Z)", re.S)


def _is_blank(sql: str) -> bool:
    return not _COMMENTS.sub(" ", sql).replace(";", " ").strip()


def split_statements(sql: str) -> list[tuple[str, int]]:
    """[(statement, first line number)]; blank and comment-only parts are dropped."""
    out: list[tuple[str, int]] = []
    start = 0

    def add(end: int) -> None:
        part = sql[start:end]
        if not _is_blank(part):
            lead = len(part) - len(part.lstrip())
            out.append((part.strip(), sql.count("\n", 0, start + lead) + 1))

    for i, ch in enumerate(sql):
        if ch == ";" and sqlite3.complete_statement(sql[start:i + 1]):
            add(i + 1)
            start = i + 1
    add(len(sql))
    return out


def _check_size(sql: str) -> None:
    if len(sql) > MAX_SQL_CHARS:
        raise SqlRunError(f"The script is too long (the limit is {MAX_SQL_CHARS:,} characters).")


def _statement(con: sqlite3.Connection, sql: str) -> dict[str, Any]:
    cur = con.execute(sql)
    try:
        if cur.description is None:
            changed = cur.rowcount
            message = "Done" if changed < 0 else f"{changed} row{'' if changed == 1 else 's'} changed"
            return {"sql": sql, "columns": [], "rows": [], "truncated": False, "message": message}
        rows = cur.fetchmany(MAX_ROWS + 1)
        return {
            "sql": sql,
            "columns": [d[0] for d in cur.description],
            "rows": [[_cell(v) for v in row] for row in rows[:MAX_ROWS]],
            "truncated": len(rows) > MAX_ROWS,
            "message": None,
        }
    finally:
        cur.close()


def run_script(con: sqlite3.Connection, sql: str) -> dict[str, Any]:
    """Run every statement in order; stop at the first error and report it."""
    results: list[dict[str, Any]] = []
    error: Optional[dict[str, Any]] = None
    started = time.perf_counter()
    try:
        _check_size(sql)
        statements = split_statements(sql)
        if not statements:
            raise SqlRunError("There is no SQL to run.")
        if len(statements) > MAX_STATEMENTS:
            raise SqlRunError(f"Too many statements in one run (the limit is {MAX_STATEMENTS}).")
    except SqlRunError as err:
        return {"results": [], "error": {"message": str(err), "statement": None, "line": None}, "elapsedMs": 0}
    _start_clock(con)
    for n, (statement, line) in enumerate(statements, start=1):
        try:
            results.append(_statement(con, statement))
        except (sqlite3.Error, sqlite3.Warning, OverflowError) as err:
            error = {"message": _explain(err), "statement": n, "line": line}
            break
    con.set_progress_handler(None, 0)
    return {"results": results, "error": error, "elapsedMs": round((time.perf_counter() - started) * 1000, 1)}


def describe_tables(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """Tables and views with their columns and row counts, for the schema browser."""
    out = []
    objects = con.execute(
        "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
    ).fetchall()
    for name, kind in objects:
        quoted = '"' + name.replace('"', '""') + '"'
        try:
            _start_clock(con, 1.0)
            columns = [{"name": c[1], "type": c[2], "pk": bool(c[5])} for c in con.execute(f"PRAGMA table_info({quoted})")]
            count = con.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0] if kind == "table" else None
        except sqlite3.Error:  # e.g. a view over a table that was dropped
            columns, count = [], None
        out.append({"name": name, "type": kind, "columns": columns, "rowCount": count})
    con.set_progress_handler(None, 0)
    return out


# ── answers ──────────────────────────────────────────────────────────────────
def query_rows(script: str, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """One query on a fresh database. Raises SqlRunError with a readable message."""
    _check_size(sql)
    statements = split_statements(sql)
    if not statements:
        raise SqlRunError("Write a query first.")
    if len(statements) > 1:
        raise SqlRunError("Submit one query. Use the playground to run several statements.")
    con = open_database(script)
    try:
        _start_clock(con)
        cur = con.execute(statements[0][0])
        if cur.description is None:
            raise SqlRunError("The answer has to return rows: write a SELECT (a WITH ... SELECT is fine).")
        rows = cur.fetchmany(MAX_CHECK_ROWS + 1)
        if len(rows) > MAX_CHECK_ROWS:
            raise SqlRunError(f"The query returns more than {MAX_CHECK_ROWS:,} rows. Check the join conditions.")
        return [d[0] for d in cur.description], rows
    except (sqlite3.Error, sqlite3.Warning, OverflowError) as err:
        raise SqlRunError(_explain(err)) from err
    finally:
        con.close()


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same_cell(got: Any, want: Any) -> bool:
    if _number(got) and _number(want):
        if isinstance(want, int):
            return abs(got - want) < 1e-9
        return abs(got - want) <= FLOAT_TOLERANCE
    return type(got) is type(want) and got == want


def _same_row(got: Iterable[Any], want: Iterable[Any]) -> bool:
    return all(_same_cell(g, w) for g, w in zip(got, want))


def _sort_key(row: Iterable[Any]) -> list[tuple[int, Any]]:
    # NULLs, then numbers, then text; numbers coarsely, so 33.333 sorts beside 33.33.
    return [(0, 0) if v is None else (1, round(v, 1)) if _number(v) else (2, str(v)) for v in row]


def _unmatched(got: list[tuple[Any, ...]], want: list[tuple[Any, ...]]) -> tuple[list, list]:
    """Rows only in `got` and rows only in `want`, counting duplicates."""
    left = sorted(want, key=_sort_key)
    extra = []
    for row in sorted(got, key=_sort_key):
        hit = next((i for i, w in enumerate(left) if _same_row(row, w)), None)
        if hit is None:
            extra.append(row)
        else:
            left.pop(hit)
    return extra, left


def compare(got: list[tuple[Any, ...]], want: list[tuple[Any, ...]], got_columns: list[str], want_columns: list[str],
            ordered: bool) -> Optional[dict[str, Any]]:
    """None when the answers match, else {message, extra, missing}."""
    if len(got_columns) != len(want_columns):
        return {"message": f"Expected {len(want_columns)} column(s) ({', '.join(want_columns)}) but the query returns "
                           f"{len(got_columns)}.", "extra": [], "missing": []}
    if len(got) == len(want) and all(_same_row(g, w) for g, w in zip(got, want)):
        return None
    extra, missing = _unmatched(got, want)
    if not extra and not missing:
        if not ordered:
            return None
        return {"message": "The rows are right but the order is not. Check ORDER BY, including the tie-break.",
                "extra": [], "missing": []}
    if len(got) != len(want):
        message = f"Expected {len(want)} row(s) but the query returns {len(got)}."
    else:
        message = f"{len(missing)} of {len(want)} row(s) do not match."
    show = lambda rows: [[_cell(v) for v in r] for r in rows[:3]]  # noqa: E731
    return {"message": message, "extra": show(extra), "missing": show(missing)}


# ── playground workspaces ────────────────────────────────────────────────────
class Workspaces:
    """Playground databases between runs, so a CREATE TABLE is still there next
    time. Held in memory as database images: a restart starts them fresh."""

    def __init__(self, limit: int = 40) -> None:
        self._limit = limit
        self._images: OrderedDict[tuple[Any, ...], bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[Any, ...]) -> Optional[bytes]:
        with self._lock:
            image = self._images.get(key)
            if image is not None:
                self._images.move_to_end(key)
            return image

    def put(self, key: tuple[Any, ...], image: bytes) -> None:
        with self._lock:
            self._images[key] = image
            self._images.move_to_end(key)
            while len(self._images) > self._limit:
                self._images.popitem(last=False)

    def drop(self, key: tuple[Any, ...]) -> None:
        with self._lock:
            self._images.pop(key, None)


workspaces = Workspaces()


def run_in_workspace(key: tuple[Any, ...], setup: str, sql: Optional[str]) -> dict[str, Any]:
    """Run a script in the user's playground database and keep its changes.
    With `sql=None`, only describe the tables."""
    image = workspaces.get(key)
    con = open_database("" if image else setup, image)
    try:
        out = run_script(con, sql) if sql is not None else {"results": [], "error": None, "elapsedMs": 0}
        if con.in_transaction:  # a BEGIN without COMMIT: keep what was done
            con.commit()
        out["tables"] = describe_tables(con)
        if sql is not None:
            con.set_authorizer(None)  # serialize() reads a PRAGMA that user SQL may not
            workspaces.put(key, con.serialize())
        return out
    finally:
        con.close()
