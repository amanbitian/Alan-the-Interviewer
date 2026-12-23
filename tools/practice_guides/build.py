"""Build the Coding practice walkthroughs (Blind 75 and Blind 150).

    python tools/practice_guides/build.py

Reads content/*.txt and writes frontend/src/pages/practice/guides/*.json.
Every Python solution is run against its TEST lines, and every dry-run table is
recorded from a real run, so a wrong solution fails the build.

Content format (one block per question, `## id | title` starts a topic primer):

    ### slug | Title | 75 or 150 | other titles used in the bank; ...
    EX     input -> output, as shown to the reader
    IDEA   the key insight
    BRUTE  the obvious approach and why it is slow
    - a step (one line each)
    DIAG   kind | data | options | caption        (see `diagram`)
    CODE ... END
    RUN    the call that is traced; `call == value` is also a test
    TRACE  text on a code line | Column=expression | ...
           Records the values just before that line runs; start the text with
           `>` to record just after it.
    ROWS   Header | Header, then `| cell | cell` lines: a hand-written table
    TEST   an expression that must be true
    TIME / SPACE   cost | reason
    WATCH  a common mistake
"""
from __future__ import annotations

import copy
import json
import re
import sys
from collections import Counter, OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PRACTICE = HERE.parents[1] / "frontend" / "src" / "pages" / "practice"
OUT = PRACTICE / "guides"
MAX_ROWS = 14
sys.setrecursionlimit(5000)


# ── helpers available to the solutions and tests ────────────────────────────
class ListNode:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val, self.left, self.right = val, left, right


def ll(values, cycle=None):
    """List -> linked list. `cycle` is the index the tail points back to."""
    nodes = [ListNode(v) for v in values]
    for a, b in zip(nodes, nodes[1:]):
        a.next = b
    if cycle is not None:
        nodes[-1].next = nodes[cycle]
    return nodes[0] if nodes else None


def vals(node):
    out = []
    while node:
        out.append(node.val)
        node = node.next
    return out


def tree(values):
    """Level-order list (None = missing child) -> binary tree."""
    if not values:
        return None
    root = TreeNode(values[0])
    queue, i = deque([root]), 1
    while queue and i < len(values):
        node = queue.popleft()
        for side in ("left", "right"):
            if i < len(values) and values[i] is not None:
                setattr(node, side, TreeNode(values[i]))
                queue.append(getattr(node, side))
            i += 1
    return root


def tvals(root):
    out, queue = [], deque([root])
    while queue:
        node = queue.popleft()
        out.append(node.val if node else None)
        if node:
            queue += [node.left, node.right]
    while out and out[-1] is None:
        out.pop()
    return out


def find(root, val):
    if not root or root.val == val:
        return root
    return find(root.left, val) or find(root.right, val)


def mut(fn, *args):
    """Call an in-place function and return the changed first argument."""
    fn(*args)
    return args[0]


def ops(obj, *calls):
    """Run (method, *args) calls on an object and collect the results."""
    return [getattr(obj, name)(*args) for name, *args in calls]


HELPERS = dict(ListNode=ListNode, TreeNode=TreeNode, ll=ll, vals=vals, tree=tree, tvals=tvals, find=find, mut=mut, ops=ops)


def show(v: Any, top: bool = True) -> str:
    if v is None:
        return "None"
    if isinstance(v, ListNode):
        out, seen = [], set()
        while v and id(v) not in seen and len(out) < 7:
            seen.add(id(v))
            out.append(str(v.val))
            v = v.next
        return "→".join(out) + ("→…" if v else "")
    if isinstance(v, TreeNode):
        return str(v.val)
    if isinstance(v, float) and v in (float("inf"), float("-inf")):
        return "∞" if v > 0 else "-∞"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, str):
        return v if top and v else repr(v)
    if isinstance(v, (set, frozenset)) and not v:
        return "set()"
    if isinstance(v, (set, frozenset)):
        s = "{" + ", ".join(show(x, False) for x in sorted(v, key=lambda x: (isinstance(x, str), x))) + "}"
    elif isinstance(v, dict):
        s = "{" + ", ".join(f"{show(k, False)}: {show(x, False)}" for k, x in v.items()) + "}"
    elif isinstance(v, (list, deque)):
        s = "[" + ", ".join(show(x, False) for x in v) + "]"
    elif isinstance(v, tuple):
        s = "(" + ", ".join(show(x, False) for x in v) + ")"
    else:
        s = str(v)
    return s if not top or len(s) <= 60 else s[:57] + "…"


