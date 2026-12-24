"""Check the compiled Blind problems. Ends with exit code 1 when anything is wrong.

    python tools/blueprint_bank/verify.py

For every problem: the best and the simple solution agree on every test and on 60 new random inputs, every
listed wrong solution fails at least one test, and all fields are there. On the large test the simple
solution may run out of time: that is what the test is for.
"""
from __future__ import annotations

import importlib
import json
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dsl  # noqa: E402
from runner import FAILED, WORKERS, run, same  # noqa: E402

from buddy.tech.constants import problem_coding_topics  # noqa: E402
from buddy.tech.problem_bank import _expected_from_reference, validate_problem  # noqa: E402

RANDOM_INPUTS = 60
SLOW_LIMIT = 2.5


def check_fields(p: dict[str, Any]) -> list[str]:
    bad = validate_problem(p)
    if json.loads(json.dumps(p)) != p:
        bad.append("does not survive a JSON round trip")
    for key in ("constraints", "examples", "topics", "levels", "roles", "optimal_complexity", "pitfalls", "rubric_anchors"):
        if not p.get(key):
            bad.append(f"no {key}")
    extra, sig = p["extra"], p["signature"]
    visible = [t for t in p["tests"] if t["visible"]]
    hidden = [t for t in p["tests"] if not t["visible"]]
    checks = {
        "3 shown tests": len(visible) >= 3, "6 hidden tests": len(hidden) >= 6, "an edge test": any(t["category"] == "edge" for t in hidden),
        "a large test": sum("genSource" in t for t in p["tests"]) == 1, "2 examples": len(p["examples"]) >= 2,
        "no test twice": len({json.dumps(t.get("args")) for t in p["tests"]}) == len(p["tests"]),
        "2 or 3 follow-ups": 2 <= len(p["follow_ups"]) <= 3, "gist": bool(extra.get("gist")) and not set(extra["gist"]) & set("`[]{}()=<>^_*"),
        "blind 75 or 150": extra.get("blind") in (75, 150), "points": len(extra["points"]) == (2 if p["difficulty"] <= 2 else p["difficulty"] if p["difficulty"] < 5 else 4),
        "a topic": bool(problem_coding_topics(p["topics"])), "starter code": sig["python"] in p["starter_code"]["python"] and sig["javascript"] in p["starter_code"]["javascript"],
        "2 wrong solutions": len(extra["wrongSolutions"]) >= (2 if extra["blind"] == 75 else 0), "id fits the column": len(p["id"]) <= 64,
        "one question per probe": all(x["probe"].count("?") == 1 for x in extra["points"]),
    }
    return bad + [f"needs {name}" for name, ok in checks.items() if not ok]


