"""Build the practice walkthroughs and the topic lessons.

    python tools/practice_guides/build.py

    content/*.txt   Blind 75 / Blind 150 walkthroughs  -> frontend/src/pages/practice/guides
    lessons/*.txt   the lesson in each cheatsheet      -> frontend/src/pages/practice/lessons
    sql/*.txt       SQL question walkthroughs          -> frontend/src/pages/sql/guides
    design/*.txt    system design and LLM topics       -> frontend/src/pages/design/topics
                    (their lessons go to practice/lessons as well)

Every Python solution is run against its TEST lines, every dry-run table is
recorded from a real run, and every SQL result comes from the sample data, so
wrong content fails the build.

Lesson format (file name = topic id; the blocks keep their order):

    SHORT  the topic in one or two plain sentences
    LIKE   an everyday comparison
    == Section heading
    Any other line is a paragraph. `- ` is a bullet, `+ ` a numbered step.
    DIAG, ROWS with `| ` lines, CODE ... END, TRACE and TEST work as below.
    RUN    a call on the code above; it is shown with its result. A TRACE line
           goes before its RUN.
    SQL dataset [rows] ... END    a query, shown with its result
    TIP / WARN    a highlighted note

SQL walkthrough format:

    ### Question title
    IDEA   the key insight
    - label :: what this step does :: query on one line
           `=name` runs the solution up to that CTE; `=` is the full solution,
           and the last step must be that.
    DIAG / WATCH  as below

Design topic format: `TOPIC label | colour | blurb`, then a lesson as above, then

    ### Question title | E, M or H | tags | minutes
    ASK    the question          HINT   one nudge
    - a point of a good answer (one line each)
    DIAG / ROWS   as above, in any order
    SAY    a short answer to say out loud
    WATCH  a common mistake      NEXT   what the interviewer asks next

Walkthrough format (one block per question, `## id | title` starts a topic primer):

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
PAGES = HERE.parents[1] / "frontend" / "src" / "pages"
PRACTICE = PAGES / "practice"
OUT = {"content": PRACTICE / "guides", "lessons": PRACTICE / "lessons", "sql": PAGES / "sql" / "guides", "design": PAGES / "design" / "topics"}
# The design topics, in the order a beginner should read them.
DESIGN = ["design-basics", "design-data", "design-reliability", "design-cases", "design-social", "design-orders", "design-apps", "design-infra",
          "llm-basics", "llm-rag", "llm-agents", "llm-production", "design-ml", "voice-ai"]
SQL_ROWS = 5
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from buddy.practice import sql_runner  # noqa: E402
from buddy.practice.sql_datasets import setup_script  # noqa: E402
from buddy.practice.sql_questions import QUESTIONS, TOPICS  # noqa: E402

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
    rights: dict[int, float] = {}  # where the last box ends, per depth

    def place(n, depth):
        if n is None:
            cursor[0] += 24
            return None
        text, hi, kids = n
        w = node_w(text)
        first = len(nodes)
        placed = [place(k, depth + 1) for k in kids]
        real = [p for p in placed if p is not None]
        if real:
            xs = [nodes[p]["x"] for p in real]
            x = (min(xs) + max(xs)) / 2
            if len(kids) == 2 and len(real) == 1:
                x += 22 if placed[1] is None else -22
        else:
            x = cursor[0] + w / 2
        # A box wider than its children may reach its neighbour: move the whole branch.
        shift = max(0.0, rights.get(depth, -1e9) + 6 - (x - w / 2))
        if shift:
            for d in {n["y"] // GAP_Y for n in nodes[first:]}:
                rights[d] += shift
            for n in nodes[first:]:
                n["x"] += shift
            x += shift
            cursor[0] += shift
        nodes.append({"x": x, "y": depth * GAP_Y, "w": w, "t": text, "hi": hi})
        rights[depth] = x + w / 2
        cursor[0] = max(cursor[0], x + w / 2 + GAP_X)
        me = len(nodes) - 1
        edges.extend([me, p] for p in real)
        return me

    place(root, 0)
    return finish_svg(nodes, edges)


def finish_svg(nodes, edges) -> dict:
    for i, a in enumerate(nodes):
        for b in nodes[:i]:
            if abs(a["y"] - b["y"]) < NODE_H and abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2:
                raise Bad(f"the boxes {b['t']!r} and {a['t']!r} overlap")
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
        if opts.pop("plain", ""):  # the numbers only place the bars, so do not print them
            d["plain"] = 1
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


# ── lessons ─────────────────────────────────────────────────────────────────
def sql_result(dataset: str, sql: str, limit: int = SQL_ROWS) -> dict:
    """The result of a query on the sample data, cut to `limit` rows."""
    columns, rows = sql_runner.query_rows(setup_script(dataset), sql)

    def cell(v: Any) -> str:
        if v is None:
            return "NULL"
        return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else show(v)

    shown = [[cell(v) for v in row] for row in rows[:limit]]
    return {"head": list(columns), "rows": shown, "total": len(rows)}


def split_cells(rest: str) -> list[str]:
    """The cells of a ROWS or `|` line; a cell may be empty."""
    return [c.strip() for c in re.split(r" \|(?= |$)", f" {rest}")]


def build_lesson(text: str) -> dict:
    lesson: dict[str, Any] = {"blocks": []}
    out = lesson["blocks"]
    ns, final, trace = dict(HELPERS), {}, None
    lines = text.split("\n")
    i = 0

    def until_end() -> str:
        nonlocal i
        end = lines.index("END", i)
        body = "\n".join(lines[i:end]).strip("\n")
        i = end + 1
        return body

    while i < len(lines):
        line = lines[i].rstrip()
        i += 1
        key, _, rest = line.partition(" ")
        rest = rest.strip()
        if not line:
            continue
        if key in ("SHORT", "LIKE"):
            lesson[key.lower()] = rest
        elif key == "==":
            out.append({"t": "h", "x": rest})
        elif key in ("-", "+"):
            kind = "ul" if key == "-" else "ol"
            if not out or out[-1]["t"] != kind:
                out.append({"t": kind, "x": []})
            out[-1]["x"].append(rest)
        elif key == "DIAG":
            out.append({"t": "diagram", "d": diagram(rest, {**ns, **final})})
        elif key == "ROWS":
            out.append({"t": "table", "head": split_cells(rest), "rows": []})
        elif key == "|":
            row = split_cells(rest)
            if out[-1]["t"] != "table" or len(row) != len(out[-1]["head"]):
                raise Bad(f"bad table row {line!r}")
            out[-1]["rows"].append(row)
        elif line == "CODE":
            code = until_end()
            ns, final, trace = dict(HELPERS), {}, None
            exec(compile(code, "<guide>", "exec"), ns)  # noqa: S102 - our own content
            out.append({"t": "code", "x": code})
        elif key == "TRACE":
            trace = rest
        elif key == "RUN":
            call, _, want = rest.partition(" == ")
            result, cols, rows, final = run_traced(code, ns, call, trace)
            if want and result != eval(want, dict(ns)):  # noqa: S307
                raise Bad(f"run failed: {rest} gave {result!r}")
            block = {"t": "run", "call": call, "result": show(result, False)}
            if rows:
                block["trace"] = {"head": cols, "rows": rows}
            out.append(block)
            trace = None
        elif key == "TEST":
            if eval(rest, dict(ns)) is not True:  # noqa: S307
                raise Bad(f"test failed: {rest}")
        elif key == "SQL":
            dataset, _, limit = rest.partition(" ")
            query = until_end()
            out.append({"t": "sql", "x": query, "result": sql_result(dataset, query, int(limit or SQL_ROWS))})
        elif key in ("TIP", "WARN"):
            out.append({"t": key.lower(), "x": rest})
        elif re.match(r"[A-Z]{3,}$", key) and key not in ("SQL", "NULL", "BFS", "DFS"):
            raise Bad(f"cannot read {line!r}")
        else:
            out.append({"t": "p", "x": line})
    count = Counter(b["t"] for b in out)
    if not (lesson.get("short") and lesson.get("like") and count["diagram"] >= 3 and count["table"] >= 2 and count["code"] + count["sql"] >= 2):
        raise Bad(f"a lesson needs SHORT, LIKE, 3 diagrams, 2 tables and 2 examples; found {dict(count)}")
    return lesson


# ── SQL walkthroughs ────────────────────────────────────────────────────────
CLAUSES = r"(?:FROM|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|(?:LEFT |FULL OUTER )?JOIN|UNION ALL|UNION|INTERSECT|EXCEPT)\b"


def pretty(sql: str) -> str:
    """Break a one-line query before each clause that is not inside brackets."""
    out, depth, i = "", 0, 0
    while i < len(sql):
        if depth == 0 and sql[i] == " ":
            if re.match(CLAUSES, sql[i + 1:]) or re.search(r"(?:UNION ALL|UNION|INTERSECT|EXCEPT)$", out):
                out, i = out + "\n", i + 1
                continue
        depth += {"(": 1, ")": -1}.get(sql[i], 0)
        out, i = out + sql[i], i + 1
    return out


def up_to_cte(solution: str, name: str) -> str:
    """The solution's WITH clause up to `name`, then SELECT * FROM name."""
    start = re.search(rf"^(?:WITH (?:RECURSIVE )?)?{name}\b[^\n]*AS \(", solution, re.M)
    if not start:
        raise Bad(f"the solution has no CTE {name!r}")
    i, depth = start.end(), 1
    while depth:
        depth += {"(": 1, ")": -1}.get(solution[i], 0)
        i += 1
    return f"{solution[:i]}\nSELECT * FROM {name}"