# ── running a solution ──────────────────────────────────────────────────────
class Bad(Exception):
    pass


def run_traced(code: str, ns: dict, call: str, trace: str | None):
    """Evaluate `call`; return (result, columns, rows, locals of the outermost call)."""
    cols, line_no, after = [], None, False
    if trace:
        marker, *specs = [x.strip() for x in trace.split(" | ")]
        after = marker.startswith(">")
        marker = marker.lstrip(">").strip()
        hits = [i for i, l in enumerate(code.split("\n"), 1) if marker in l]
        if len(hits) != 1:
            raise Bad(f"trace text {marker!r} is on {len(hits)} lines")
        line_no = hits[0]
        cols = [s.split("=", 1) for s in specs]
    rows, final, waiting = [], {}, set()

    def record(frame):
        scope, f = {}, frame
        while f and f.f_code.co_filename == "<guide>":  # include the enclosing functions
            scope = {**f.f_locals, **scope}
            f = f.f_back
        row = [show(eval(e, {**ns, **scope})) for _, e in cols]  # noqa: S307 - our own content
        if not rows or rows[-1] != row:
            rows.append(row)

    def local(frame, event, arg):
        if id(frame) in waiting and event in ("line", "return"):
            waiting.discard(id(frame))
            record(frame)
        if event == "line" and frame.f_lineno == line_no:
            waiting.add(id(frame)) if after else record(frame)
        if event == "return":
            for k, v in frame.f_locals.items():
                if k != "self" and not callable(v):
                    try:
                        final[k] = copy.deepcopy(v)
                    except Exception:  # noqa: BLE001 - only plain values are drawn
                        final[k] = v
        return local

    sys.settrace(lambda f, e, a: local if f.f_code.co_filename == "<guide>" else None)
    try:
        result = eval(call, ns)  # noqa: S307
    finally:
        sys.settrace(None)
    if trace and not rows:
        raise Bad("the trace recorded nothing")
    if len(rows) > MAX_ROWS:
        rows = rows[: MAX_ROWS - 2] + [["…"] * len(cols)] + rows[-1:]
    return result, [c for c, _ in cols], rows, final


# ── diagrams ────────────────────────────────────────────────────────────────
CHAR, NODE_H, GAP_X, GAP_Y = 7.6, 28, 14, 54


def node_w(text: str) -> float:
    return max(30, len(text) * CHAR + 14)


def parse_ntree(s: str):
    """`root(a(b,c),d*)` -> (text, highlighted, children). Write brackets as < and >."""
    pos = 0

    def node():
        nonlocal pos
        start = pos
        while pos < len(s) and s[pos] not in "(),":
            pos += 1
        text = s[start:pos].strip()
        hi = text.endswith("*")
        kids = []
        if pos < len(s) and s[pos] == "(":
            pos += 1
            kids.append(node())
            while s[pos] == ",":
                pos += 1
                kids.append(node())
            if s[pos] != ")":
                raise Bad(f"bad tree {s!r}")
            pos += 1
        return [text.rstrip("*").replace("_", " ").replace("<", "(").replace(">", ")") or "∅", hi, kids]

    out = node()
    if pos != len(s):
        raise Bad(f"bad tree {s!r}")
    return out


def lay_tree(root) -> dict:
    """Leaves left to right, parents centred. A None child only keeps its space."""
    nodes, edges, cursor = [], [], [0.0]

    def place(n, depth):
        if n is None:
            cursor[0] += 24
            return None
        text, hi, kids = n
        w = node_w(text)
        placed = [place(k, depth + 1) for k in kids]
        real = [p for p in placed if p is not None]
        if real:
            xs = [nodes[p]["x"] for p in real]
            x = (min(xs) + max(xs)) / 2
            if len(kids) == 2 and len(real) == 1:
                x += 22 if placed[1] is None else -22
        else:
            x = cursor[0] + w / 2
        nodes.append({"x": x, "y": depth * GAP_Y, "w": w, "t": text, "hi": hi})
        cursor[0] = max(cursor[0], x + w / 2 + GAP_X)
        me = len(nodes) - 1
        edges.extend([me, p] for p in real)
        return me

    place(root, 0)
    return finish_svg(nodes, edges)


