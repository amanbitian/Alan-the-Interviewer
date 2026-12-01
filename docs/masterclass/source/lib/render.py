"""Markdown + directives -> numbered, cross-referenced HTML.

Directives (block, one per line):
  ::: fig ID                      numbered figure from the registry
  ::: tcap ID | Caption           numbered caption for the Markdown table that follows
  ::: eq ID                       numbered equation; body lines until ':::'
  ::: excerpt PATH | A-B | NEEDLE actual repository lines A..B (NEEDLE must occur in them)
  ::: KIND [Title]                callout box until ':::' (KIND in BOX_KINDS)
Inline:
  {{fact:ID}}  [[src:PATH#SYMBOL]]  [[fig:ID]] [[tab:ID]] [[eq:ID]] [[ch:ID]] [[q:ID]] [[sec:ID]]
  {impl} {theory} {alt} {M} {S} {E} {I} {H} {INF} {PROP}
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path

import markdown
import yaml

ROOT = Path(__file__).resolve().parents[4]  # repository root
SRC = Path(__file__).resolve().parents[1]

BOX_KINDS = {
    "objectives": "Learning objectives", "theory": "First principles", "impl": "In the repository",
    "warn": "Failure mode", "perf": "Performance", "measured": "Measured result", "example": "Worked example",
    "myth": "Common misconception", "takeaway": "Key takeaways", "lab": "Practical lab", "interview": "Interview prep",
    "inference": "Engineering inference", "illus": "Illustrative code (not from the repository)", "def": "Definition",
    "tip": "Remember", "proposal": "Proposed improvement (not implemented)", "trace": "Step-by-step trace",
}

BADGES = {
    "impl": ("IMPLEMENTED", "b-impl", "Implemented in this repository"),
    "theory": ("SUPPORTING THEORY", "b-theory", "Background theory; not itself implemented by Alan"),
    "alt": ("ALTERNATIVE DESIGN", "b-alt", "A design Alan does not use"),
    "M": ("MEASURED", "b-m", "Measured on this repository's hardware or data (see source)"),
    "S": ("SIMULATED", "b-s", "Simulated or replayed, not a live production measurement"),
    "E": ("ESTIMATE", "b-e", "Calculated estimate under stated assumptions"),
    "I": ("ILLUSTRATIVE", "b-i", "Made-up numbers to explain a mechanism"),
    "H": ("HISTORICAL", "b-h", "Earlier measurement, superseded by later changes"),
    "INF": ("INFERENCE", "b-inf", "Engineering inference; original rationale not recorded"),
    "PROP": ("PROPOSED", "b-prop", "Proposal; not implemented"),
    "C": ("CONFIGURATION", "b-c", "A value read from the code or the recorded set-up, not a measurement"),
}


def slug(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s.lower()).strip("-")
    return s[:60] or "x"


@dataclass
class Registry:
    figures: dict = field(default_factory=dict)  # id -> {title, caption, svg, source}
    facts: dict = field(default_factory=dict)
    chapters: dict = field(default_factory=dict)  # id -> {num, title}
    numbers: dict = field(default_factory=dict)  # "fig:id" -> "3.2"
    anchors: dict = field(default_factory=dict)  # "fig:id" -> html id
    questions: dict = field(default_factory=dict)  # id -> title
    src_refs: list = field(default_factory=list)  # (doc, chapter, path, symbol, ok, reason)
    errors: list = field(default_factory=list)
    used_figs: dict = field(default_factory=dict)  # fig id -> [chapter ids]
    excerpt_count: int = 0
    q_link_target: str = "FAANG_Interview_Handbook.pdf"
    doc: str = ""


_FILE_CACHE: dict[str, str] = {}


def repo_text(path: str) -> str | None:
    if path not in _FILE_CACHE:
        p = ROOT / path
        if not p.is_file():
            return None
        _FILE_CACHE[path] = p.read_text(encoding="utf-8", errors="replace")
    return _FILE_CACHE[path]


def check_src(reg: Registry, chapter: str, path: str, symbol: str | None) -> tuple[bool, str]:
    text = repo_text(path)
    if text is None:
        ok, why = False, "file not found"
    elif symbol and not re.search(r"(?<![\w$])" + re.escape(symbol) + r"(?![\w$])", text):
        ok, why = False, f"symbol {symbol!r} not found"
    else:
        ok, why = True, "ok"
    reg.src_refs.append((reg.doc, chapter, path, symbol or "", ok, why))
    if not ok:
        reg.errors.append(f"[{reg.doc}/{chapter}] bad source ref {path}#{symbol}: {why}")
    return ok, why


def prescan(chapter_id: str, num: str, text: str, reg: Registry) -> None:
    """Assign numbers to figures, tables and equations before rendering, so forward references work."""
    counters = {"fig": 0, "tab": 0, "eq": 0}
    for m in re.finditer(r"^::: (fig|tcap|eq) ([\w.-]+)", text, re.M):
        kind = {"fig": "fig", "tcap": "tab", "eq": "eq"}[m.group(1)]
        counters[kind] += 1
        key = f"{kind}:{m.group(2)}"
        if key in reg.numbers:
            if kind != "fig":
                reg.errors.append(f"[{chapter_id}] duplicate {key}")
            continue
        reg.numbers[key] = f"{num}.{counters[kind]}"
        reg.anchors[key] = f"{kind}-{m.group(2)}"


def badge(code: str) -> str:
    text, cls, title = BADGES[code]
    return f'<span class="badge {cls}" title="{title}">{text}</span>'


def fact_html(reg: Registry, fid: str, chapter: str) -> str:
    f = reg.facts.get(fid)
    if not f:
        reg.errors.append(f"[{chapter}] unknown fact {fid}")
        return f"<b>??{fid}??</b>"
    kind = f.get("kind", "M")
    return f'<span class="fact">{html.escape(str(f["value"]))}</span>{badge(kind)}'


def inline(reg: Registry, chapter: str, s: str) -> str:
    def src(m):
        target = m.group(1)
        path, _, sym = target.partition("#")
        check_src(reg, chapter, path, sym or None)
        short = path.replace("backend/alan/", "").replace("frontend/src/", "fe/")
        label = f"{short}" + (f" · {sym}" if sym else "")
        return f'<code class="src" title="{html.escape(path)}">{html.escape(label)}</code>'

    s = re.sub(r"\[\[src:([^\]]+)\]\]", src, s)
    s = re.sub(r"\{\{fact:([\w.-]+)\}\}", lambda m: fact_html(reg, m.group(1), chapter), s)

    def xref(m):
        kind, rid = m.group(1), m.group(2)
        if kind == "ch":
            c = reg.chapters.get(rid)
            if not c:
                reg.errors.append(f"[{chapter}] unknown chapter ref {rid}")
                return f"??{rid}??"
            return f'<a class="xref" href="#ch-{rid}">Chapter {c["num"]}</a>'
        if kind == "q":
            if rid not in reg.questions:
                reg.errors.append(f"[{chapter}] unknown question ref {rid}")
            if reg.doc == "handbook":
                return f'<a class="xref" href="#q-{rid}">{rid}</a>'
            return f'<a class="xref ext" href="{reg.q_link_target}#q-{rid}">{rid}</a>'
        if kind == "sec":
            return f'<a class="xref" href="#{rid}">§</a>'
        key = f"{kind}:{rid}"
        if key not in reg.numbers:
            reg.errors.append(f"[{chapter}] unknown ref {key}")
            return f"??{key}??"
        word = {"fig": "Figure", "tab": "Table", "eq": "Equation"}[kind]
        n = reg.numbers[key]
        return f'<a class="xref" href="#{reg.anchors[key]}">{word} {n}</a>' if kind != "eq" else \
            f'<a class="xref" href="#{reg.anchors[key]}">Eq. ({n})</a>'

    s = re.sub(r"\[\[(fig|tab|eq|ch|q|sec):([\w./-]+)\]\]", xref, s)
    s = re.sub(r"\{(impl|theory|alt|M|S|E|I|H|INF|PROP|C)\}", lambda m: badge(m.group(1)), s)
    return s


def figure_html(reg: Registry, fid: str, chapter: str) -> str:
    f = reg.figures.get(fid)
    if not f:
        reg.errors.append(f"[{chapter}] unknown figure {fid}")
        return f"<p><b>??figure {fid}??</b></p>"
    reg.used_figs.setdefault(fid, []).append(chapter)
    n = reg.numbers.get(f"fig:{fid}", "")
    prov = f'<span class="prov">{html.escape(f["source"])}</span>' if f.get("source") else ""
    return (f'<figure id="fig-{fid}" class="fig {f.get("size", "")}"><div class="fig-title"><a class="hself" href="#fig-{fid}">Figure {n}. {html.escape(f["title"])}</a></div>'
            f'<div class="fig-body">{f["svg"]}</div><figcaption>{inline(reg, chapter, f["caption"])} {prov}</figcaption></figure>')


def excerpt_html(reg: Registry, chapter: str, spec: str) -> str:
    parts = [p.strip() for p in spec.split("|")]
    path = parts[0]
    a, b = (int(x) for x in parts[1].split("-"))
    needle = parts[2] if len(parts) > 2 else None
    text = repo_text(path)
    if text is None:
        reg.errors.append(f"[{chapter}] excerpt file missing {path}")
        return "<p>??excerpt??</p>"
    lines = text.splitlines()[a - 1:b]
    body = "\n".join(lines)
    ok = needle is None or needle in body
    reg.src_refs.append((reg.doc, chapter, path, needle or f"L{a}-{b}", ok, "excerpt"))
    if not ok:
        reg.errors.append(f"[{chapter}] excerpt {path} {a}-{b} lacks {needle!r}")
    reg.excerpt_count += 1
    return (f'<div class="excerpt"><div class="ex-head"><span class="badge b-impl">ACTUAL REPOSITORY CODE</span> '
            f'<code>{html.escape(path)}</code> lines {a}–{b}</div><pre><code>{html.escape(body)}</code></pre></div>')


def preprocess(reg: Registry, chapter: str, text: str) -> str:
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    stack: list[str] = []
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^::: ?(\w+)\s*(.*)$", line)
        if line.strip() == ":::":
            if stack:
                kind = stack.pop()
                out.append("\n</div>\n" if kind != "eq" else "")
            i += 1
            continue
        if m:
            kind, rest = m.group(1), m.group(2).strip()
            if kind == "fig":
                out.append(f"\n<div markdown=\"0\">{figure_html(reg, rest, chapter)}</div>\n")
            elif kind == "tcap":
                tid, _, cap = rest.partition("|")
                tid = tid.strip()
                n = reg.numbers.get(f"tab:{tid}", "?")
                out.append(f'\n<div class="tcap" id="tab-{tid}">Table {n}. {inline(reg, chapter, cap.strip())}</div>\n')
            elif kind == "excerpt":
                out.append(f"\n<div markdown=\"0\">{excerpt_html(reg, chapter, rest)}</div>\n")
            elif kind == "eq":
                eid = rest.split()[0]
                body = []
                i += 1
                while i < len(lines) and lines[i].strip() != ":::":
                    body.append(lines[i])
                    i += 1
                n = reg.numbers.get(f"eq:{eid}", "?")
                content = inline(reg, chapter, "<br>".join(x.strip() for x in body if x.strip()))
                out.append(f'\n<div class="eq" id="eq-{eid}" markdown="0"><span class="eq-body">{content}</span>'
                           f'<span class="eq-num">({n})</span></div>\n')
            elif kind in BOX_KINDS:
                title = rest or BOX_KINDS[kind]
                out.append(f'\n<div class="box box-{kind}" markdown="1">\n<div class="box-title">{inline(reg, chapter, html.escape(title))}</div>\n')
                stack.append(kind)
            else:
                reg.errors.append(f"[{chapter}] unknown directive {kind}")
            i += 1
            continue
        out.append(line)
        i += 1
    if stack:
        reg.errors.append(f"[{chapter}] unclosed block(s) {stack}")
        out.extend("\n</div>\n" for _ in stack)
    return "\n".join(out)


MD_EXT = ["tables", "fenced_code", "attr_list", "md_in_html", "sane_lists", "def_list"]


def md_to_html(reg: Registry, chapter: str, text: str) -> str:
    # Protect fenced code from inline directive processing.
    blocks: list[str] = []

    def keep(m):
        blocks.append(m.group(0))
        return f"\x00CODE{len(blocks) - 1}\x00"

    text = re.sub(r"```.*?```", keep, text, flags=re.S)
    text = preprocess(reg, chapter, text)
    text = inline(reg, chapter, text)
    text = re.sub(r"\x00CODE(\d+)\x00", lambda m: blocks[int(m.group(1))], text)
    out = markdown.markdown(text, extensions=MD_EXT, output_format="html5")
    return out


def add_heading_ids(html_text: str, prefix: str, used: set[str]) -> tuple[str, list[tuple[int, str, str]]]:
    heads: list[tuple[int, str, str]] = []

    def repl(m):
        lvl, attrs, inner = int(m.group(1)), m.group(2) or "", m.group(3)
        idm = re.search(r'id="([^"]+)"', attrs)
        if idm:
            hid = idm.group(1)
        else:
            base = f"{prefix}-{slug(inner)}"
            hid, k = base, 2
            while hid in used:
                hid, k = f"{base}-{k}", k + 1
            attrs = f' id="{hid}"' + attrs
        used.add(hid)
        heads.append((lvl, hid, html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()))
        # A self-link makes Chrome export the id as a named destination (needed for bookmarks and page numbers).
        return f'<h{lvl}{attrs}><a class="hself" href="#{hid}">{inner}</a></h{lvl}>'

    html_text = re.sub(r"<h([1-4])((?:\s[^>]*)?)>(.*?)</h\1>", repl, html_text, flags=re.S)
    return html_text, heads


def load_chapter(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        return yaml.safe_load(fm) or {}, body
    return {}, raw