def build_sql_guide(lines: list[str], q) -> dict:
    g: dict[str, Any] = {"steps": [], "watch": [], "diagrams": []}
    for line in filter(str.strip, lines):
        key, _, rest = line.partition(" ")
        rest = rest.strip()
        if key == "IDEA":
            g["idea"] = rest
        elif key == "WATCH":
            g["watch"].append(rest)
        elif key == "DIAG":
            g["diagrams"].append(diagram(rest, dict(HELPERS)))
        elif key == "-":
            label, text, sql = [p.strip() for p in rest.split(" :: ")]
            query = q.solution if sql == "=" else up_to_cte(q.solution, sql[1:]) if sql.startswith("=") else pretty(sql)
            g["steps"].append({"label": label, "text": text, "sql": query, "result": sql_result(q.dataset, query)})
        else:
            raise Bad(f"cannot read {line!r}")
    if not (g.get("idea") and g["watch"] and len(g["steps"]) >= 2 and g["steps"][-1]["sql"] == q.solution):
        raise Bad("needs IDEA, WATCH and two steps, the last one `=`")
    rows = [f"{s['label']}: {n} row{'' if n == 1 else 's'}" for s in g["steps"] for n in [s["result"]["total"]]]
    g["diagrams"].insert(0, {"k": "flow", "steps": rows, "cap": "What each step gives you on the sample data"})
    return g