def finish_svg(nodes, edges) -> dict:
    left = min(n["x"] - n["w"] / 2 for n in nodes) - 4
    top = min(n["y"] for n in nodes) - NODE_H / 2 - 4
    for n in nodes:
        n["x"], n["y"] = round(n["x"] - left, 1), round(n["y"] - top, 1)
        n["w"] = round(n["w"], 1)
        if not n["hi"]:
            del n["hi"]
    return {
        "k": "graph",
        "w": round(max(n["x"] + n["w"] / 2 for n in nodes) + 4),
        "h": round(max(n["y"] for n in nodes) + NODE_H / 2 + 4),
        "nodes": nodes,
        "edges": edges,
    }


def lay_graph(spec: str, opts: dict) -> dict:
    """`A>B B-C:4 D`: arrows, plain edges, optional labels, lone nodes."""
    names, raw = [], []
    for part in spec.split():
        body, _, label = part.partition(":")
        sep = ">" if ">" in body else "-" if "-" in body[1:] else None
        ends = body.split(sep) if sep else [body]
        for e in ends:
            if e not in names:
                names.append(e)
        if sep:
            raw.append((ends[0], ends[1], sep == ">", label))
    hi = set(filter(None, opts.pop("hi", "").split(",")))
    pos = {}
    for p in filter(None, opts.pop("pos", "").split(",")):
        n, x, y = p.split(":")
        pos[n] = (float(x), float(y))
    if not pos:
        nbr = defaultdict(list)
        for a, b, _, _ in raw:
            nbr[a].append(b)
            nbr[b].append(a)
        layer: dict[str, int] = {}
        offset = 0
        for n in names:
            if n in layer:
                continue
            layer[n], queue, last = offset, deque([n]), offset
            while queue:
                a = queue.popleft()
                for b in nbr[a]:
                    if b not in layer:
                        layer[b] = layer[a] + 1
                        last = max(last, layer[b])
                        queue.append(b)
            offset = last + 1
        count = Counter(layer.values())
        used: Counter = Counter()
        for n in names:
            c = layer[n]
            pos[n] = (c, used[c] - (count[c] - 1) / 2)
            used[c] += 1
    if set(pos) != set(names):
        raise Bad(f"graph positions do not match nodes: {spec}")
    nodes = [
        {"x": pos[n][0] * 86, "y": pos[n][1] * 58, "w": node_w(n.replace("_", " ")), "t": n.replace("_", " "), "hi": n in hi}
        for n in names
    ]
    at = {n: i for i, n in enumerate(names)}
    edges = [[at[a], at[b], 1 if arrow else 0, label.replace("_", " ")] for a, b, arrow, label in raw]
    return finish_svg(nodes, edges)


def ints(s: str) -> list[int]:
    return [int(x) for x in s.split(",") if x.strip()]


def cells(s: str) -> list[list[int]]:
    return [[int(y) for y in x.split(":")] for x in s.split(",") if x.strip()]


