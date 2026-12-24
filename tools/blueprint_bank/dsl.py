"""The short format the problem files use, and how it becomes a bank entry.

    P("two-sum", 2, "arrays hashing", "two_sum(nums: list[int], target: int) -> list[int]", ...)

The slug is the walkthrough id in tools/practice_guides/content/*.txt. The title, the best solution, the
key idea, the steps, the costs and the pitfalls come from there. The problem file adds the rest:

    gist    what the problem is, in one spoken sentence
    text    our own statement          limits  the constraints in plain words
    ret     what to return             facts   [(question, answer)] a candidate may ask
    hints   two short hints (the key idea is hint 3 and the steps are the reveal)
    trap    (point, probe): the special case a good answer covers
    follow  [(spoken follow-up, what a good answer says)]
    vis / edge   test inputs, shown and hidden       rnd(r)  one small random input
    big     Python source of one large input; `r` is a seeded random.Random
    brute   a simple slow solution     wrong   [(why, old text, new text)] changes to the best solution,
                                               or (why, code)
    ref     replaces the walkthrough code            mode    compare mode of sandbox.outputs_match
    third   replaces the key idea as hint 3 when that text does not read well aloud

Node types in the signature (ListNode, TreeNode, list[ListNode]) and `-> None` (changed in place) get a test
adapter: a `run_...` function in the starter code that turns plain JSON lists into nodes and the result back.
`cls` describes a class problem ("LRUCache(capacity: int); get(key: int) -> int; ..."), run as a list of
operations like the existing LRU problem. `adapter` = (params, python, javascript) for anything else.
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONTENT = ROOT / "tools/practice_guides/content"
REGISTRY: list[dict[str, Any]] = []


def P(slug: str, difficulty: int, topics: str, sig: str = "", **fields: Any) -> None:
    REGISTRY.append({"slug": slug, "difficulty": difficulty, "topics": topics.split(), "sig": sig, **fields})


# ── the walkthroughs ─────────────────────────────────────────────────────────
def walkthroughs() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(CONTENT.glob("*.txt")):
        for block in re.split(r"^(?=###? )", path.read_text("utf8"), flags=re.M):
            head = re.match(r"### (.+)\n", block)
            if not head:
                continue
            slug, title, group, *other = [x.strip() for x in head.group(1).split("|")]
            code = re.search(r"^CODE\n(.*?)^END$", block, re.S | re.M).group(1).strip("\n") + "\n"
            prose = re.sub(r"^CODE\n.*?^END$", "", block, flags=re.S | re.M).splitlines()

            def rows(tag: str) -> list[str]:
                return [ln[len(tag):].strip() for ln in prose if ln.startswith(tag)]

            out[slug] = {"title": title, "blind": int(group), "code": code, "idea": rows("IDEA ")[0], "simple": rows("BRUTE ")[0],
                         "steps": rows("- "), "time": rows("TIME ")[0].split(" | "), "space": rows("SPACE ")[0].split(" | "),
                         "watch": rows("WATCH "), "also": [t.strip() for x in other for t in x.split(";")]}
    return out


_SPOKEN = [("`", ""), (" × ", " times "), (" → ", " to "), (" ≤ ", " is at most "), (" ≥ ", " is at least "), (" = ", " equals "),
           (" + ", " plus "), (" - ", " minus "), (" * ", " times "), (" // ", " divided by "), (" % ", " modulo "), (" / ", " divided by ")]


def spoken(text: str) -> str:
    for old, new in _SPOKEN:
        text = text.replace(old, new)
    return text


# ── signatures and starter code ──────────────────────────────────────────────
def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(w[:1].upper() + w[1:] for w in rest)


def parse_sig(sig: str) -> tuple[str, list[tuple[str, str]], str]:
    name, inside, ret = re.fullmatch(r"(\w+)\((.*)\)(?:\s*->\s*(.+))?", sig.strip()).groups()
    params, depth, cur = [], 0, ""
    for ch in inside + ",":
        if ch == "," and depth == 0:
            if cur.strip():
                key, _, kind = cur.partition(":")
                params.append((key.strip(), kind.strip()))
            cur = ""
            continue
        depth += (ch == "[") - (ch == "]")
        cur += ch
    return name, params, ret or "None"


KEEP_PY = "\n\n# ---- Test adapter: please keep everything below this line. ----\n"
KEEP_JS = "\n// ---- Test adapter: please keep everything below this line. ----\n"
NODE_NOTE = {"ListNode": "ListNode has val and next.", "TreeNode": "TreeNode has val, left and right."}

LIST_PY = '''class ListNode:
    def __init__(self, val=0, next=None):
        self.val = val
        self.next = next


def _list_in(values):
    head = None
    for v in reversed(values or []):
        head = ListNode(v, head)
    return head


def _list_out(node):
    out = []
    while node:
        out.append(node.val)
        if len(out) > 300000:
            raise ValueError("the returned list never ends (it has a cycle)")
        node = node.next
    return out
'''
LIST_JS = '''class ListNode {
  constructor(val = 0, next = null) { this.val = val; this.next = next; }
}
function _listIn(values) {
  let head = null;
  for (let i = (values || []).length - 1; i >= 0; i--) head = new ListNode(values[i], head);
  return head;
}
function _listOut(node) {
  const out = [];
  while (node) {
    out.push(node.val);
    if (out.length > 300000) throw new Error("the returned list never ends (it has a cycle)");
    node = node.next;
  }
  return out;
}
'''
TREE_PY = '''class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right


def _tree_in(values):
    if not values:
        return None
    nodes = [None if v is None else TreeNode(v) for v in values]
    kids = iter(nodes[1:])
    for node in nodes:
        if node:
            node.left = next(kids, None)
            node.right = next(kids, None)
    return nodes[0]


def _tree_out(root):
    out, row = [], [root]
    while any(row):
        out += [n.val if n else None for n in row]
        row = [kid for n in row if n for kid in (n.left, n.right)]
        if len(out) > 300000:
            raise ValueError("the returned tree never ends (it has a cycle)")
    while out and out[-1] is None:
        out.pop()
    return out
'''
TREE_JS = '''class TreeNode {
  constructor(val = 0, left = null, right = null) { this.val = val; this.left = left; this.right = right; }
}
function _treeIn(values) {
  if (!values || !values.length) return null;
  const nodes = values.map((v) => (v === null ? null : new TreeNode(v)));
  let k = 1;
  for (const node of nodes) {
    if (!node) continue;
    node.left = nodes[k++] || null;
    node.right = nodes[k++] || null;
  }
  return nodes[0];
}
function _treeOut(root) {
  const out = [];
  let row = [root];
  while (row.some(Boolean)) {
    for (const n of row) out.push(n ? n.val : null);
    row = row.filter(Boolean).flatMap((n) => [n.left, n.right]);
    if (out.length > 300000) throw new Error("the returned tree never ends (it has a cycle)");
  }
  while (out.length && out[out.length - 1] == null) out.pop();
  return out;
}
'''
_IN = {"ListNode": ("_list_in({})", "_listIn({})"), "TreeNode": ("_tree_in({})", "_treeIn({})"),
       "list[ListNode]": ("[_list_in(x) for x in {}]", "{}.map(_listIn)")}
_OUT = {"ListNode": ("_list_out({})", "_listOut({})"), "TreeNode": ("_tree_out({})", "_treeOut({})")}


def _class_starter(cls: str) -> dict[str, Any]:
    ctor, *methods = [parse_sig(x) for x in cls.split(";")]
    name, args, _ = ctor
    entry = "run_" + re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name).lower()
    returns = [m for m, _p, ret in methods if ret != "None"]
    params = [a for a, _k in args]
    py, js = [f"class {name}:"], [f"class {name} {{"]
    for m, ps, ret in [("__init__", args, "None"), *methods]:
        typed = "".join(f", {a}: {k}" if k else f", {a}" for a, k in ps)
        py.append(f"    def {m}(self{typed}){'' if ret == 'None' else ' -> ' + ret}:\n        pass\n")
        js.append(f"  {'constructor' if m == '__init__' else m}({', '.join(a for a, _k in ps)}) {{\n  }}")
    joined = ", ".join([*params, "ops"])
    tail_py = (f"def {entry}({joined}):\n    # Runs each operation and collects what {' and '.join(returns)} return{'s' if len(returns) == 1 else ''}.\n"
               f"    target, out = {name}({', '.join(params)}), []\n    for op, *args in ops:\n"
               f"        result = getattr(target, op)(*args)\n        if op in {tuple(returns)!r}:\n"
               "            out.append(result)\n    return out\n")
    tail_js = (f"function {camel(entry)}({joined}) {{\n  const target = new {name}({', '.join(params)}), out = [];\n"
               f"  for (const [op, ...args] of ops) {{\n    const result = target[op](...args);\n"
               f"    if ({json.dumps(returns)}.includes(op)) out.push(result);\n  }}\n  return out;\n}}\n")
    return {"entry": entry, "params": [*params, "ops"], "py": "\n".join(py) + KEEP_PY + tail_py,
            "js": "\n".join(js) + "\n}\n" + KEEP_JS + tail_js, "tail_py": "\n\n" + tail_py, "tail_js": "\n" + tail_js, "writes": name}


def starter(p: dict[str, Any]) -> dict[str, Any]:
    """entry point, JSON parameter names, starter code and the adapter added to every stored solution."""
    if p.get("cls"):
        return _class_starter(p["cls"])
    name, params, ret = parse_sig(p["sig"].split(";")[0])
    names = [a for a, _k in params]
    kinds = {k for _a, k in params} | {ret}
    nodes = [n for n in NODE_NOTE if any(n in k for k in kinds)]
    note = "".join(f"# {NODE_NOTE[n]} It is defined at the bottom.\n" for n in nodes)
    # Several functions to write ("encode(...) -> str; decode(...) -> ..."): one stub each.
    stubs_py, stubs_js = [], []
    for part in p["sig"].split(";"):
        fn, ps, out = parse_sig(part)
        quoted = [(a, f'"{k}"' if any(n in k for n in (*NODE_NOTE, "Node")) else k) for a, k in ps]
        out_q = f'"{out}"' if "Node" in out else out
        todo = "Change the input in place. Nothing to return." if out == "None" else "Write your solution here"
        stubs_py.append(f"def {fn}({', '.join(f'{a}: {k}' for a, k in quoted)}) -> {out_q}:\n    # {todo}\n    pass\n")
        stubs_js.append(f"function {camel(fn)}({', '.join(camel(a) for a, _k in ps)}) {{\n  // {todo}\n}}\n")
    py, js = "\n\n".join(stubs_py), "\n".join(stubs_js)
    if p.get("adapter"):
        json_params, tail_py, tail_js = p["adapter"]
        lib_py = "".join(code + "\n\n" for n, code in (("ListNode", LIST_PY), ("TreeNode", TREE_PY)) if n in nodes)
        lib_js = "".join(code for n, code in (("ListNode", LIST_JS), ("TreeNode", TREE_JS)) if n in nodes)
        tail_py, tail_js = lib_py + tail_py.strip("\n") + "\n", lib_js + tail_js.strip("\n") + "\n"
    elif nodes or ret == "None":
        json_params = names
        lib_py = "".join(code + "\n\n" for n, code in (("ListNode", LIST_PY), ("TreeNode", TREE_PY)) if n in nodes)
        lib_js = "".join(code for n, code in (("ListNode", LIST_JS), ("TreeNode", TREE_JS)) if n in nodes)
        js_names = [camel(a) for a in names]
        call_py = f"{name}(" + ", ".join(_IN.get(k, ("{}",))[0].format(a) for a, k in params) + ")"
        call_js = f"{camel(name)}(" + ", ".join(_IN.get(k, ("", "{}"))[1].format(camel(a)) for a, k in params) + ")"
        head_py, head_js = f"def run_{name}({', '.join(names)}):\n", f"function {camel('run_' + name)}({', '.join(js_names)}) {{\n"
        if ret == "None":
            first, kind = params[0]
            fj = camel(first)
            if kind in _IN:
                body_py = f"    node = {_IN[kind][0].format(first)}\n    {call_py.replace(_IN[kind][0].format(first), 'node', 1)}\n    return {_OUT[kind][0].format('node')}\n"
                body_js = f"  const node = {_IN[kind][1].format(fj)};\n  {call_js.replace(_IN[kind][1].format(fj), 'node', 1)};\n  return {_OUT[kind][1].format('node')};\n}}\n"
            else:
                body_py, body_js = f"    {call_py}\n    return {first}\n", f"  {call_js};\n  return {fj};\n}}\n"
        else:
            out_py, out_js = _OUT.get(ret, ("{}", "{}"))
            body_py, body_js = f"    return {out_py.format(call_py)}\n", f"  return {out_js.format(call_js)};\n}}\n"
        tail_py, tail_js = lib_py + head_py + body_py, lib_js + head_js + body_js
    else:
        return {"entry": name, "params": names, "py": py, "js": js, "tail_py": "", "tail_js": "", "writes": name}
    return {"entry": f"run_{name}", "params": json_params, "py": note + py + KEEP_PY + tail_py,
            "js": note.replace("# ", "// ") + js + KEEP_JS + tail_js, "tail_py": "\n\n" + tail_py, "tail_js": "\n" + tail_js, "writes": name}


# ── inputs ───────────────────────────────────────────────────────────────────
def make_big(source: str, seed: int) -> list[Any]:
    """The large input from its source: one expression, or statements that set `args`."""
    scope: dict[str, Any] = {"r": random.Random(seed), "random": random}
    if "\n" in source:
        exec(source, scope)  # noqa: S102 - our own file
        return scope["args"]
    return eval(source, scope)  # noqa: S307 - our own file


def tree_values(r: random.Random, size: int, value) -> list[Any]:
    """A random binary tree as a level-order list; value(r) gives each node's value."""
    if size == 0:
        return []
    out, waiting, left = [value(r)], 1, size - 1
    while waiting:
        waiting -= 1
        for _ in range(2):
            grow = left > 0 and (r.random() < 0.65 or (waiting == 0 and _ == 1))
            out.append(value(r) if grow else None)
            left, waiting = left - grow, waiting + grow
    while out[-1] is None:
        out.pop()
    return out


def bst_values(values: list[int]) -> list[Any]:
    """Insert the values in order into a search tree; returns its level-order list."""
    if not values:
        return []
    kids: dict[int, list[Any]] = {}
    for v in values:
        if v in kids:
            continue
        node, kids[v] = values[0], [None, None]
        while node != v:
            side = int(v > node)
            if kids[node][side] is None:
                kids[node][side] = v
            node = kids[node][side]
    out, row = [], [values[0]]
    while any(v is not None for v in row):
        out += row
        row = [k for v in row if v is not None for k in kids[v]]
    while out[-1] is None:
        out.pop()
    return out


def grid(r: random.Random, rows: int, cols: int, choices) -> list[list[Any]]:
    return [[r.choice(choices) for _ in range(cols)] for _ in range(rows)]


def word(r: random.Random, low: int, high: int, letters: str = "abc") -> str:
    return "".join(r.choice(letters) for _ in range(r.randint(low, high)))


def nums(r: random.Random, low: int, high: int, a: int, b: int) -> list[int]:
    return [r.randint(a, b) for _ in range(r.randint(low, high))]
