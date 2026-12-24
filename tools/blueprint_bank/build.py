"""Turn the 150 Blind walkthroughs into interview problems: backend/buddy/tech/bank/blind.json.

    python tools/blueprint_bank/build.py [topic file name ...]    # names: check only those files, write nothing

problems/*.py hold what the walkthroughs do not have (see dsl.py). Every expected value is the output of the
walkthrough's own solution. Hidden tests are the listed edge cases, random cases with different answers, and
random cases that catch a wrong solution the listed ones miss. Then run verify.py.
"""
from __future__ import annotations

import importlib
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dsl  # noqa: E402
from runner import FAILED, WORKERS, run, same  # noqa: E402

OUT = dsl.ROOT / "backend/buddy/tech/bank/blind.json"
PRACTICE = dsl.ROOT / "frontend/src/pages/practice/data"
LEVELS = {1: ["L3"], 2: ["L3", "L4"], 3: ["L3", "L4", "L5"], 4: ["L4", "L5"], 5: ["L5", "L6"]}
MINUTES = {1: 10, 2: 15, 3: 25, 4: 35, 5: 40}
POINTS = {1: 2, 2: 2, 3: 3, 4: 4, 5: 4}
STOP = set("a an the is are was be can could should will do does did i we you it to in on for and or if my what how which when where "
           "than then with as at by from have has any there more one same many much that this not also every all count".split())


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def facts(p: dict[str, Any]) -> list[dict[str, Any]]:
    """The clarification table: the listed answers plus size and return value. A keyword belongs to one row only,
    because a tie between two rows makes the matcher give up."""
    rows = [(q, a, []) for q, a in p["facts"]]
    rows.append(("How big can the input be?", ". ".join(p["limits"]) + ".", ["how big", "how large", "how long", "size", "limits", "constraints"]))
    rows.append(("What should I return?", p["ret"], ["return", "output", "result"]))
    seen: dict[str, int] = {}
    for q, _a, extra in rows:
        for w in set(words(q)) | set(extra):
            seen[w] = seen.get(w, 0) + 1
    return [{"q": q, "a": a, "keywords": [*extra, *[w for w in dict.fromkeys(words(q)) if len(w) > 2 and w not in STOP and seen[w] == 1 and w not in extra]]}
            for q, a, extra in rows]


def mutate(code: str, change: tuple, slug: str) -> dict[str, str]:
    if len(change) == 2:
        return {"why": change[0], "python": change[1].strip("\n") + "\n"}
    why, old, new = change
    code = re.sub(r"\s{2,}#.*$", "", code, flags=re.M)   # the walkthrough comments would explain the mistake away
    if old not in code:
        raise SystemExit(f"{slug}: the wrong solution's text is not in the best solution: {old!r}")
    return {"why": why, "python": code.replace(old, new, 1)}


def show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def company_tags() -> dict[str, list[str]]:
    """Title -> companies from the Practice section: the fallback when the local company list is missing."""
    out: dict[str, list[str]] = {}
    for path in PRACTICE.glob("*.ts"):
        for title, tags in re.findall(r"^\s*\['((?:[^'\\]|\\.)+)', '[EMH]', '(?:[^'\\]|\\.)*', '((?:[^'\\]|\\.)*)'", path.read_text("utf8"), re.M):
            out[title.replace("\\'", "'")] = [{"facebook": "meta"}.get(c.strip().lower(), c.strip().lower()) for c in tags.split(",") if c.strip()]
    return out