# ── system design and LLM topics ────────────────────────────────────────────
# A question in at least this many of the 11 public lists compared here gets the tag "Most asked".
# https://prachub.com/resources/top-30-system-design-questions-ranked-by-how-often-they-re-asked
MOST_ASKED, LISTS = 5, 11
WORDS = ((1e12, "trillion"), (1e9, "billion"), (1e6, "million"))
BYTES = ((1e18, "EB"), (1e15, "PB"), (1e12, "TB"), (1e9, "GB"), (1e6, "MB"), (1e3, "KB"))


def two_digits(v: float) -> str:
    """1157.4 -> 1,200 and 2.31 -> 2.3, but 625 stays"""
    r = float(f"{v:.3g}")
    r = r if r == round(v, 9) else float(f"{v:.2g}")
    return f"{r:,.0f}" if r >= 10 or r == int(r) else f"{r:g}"


def build_number(rest: str) -> dict:
    """`label | calculation | unit`. The result is worked out here, so it is always right."""
    label, expr, unit = (x.strip() for x in rest.split(" | "))
    if not re.fullmatch(r"[\d_.\s()*/+-]+", expr):
        raise Bad(f"not a calculation: {expr!r}")
    value = float(eval(expr))  # noqa: S307 - digits and operators only
    data = unit.split(" ")[0] == "B"
    for size, name in BYTES if data else WORDS:
        if value >= size:
            shown, scaled = f"{two_digits(value / size)} {name}", value / size
            break
    else:
        shown, scaled = two_digits(value) + (" B" if data else ""), value
    if value < 1:
        shown, scaled = f"{value:.2g}", float(f"{value:.2g}")
    exact = abs(float(re.sub(r"[^\d.]", "", shown.split(" ")[0])) - scaled) < 1e-9 * max(1, scaled)

    def pretty_number(m: re.Match) -> str:
        n = float(m[0].replace("_", ""))
        for size, name in ((BYTES[1],) if data else ()) + WORDS:
            if n >= size and n / size == round(n / size, 1):
                return f"{n / size:,g} {name}"
        return f"{n:,.0f}" if n == int(n) else m[0]

    calc = re.sub(r"[\d_.]+", pretty_number, expr).replace("**", "^").replace("*", "×").replace("/", "÷")
    unit = unit.partition(" ")[2] if data else unit
    return {"label": label, "calc": calc, "value": " ".join(filter(None, ["" if exact else "about", shown, unit]))}