def check(p: dict[str, Any], source: dict[str, Any]) -> tuple[list[str], str]:
    bad = check_fields(p)
    name, mode = p["signature"]["python"], p["signature"]["compare"]
    best, simple = p["reference_solution"]["python"], p["extra"]["bruteForce"]["python"]
    small = [t for t in p["tests"] if "args" in t]
    large = next(t for t in p["tests"] if "genSource" in t)
    big = dsl.make_big(large["genSource"], large["seed"])
    r = random.Random(f"verify:{p['id']}")
    fresh = [source["rnd"](r) for _ in range(RANDOM_INPUTS)]
    inputs = [*[t["args"] for t in small], *fresh]
    a, took, err_a = run(best, name, [*inputs, big], 20)
    b, _t, err_b = run(simple, name, inputs, 20)
    for i, args in enumerate(inputs):
        if not same(a[i], b[i], mode):
            bad.append(f"solutions differ on {json.dumps(args)[:200]}: best {str(a[i])[:80]}, simple {str(b[i])[:80]} {err_a or err_b}")
            break
    bad += [f"stored answer is wrong for {json.dumps(t['args'])[:200]}" for i, t in enumerate(small) if not same(a[i], t["expected"], mode)]
    if a[-1] is FAILED or ("expected" in large and not same(a[-1], large["expected"], mode)):
        bad.append(f"large test: {err_a or 'stored answer is wrong'}")
    if "expected" not in large:   # the app works it out in its own process, where the recursion limit is lower
        try:
            if not same(json.loads(json.dumps(_expected_from_reference(p, big))), a[-1], mode):
                bad.append("the app gets another answer for the large test")
        except Exception as exc:  # noqa: BLE001 - any failure would stop the seeding
            bad.append(f"the app cannot work out the large test: {type(exc).__name__}")
    c, _t, _e = run(simple, name, [big], SLOW_LIMIT)
    speed = "too slow" if c[0] is FAILED else "agrees"
    if speed == "agrees" and not same(c[0], a[-1], mode):
        bad.append("the simple solution gives another answer on the large test")
    for w in p["extra"]["wrongSolutions"]:
        out, _t, _e = run(w["python"], name, [t["args"] for t in small], 3)
        if all(same(x, t["expected"], mode) for x, t in zip(out, small)):
            bad.append(f"a wrong solution passes: {w['why']}")
    # JavaScript: the starter must load, and a stored JavaScript solution must pass (it also checks the adapters).
    js = p["reference_solution"].get("javascript")
    out, _t, err = run(js or p["starter_code"]["javascript"], p["signature"]["javascript"], [t["args"] for t in small][: None if js else 1], 10, "javascript")
    if js and not all(same(x, t["expected"], mode) for x, t in zip(out, small)):
        bad.append(f"the JavaScript solution fails: {err}")
    if "SyntaxError" in err or "Define a function" in err:
        bad.append(f"JavaScript starter: {err}")
    return bad, f"{speed}|{took[-1]:.0f}|{'js' if js else ''}"


def main(problems: list[dict[str, Any]] | None = None) -> None:
    started = time.perf_counter()
    if problems is None:
        problems = json.loads((dsl.ROOT / "backend/buddy/tech/bank/blind.json").read_text("utf8"))
        for path in sorted((dsl.HERE / "problems").glob("*.py")):
            importlib.import_module(f"problems.{path.stem}")
        if len(problems) != 150 or sum(p["extra"]["blind"] == 75 for p in problems) != 75:
            raise SystemExit(f"expected 150 problems with 75 in Blind 75, got {len(problems)}")
    sources = {f"blind:{p['slug']}": p for p in dsl.REGISTRY}
    twice = [k for key in ("id", "title") for k, n in Counter(p[key].lower() for p in problems).items() if n > 1]
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda p: check(p, sources[p["id"]]), problems))
    failed = [f"{p['id']}: {b}" for p, (bad, _n) in zip(problems, results) for b in bad] + [f"used twice: {k}" for k in twice]
    notes = [n.split("|") for _b, n in results]
    tests = [t for p in problems for t in p["tests"]]
    slowest = max(range(len(problems)), key=lambda i: float(notes[i][1]))
    print(f"{len(problems)} problems, {len(tests)} tests ({sum(t['visible'] for t in tests)} shown, {sum(not t['visible'] for t in tests)} hidden)")
    print(f"best and simple solution compared on every small test and {RANDOM_INPUTS} new random inputs each")
    print(f"wrong solutions caught: {sum(len(p['extra']['wrongSolutions']) for p in problems)} listed, in {sum(bool(p['extra']['wrongSolutions']) for p in problems)} problems")
    print(f"large test: simple solution too slow in {sum(n[0] == 'too slow' for n in notes)} problems, finishes and agrees in {sum(n[0] == 'agrees' for n in notes)}; "
          f"slowest best solution {float(notes[slowest][1]):.0f} ms ({problems[slowest]['id']})")
    print("agrees:", ", ".join(p["id"][6:] for p, n in zip(problems, notes) if n[0] == "agrees"))
    print(f"JavaScript: every starter loads, {sum(n[2] == 'js' for n in notes)} full solutions pass")
    print(f"difficulty: {dict(sorted(Counter(p['difficulty'] for p in problems).items()))}; {time.perf_counter() - started:.0f} s")
    if failed:
        raise SystemExit("PROBLEMS:\n" + "\n".join(failed))
    print("OK")


if __name__ == "__main__":
    main()