def compile_problem(p: dict[str, Any], guide: dict[str, Any], tags: dict[str, list[str]]) -> dict[str, Any]:
    slug, mode = p["slug"], p.get("mode", "exact")
    s = dsl.starter(p)
    best = (p.get("ref") or guide["code"]).strip("\n") + "\n"
    has_entry = f"def {s['entry']}(" in best
    ref = best + ("" if has_entry else s["tail_py"])

    def whole(code: str) -> str:
        code = code.strip("\n") + "\n"
        return code if f"def {s['entry']}(" in code else code + s["tail_py"]

    brute = whole(p["brute"])
    wrong = [{"why": w["why"], "python": whole(w["python"])} for w in (mutate(best, c, slug) for c in p.get("wrong", []))]
    r = random.Random(f"build:{slug}")
    fixed = [*p["vis"], *p["edge"]]
    seen = {show(a) for a in fixed}
    pool = []
    for _ in range(120):
        args = p["rnd"](r)
        if show(args) not in seen and len(pool) < 60:
            seen.add(show(args))
            pool.append(args)
    seed = sum(map(ord, slug))
    big = dsl.make_big(p["big"], seed)
    inputs = [*fixed, *pool, big]
    expected, took, err = run(ref, s["entry"], inputs, 20)
    if FAILED in expected:
        raise SystemExit(f"{slug}: the best solution failed on {show(inputs[expected.index(FAILED)])[:300]}: {err}")
    if took[-1] > 2500:
        raise SystemExit(f"{slug}: the best solution needs {took[-1]:.0f} ms on the large input")
    # Hidden random cases: first any that catch a wrong solution the fixed cases miss, then different answers.
    chosen: list[int] = []
    base = range(len(fixed))
    spare = range(len(fixed), len(inputs) - 1)
    for w in wrong:
        out, _t, _e = run(w["python"], s["entry"], inputs[:-1], 4)
        if all(x is FAILED for x in out):   # a busy computer: try once more before a time-out counts as caught
            out, _t, _e = run(w["python"], s["entry"], inputs[:-1], 15)
        bad = {i for i in range(len(inputs) - 1) if not same(out[i], expected[i], mode)}
        bad = {i for i in bad if out[i] is not FAILED} or bad   # a wrong answer is better proof than a crash
        if not bad & {*base, *chosen}:
            chosen += [i for i in spare if i in bad][:2]
    answers = {show(expected[i]) for i in [*base, *chosen]}
    for i in sorted(spare, key=lambda i: -len(show(inputs[i]))):
        if len(chosen) >= max(4, 7 - len(p["edge"])):
            break
        if i not in chosen and show(expected[i]) not in answers:
            chosen.append(i)
            answers.add(show(expected[i]))
    chosen += [i for i in spare if i not in chosen][:max(0, max(3, 6 - len(p["edge"])) - len(chosen))]
    n_vis = len(p["vis"])
    tests = [{"args": inputs[i], "expected": expected[i], "visible": i < n_vis, "category": "basic" if i < n_vis or i in spare else "edge"}
             for i in [*base, *sorted(chosen)]]
    large: dict[str, Any] = {"genSource": p["big"], "seed": seed, "visible": False, "category": "large", "weight": 2}
    if len(show(expected[-1])) < 30000:   # a bigger answer is computed from the best solution when the bank is seeded
        large["expected"] = expected[-1]
    notes = p.get("why", [])
    examples = [{"input": ", ".join(f"{k} = {show(v)}" for k, v in zip(s["params"], a)),
                 "output": show(e) + (f"  ({notes[i]})" if i < len(notes) and notes[i] else "")}
                for i, (a, e) in enumerate(zip(p["vis"], expected))][:3]
    idea, cost = dsl.spoken(guide["idea"]), f"{guide['time'][0]} time, {guide['space'][0]} memory"
    point, probe = p["trap"]
    insight = {"point": f"Finds the key idea. {idea}", "probe": p.get("probe", "Why does this approach work here?")}
    points = {2: [insight, {"point": point, "probe": probe}],
              3: [insight, {"point": point, "probe": probe},
                  {"point": f"States the cost with a reason: {cost}. {guide['time'][1]}.", "probe": "How much time and memory does it need, and why?"}],
              4: [insight, {"point": point, "probe": probe},
                  {"point": f"States the cost with a reason: {cost}. {guide['time'][1]}.", "probe": "How much time and memory does it need, and why?"},
                  {"point": f"Compares it with the simple way. {dsl.spoken(guide['simple'])}",
                   "probe": "What is the simplest solution you can think of, and where does it break down?"}]}[POINTS[p["difficulty"]]]
    companies = next((tags[t] for t in [guide["title"], *guide["also"]] if t in tags), [])
    return {
        "id": f"blind:{slug}", "kind": "coding", "title": p.get("title", guide["title"]), "statement": p["text"],
        "constraints": p["limits"], "examples": examples, "difficulty": p["difficulty"], "topics": p["topics"], "levels": LEVELS[p["difficulty"]],
        "roles": ["general"], "expected_minutes": p.get("minutes", MINUTES[p["difficulty"]]),
        "optimal_complexity": {"time": guide["time"][0], "space": guide["space"][0]},
        "clarifications": facts(p),
        "hint_ladder": [*p["hints"], p.get("third", idea), dsl.spoken("The full plan. " + " ".join(guide["steps"]))],
        "follow_ups": [{"id": f"fu{i + 1}", "spoken": q, "escalation": min(i + 1, 3), "expectedAnswer": a} for i, (q, a) in enumerate(p["follow"])],
        "rubric_anchors": {"problem_solving": {"3": "Reaches the best approach with at most a direction hint.", "5": "Unaided, and handles a follow-up well."},
                           "verification": {"3": f"Tests the main special case: {point}", "5": "Tests edge cases, large input and the special case unprompted."}},
        "pitfalls": [dsl.spoken(w) for w in guide["watch"]],
        "signature": {"python": s["entry"], "javascript": dsl.camel(s["entry"]), "params": s["params"], "compare": mode},
        "starter_code": {"python": s["py"], "javascript": s["js"]},
        "reference_solution": {"approach": guide["idea"], "complexity": cost, "python": ref,
                               **({"javascript": p["js"].strip("\n") + "\n" + s["tail_js"]} if p.get("js") else {})},
        "tests": [*tests, large],
        "extra": {"blind": guide["blind"], "guide": slug, "gist": p["gist"], "points": points, "writes": s["writes"],
                  "companies": companies, "bruteForce": {"approach": guide["simple"], "python": brute}, "wrongSolutions": wrong},
    }