def build_steps(lines: list[str]) -> list[dict]:
    """The full answer: `STEP title`, then text, bullets, diagrams and tables."""
    steps: list[dict] = []
    for line in lines:
        key, _, rest = line.partition(" ")
        rest = rest.strip()
        if key == "STEP":
            steps.append({"title": rest, "blocks": []})
            continue
        out = steps[-1]["blocks"]
        if key == "-":
            if not out or out[-1]["t"] != "ul":
                out.append({"t": "ul", "x": []})
            out[-1]["x"].append(rest)
        elif key == "DIAG":
            out.append({"t": "diagram", "d": diagram(rest, dict(HELPERS))})
        elif key == "ROWS":
            out.append({"t": "table", "head": split_cells(rest), "rows": []})
        elif key == "|":
            row = split_cells(rest)
            if not out or out[-1]["t"] != "table" or len(row) != len(out[-1]["head"]):
                raise Bad(f"bad table row {line!r}")
            out[-1]["rows"].append(row)
        elif re.match(r"[A-Z_]{3,}$", key):
            raise Bad(f"cannot read {line!r}")
        else:
            out.append({"t": "p", "x": line.strip()})
    if any(not s["blocks"] for s in steps):
        raise Bad("an empty step")
    return steps


def build_design_question(chunk: str) -> dict:
    """The short form has points and NEXT. A case study adds CO (companies, and
    in how many public lists it is), CLEAR, NUM, STEP, REAL and QA."""
    head, *lines = chunk.strip().split("\n")
    title, level, tags, minutes = head.removeprefix("### ").split(" | ")
    if level not in ("E", "M", "H"):
        raise Bad(f"unknown difficulty {level!r}")
    q: dict[str, Any] = {"title": title, "level": level, "tags": tags.split(","), "minutes": int(minutes), "points": [], "show": []}
    walk: list[str] = []
    for line in filter(str.strip, lines):
        key, _, rest = line.partition(" ")
        if key == "STEP" or (walk and key not in ("REAL", "QA", "SAY", "WATCH", "NEXT") and "say" not in q):
            walk.append(line)
        elif key == "CO":
            names, _, count = rest.partition(" | ")
            q["companies"] = [] if names.strip() == "-" else names.strip().split(",")
            if count:
                q["asked"] = int(count)
                if q["asked"] > LISTS:
                    raise Bad(f"there are only {LISTS} lists")
                if q["asked"] >= MOST_ASKED:
                    q["tags"].insert(0, "Most asked")
        elif key in ("CLEAR", "QA"):
            question, answer = rest.split(" | ")
            q.setdefault(key.lower(), []).append([question.strip(), answer.strip()])
        elif key == "NUM":
            q.setdefault("nums", []).append(build_number(rest))
        elif key == "REAL":
            text, title_, url = rest.split(" | ")
            if not url.startswith("https://"):
                raise Bad(f"not a link: {url}")
            q["real"] = {"text": text, "title": title_, "url": url}
        elif key in ("ASK", "HINT", "SAY", "WATCH", "NEXT"):
            if key.lower() in q:
                raise Bad(f"{key} is written twice")
            q[key.lower()] = rest.strip()
        elif key == "-":
            q["points"].append(rest.strip())
        elif key == "DIAG":
            q["show"].append({"t": "diagram", "d": diagram(rest, dict(HELPERS))})
        elif key == "ROWS":
            q["show"].append({"t": "table", "head": split_cells(rest), "rows": []})
        elif key == "|" and q["show"] and q["show"][-1]["t"] == "table":
            row = split_cells(rest)
            if len(row) != len(q["show"][-1]["head"]):
                raise Bad(f"bad table row {line!r}")
            q["show"][-1]["rows"].append(row)
        else:
            raise Bad(f"cannot read {line!r}")
    if walk:
        q["steps"] = build_steps(walk)
        short = [k for k, n in (("clear", 3), ("nums", 1), ("steps", 3), ("qa", 3)) if len(q.get(k, [])) < n]
        if short:
            raise Bad(f"a case study needs more of {short}")
    missing = [k for k in ("ask", "hint", "say", "watch", "qa" if walk else "next") if not q.get(k)]
    if missing or len(q["points"]) < 3 or not q["show"]:
        raise Bad(f"needs three points and a diagram or table; missing {missing}")
    return q