def diagram(line: str, ns: dict) -> dict:
    """kind | data | options | caption. Data starting with `=` is a Python
    expression that can use the final local variables of the traced run."""
    parts = [p.strip() for p in re.split(r"\s\|(?=\s|$)", line)]
    parts += [""] * (4 - len(parts))
    kind, data, opt, caption = parts[:4]
    if len(parts) > 4:
        raise Bad(f"too many parts: {line}")
    opts = OrderedDict(o.split("=", 1) for o in (x.strip() for x in opt.split(";")) if o)
    value = eval(data[1:], ns) if data.startswith("=") else None  # noqa: S307
    if kind in ("array", "list"):
        items = [show(x) for x in value] if value is not None else [x.strip() for x in data.split(",")]
        d: dict[str, Any] = {"k": kind, "cells": items}
        for key in ("hi", "alt"):
            if key in opts:
                d[key] = ints(opts.pop(key))
        if "cycle" in opts:
            d["cycle"] = int(opts.pop("cycle"))
        ptr = [[name.strip().replace("_", " "), int(i)] for name, i in opts.items()]
        opts.clear()
        if any(not 0 <= i < len(items) for i in [*d.get("hi", []), *d.get("alt", []), *(i for _, i in ptr)]):
            raise Bad(f"index outside the array: {line}")
        if ptr:
            d["ptr"] = ptr
    elif kind == "tree":
        items = value if value is not None else [None if x.strip() == "-" else x.strip() for x in data.split(",")]
        hi = set(opts.pop("hi", "").split(","))
        root = tree(items)

        def conv(n):
            if n is None:
                return None
            kids = [conv(n.left), conv(n.right)] if n.left or n.right else []
            return [str(n.val), str(n.val) in hi, kids]

        d = lay_tree(conv(root))
    elif kind == "ntree":
        d = lay_tree(parse_ntree(data))
    elif kind == "graph":
        d = lay_graph(data, opts)
    elif kind == "grid":
        rows = value if value is not None else [r.split() for r in data.split("/")]
        d = {"k": "grid", "cells": [[show(x) for x in r] for r in rows]}
        for key in ("hi", "alt"):
            if key in opts:
                d[key] = cells(opts.pop(key))
        for key in ("rows", "cols"):
            if key in opts:
                d[key] = opts.pop(key).split(",")
                size = len(d["cells"]) if key == "rows" else len(d["cells"][0])
                if len(d[key]) != size:
                    raise Bad(f"{key} labels do not match the grid ({size}): {line}")
    elif kind == "bars":
        d = {"k": "bars", "cells": value if value is not None else ints(data)}
        for key in ("hi", "alt"):
            if key in opts:
                d[key] = ints(opts.pop(key))
        if "base" in opts:  # height at the bottom of the chart
            d["base"] = int(opts.pop("base"))
        if "water" in opts:
            d["water"] = ints(opts.pop("water"))
        if "box" in opts:  # shaded rectangle: from, to, height
            d["box"] = ints(opts.pop("box"))
    elif kind == "intervals":
        items = []
        for x in data.split():
            body, _, label = x.partition(":")
            a, b = body.rstrip("*").split("-")
            items.append([int(a), int(b), label.replace("_", " ") or f"{a}–{b}", body.endswith("*")])
        d = {"k": "intervals", "items": items}
    elif kind == "stack":
        frames = []
        for f in data.split("/"):
            label, _, body = f.strip().partition(":")
            frames.append([label.strip().replace("_", " "), body.split()])
        d = {"k": "stack", "frames": frames}
    elif kind == "flow":
        d = {"k": "flow", "steps": [x.strip() for x in data.split(" > ")]}
    else:
        raise Bad(f"unknown diagram {kind!r}")
    if opts:
        raise Bad(f"unknown options {list(opts)}: {line}")
    if caption:
        d["cap"] = caption.replace("`", "")
    return d


# ── parsing ─────────────────────────────────────────────────────────────────
def parse_block(lines: list[str], where: str) -> dict:
    b: dict[str, Any] = defaultdict(list)
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip():
            continue
        if line.strip() == "CODE":
            end = lines.index("END", i)
            b["code"] = "\n".join(lines[i:end]).strip("\n")
            i = end + 1
        elif line.startswith("- "):
            b["steps"].append(line[2:].strip())
        elif line.startswith("| "):
            b["rows"].append([c.strip() for c in line[2:].split(" | ")])
        else:
            key, _, rest = line.partition(" ")
            if key not in {"EX", "IDEA", "BRUTE", "DIAG", "RUN", "TRACE", "ROWS", "TEST", "TIME", "SPACE", "WATCH", "WHAT"}:
                raise Bad(f"{where}: cannot read {line!r}")
            b[key].append(rest.strip())
    return b


def table(b: dict) -> dict | None:
    if not b["ROWS"]:
        return None
    head = [c.strip() for c in b["ROWS"][0].split(" | ")]
    if any(len(r) != len(head) for r in b["rows"]):
        raise Bad("a table row has the wrong number of cells")
    return {"head": head, "rows": b["rows"]}


def build_primer(b: dict, title: str) -> dict:
    p = {"title": title, "what": b["WHAT"][0], "spot": b["steps"], "diagrams": [diagram(d, dict(HELPERS)) for d in b["DIAG"]], "table": table(b)}
    if b["code"]:
        compile(b["code"], "<primer>", "exec")
        p["code"] = b["code"]
    if not (p["diagrams"] and p["table"] and p["spot"]):
        raise Bad("a primer needs bullets, a diagram and a table")
    return p