def main(names: list[str]) -> None:
    partial = "--partial" in names   # write what exists while problems are still being added
    names = [n for n in names if n != "--partial"]
    for path in sorted((dsl.HERE / "problems").glob("*.py")):
        if not names or path.stem in names:
            importlib.import_module(f"problems.{path.stem}")
    guides, tags = dsl.walkthroughs(), company_tags()
    unknown = [p["slug"] for p in dsl.REGISTRY if p["slug"] not in guides]
    missing = [] if names or partial else sorted(set(guides) - {p["slug"] for p in dsl.REGISTRY})
    if unknown or missing:
        raise SystemExit(f"no walkthrough: {unknown}; no problem: {missing}")

    def one(p: dict[str, Any]) -> Any:
        try:
            return compile_problem(p, guides[p["slug"]], tags)
        except (SystemExit, Exception) as exc:  # noqa: BLE001 - show every broken problem at once
            return f"{p['slug']}: {type(exc).__name__} {exc}"

    with ThreadPoolExecutor(WORKERS) as pool:
        built = list(pool.map(one, dsl.REGISTRY))
    broken = [b for b in built if isinstance(b, str)]
    if broken:
        raise SystemExit("\n".join(broken))
    if names:
        import verify

        verify.main(built)
        return
    order = list(guides)
    built.sort(key=lambda b: order.index(b["extra"]["guide"]))
    body = ",\n".join(json.dumps(b, ensure_ascii=False, separators=(",", ":")) for b in built)
    OUT.write_text(f"[\n{body}\n]\n", "utf8", newline="\n")
    print(f"{len(built)} problems, {OUT.stat().st_size // 1024} KB -> {OUT.relative_to(dsl.ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