def build_design() -> tuple[dict, dict]:
    """(topic files and their index, lessons by topic id)."""
    files, lessons, metas, errors = {}, {}, [], []
    found = {f.stem for f in (HERE / "design").glob("*.txt")}
    if found != set(DESIGN):
        errors.append(f"design topics missing or unknown: {sorted(found ^ set(DESIGN))}")
    for topic in filter(found.__contains__, DESIGN):
        text = (HERE / "design" / f"{topic}.txt").read_text(encoding="utf-8")
        lesson, *chunks = re.split(r"^(?=### )", text, flags=re.M)
        head, _, lesson = lesson.partition("\n")
        try:
            label, color, blurb = head.removeprefix("TOPIC ").split(" | ")
            metas.append({"id": topic, "label": label, "color": color, "blurb": blurb})
            lessons[topic] = build_lesson(lesson)
        except Exception as e:  # noqa: BLE001 - list every problem at once
            errors.append(f"design/{topic}: {type(e).__name__}: {e}")
        questions = []
        for chunk in chunks:
            try:
                questions.append(build_design_question(chunk))
            except Exception as e:  # noqa: BLE001
                errors.append(f"design/{topic}: {chunk.splitlines()[0]}: {type(e).__name__}: {e}")
        files[topic] = questions
    titles = Counter(q["title"] for qs in files.values() for q in qs)
    errors += [f"written twice: {t}" for t, n in titles.items() if n > 1]
    if errors:
        raise SystemExit("\n".join(errors))
    return {**files, "index": metas}, lessons


def build_extras() -> tuple[dict, dict]:
    """(lessons by topic id, SQL walkthroughs by topic id and question id)."""
    lessons, sql, errors = {}, defaultdict(dict), []
    for f in sorted((HERE / "lessons").glob("*.txt")):
        try:
            lessons[f.stem] = build_lesson(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001 - list every problem at once
            errors.append(f"lessons/{f.name}: {type(e).__name__}: {e}")
    topics = re.findall(r"^  t\('([^']+)'", (PRACTICE / "registry.ts").read_text(encoding="utf-8"), re.M)
    wanted = {*topics, *(i for i, _ in TOPICS)}
    if not errors and set(lessons) != wanted:
        errors.append(f"lessons missing or unknown: {sorted(set(lessons) ^ wanted)}")
    todo = {(q.topic, q.title): q for q in QUESTIONS}
    for f in sorted((HERE / "sql").glob("*.txt")):
        for chunk in re.split(r"^(?=### )", f.read_text(encoding="utf-8"), flags=re.M):
            if not chunk.strip():
                continue
            head, *lines = chunk.split("\n")
            title = head.removeprefix("### ").strip()
            q = todo.pop((f.stem, title), None)
            try:
                if q is None:
                    raise Bad("no such question, or written twice")
                sql[f.stem][q.id] = build_sql_guide(lines, q)
            except Exception as e:  # noqa: BLE001
                errors.append(f"sql/{f.name}: {title}: {type(e).__name__}: {e}")
    errors += [f"no walkthrough for {t} / {title}" for t, title in todo]
    if errors:
        raise SystemExit("\n".join(errors))
    return lessons, dict(sql)


def render(files: dict, index: dict, lessons: dict, sql: dict, design: dict) -> dict[Path, str]:
    """Path -> text of every generated file."""
    groups = {"content": {**files, "index": index}, "lessons": lessons, "sql": sql, "design": design}
    return {
        OUT[group] / f"{name}.json": json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        for group, items in groups.items()
        for name, data in items.items()
    }


def main() -> None:
    files, index = build()
    lessons, sql = build_extras()
    design, design_lessons = build_design()
    lessons |= design_lessons
    for folder in OUT.values():
        folder.mkdir(exist_ok=True)
        for old in folder.glob("*.json"):
            old.unlink()
    for path, text in render(files, index, lessons, sql, design).items():
        path.write_text(text, encoding="utf-8", newline="\n")
    flags = [v[1] for v in index["guides"].values()]
    print(f"{len(flags)} walkthroughs ({sum(flags)} in Blind 75), {len(index['ids'])} questions tagged")
    print(f"{len(lessons)} lessons, {sum(map(len, sql.values()))} SQL walkthroughs")
    print(f"{sum(len(v) for k, v in design.items() if k != 'index')} system design and LLM questions")


if __name__ == "__main__":
    main()