def build_guide(b: dict, title: str) -> dict:
    ns = dict(HELPERS)
    exec(compile(b["code"], "<guide>", "exec"), ns)  # noqa: S102 - our own content
    for need in ("EX", "IDEA", "TIME", "SPACE", "TEST", "DIAG"):
        if not b[need]:
            raise Bad(f"missing {need}")
    if len(b["steps"]) < 2:
        raise Bad("needs steps")
    for t in b["TEST"]:
        if eval(t, dict(ns)) is not True:  # noqa: S307
            raise Bad(f"test failed: {t}")
    g: dict[str, Any] = {
        "title": title,
        "example": b["EX"][0].replace("->", "→"),
        "idea": b["IDEA"][0],
        "steps": b["steps"],
        "code": b["code"],
        "time": b["TIME"][0].split(" | "),
        "space": b["SPACE"][0].split(" | "),
        "watch": b["WATCH"],
    }
    if b["BRUTE"]:
        g["brute"] = b["BRUTE"][0]
    final: dict = {}
    if b["RUN"]:
        result, cols, rows, final = run_traced(b["code"], ns, b["RUN"][0], (b["TRACE"] or [None])[0])
        if "==" in b["RUN"][0] and result is not True:
            raise Bad(f"run failed: {b['RUN'][0]}")
        if rows:
            g["trace"] = {"head": cols, "rows": rows}
    g["diagrams"] = [diagram(d, {**ns, **final}) for d in b["DIAG"]]
    t = table(b)
    if t:
        g["table"] = t
    if "trace" not in g and not t:
        raise Bad("needs a TRACE or a ROWS table")
    return g


# ── the question bank ───────────────────────────────────────────────────────
def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def bank() -> dict[str, list[str]]:
    """Normalised title -> question ids, read from the topic data files."""
    out = defaultdict(list)
    for f in sorted((PRACTICE / "data").glob("*.ts")):
        src = f.read_text(encoding="utf-8")
        topic = re.search(r"rowsToQuestions\('([^']+)'", src).group(1)
        rows = re.findall(r"^  \['((?:[^'\\]|\\.)*)', '[EMH]'", src, re.M)
        for i, title in enumerate(rows, 1):
            out[norm(title)].append(f"{topic}-{i}")
    return out


def build() -> tuple[dict, dict]:
    titles, files, index, errors = bank(), {}, {"guides": {}, "ids": {}}, []
    for f in sorted((HERE / "content").glob("*.txt")):
        group = f.stem
        primer, guides = None, {}
        for chunk in re.split(r"^(?=##)", f.read_text(encoding="utf-8"), flags=re.M):
            if not chunk.strip():
                continue
            head, *lines = chunk.split("\n")
            parts = [p.strip() for p in head.lstrip("#").split(" | ")]
            try:
                block = parse_block(lines, parts[0])
                if not head.startswith("###"):
                    primer = build_primer(block, parts[0])
                    continue
                slug, title, which = parts[:3]
                if slug in index["guides"]:
                    raise Bad("written twice")
                if which not in ("75", "150"):
                    raise Bad("the list must be 75 or 150")
                guides[slug] = build_guide(block, title)
                index["guides"][slug] = [group, 1 if which == "75" else 0]
                names = [title, *(x.strip() for x in (parts[3].split(";") if len(parts) > 3 else []))]
                for n in names[1:]:
                    if norm(n) not in titles:
                        raise Bad(f"no question is called {n!r}")
                ids = [i for n in dict.fromkeys(map(norm, names)) for i in titles.get(n, [])]
                if not ids:
                    raise Bad("no question in the bank has this title")
                for i in ids:
                    if i in index["ids"]:
                        raise Bad(f"{i} already belongs to {index['ids'][i]}")
                    index["ids"][i] = slug
            except Exception as e:  # noqa: BLE001 - list every problem at once
                errors.append(f"{f.name}: {parts[0]}: {type(e).__name__}: {e}")
        if primer is None:
            errors.append(f"{f.name}: no primer")
        files[group] = {"primer": primer, "guides": guides}
    if errors:
        raise SystemExit("\n".join(errors))
    return files, index


def render(files: dict, index: dict) -> dict[str, str]:
    """File name -> text of every generated file."""
    return {
        f"{name}.json": json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        for name, data in [*files.items(), ("index", index)]
    }


def main() -> None:
    files, index = build()
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for name, text in render(files, index).items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    flags = [v[1] for v in index["guides"].values()]
    print(f"{len(flags)} walkthroughs ({sum(flags)} in Blind 75), {len(index['ids'])} questions tagged")


if __name__ == "__main__":
    main()
