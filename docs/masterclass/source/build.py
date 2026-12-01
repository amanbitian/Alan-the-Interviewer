"""Build every masterclass deliverable from the shared sources.

    python docs/masterclass/source/build.py            # all documents
    python docs/masterclass/source/build.py masterclass handbook

Needs: markdown, pyyaml, matplotlib, pymupdf, openpyxl (see requirements.txt) and
Chrome or Edge (headless). Outputs go to docs/masterclass/.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lib import pdf as pdfmod  # noqa: E402
from lib.render import (ROOT, Registry, add_heading_ids, inline, load_chapter, md_to_html, prescan,  # noqa: E402
                        figure_html)

OUT = HERE.parent
BUILD = HERE / "generated" / "html"
CONTENT = HERE / "content"
CSS = (HERE / "assets" / "book.css").read_text(encoding="utf-8")

SECTION_LETTERS = "ABCDEFGHIJKLMNOPQ"
SECTION_NAMES = ["Learning objectives", "Prerequisite knowledge", "First-principles explanation", "Visual explanation",
                 "Mathematical foundations", "Algorithms and data structures", "Actual repository implementation",
                 "End-to-end worked example", "Architecture and design rationale", "Failure scenarios and edge cases",
                 "Performance analysis", "Testing and verification", "Improvements and production considerations",
                 "Common misconceptions", "Key takeaways", "Interview preparation", "Practical laboratory"]


def snapshot_id() -> str:
    inv = json.loads((HERE / "generated" / "inventory.json").read_text(encoding="utf-8"))
    h = hashlib.sha256()
    for f in sorted(inv["files"], key=lambda x: x["path"]):
        p = ROOT / f["path"]
        h.update(f["path"].encode())
        h.update(hashlib.sha256(p.read_bytes()).digest() if p.is_file() else b"-")
    return h.hexdigest()[:12]


def load_registry() -> Registry:
    reg = Registry()
    reg.facts = yaml.safe_load((CONTENT / "facts.yaml").read_text(encoding="utf-8"))
    import figures  # noqa: WPS433 - registers every figure
    reg.figures = figures.all_figures()
    for qf in sorted((CONTENT / "questions").glob("*.yaml")):
        for q in yaml.safe_load(qf.read_text(encoding="utf-8")) or []:
            q["_file"] = qf.name
            reg.questions[q["id"]] = q
    return reg


def chapters(reg: Registry) -> list[dict]:
    out = []
    for p in sorted((CONTENT / "chapters").glob("*.md")):
        fm, body = load_chapter(p)
        fm["body"] = body
        fm["path"] = p.name
        out.append(fm)
    for c in out:
        reg.chapters[c["id"]] = {"num": c["num"], "title": c["title"]}
    for c in out:
        prescan(c["id"], str(c["num"]), c["body"], reg)
    return out


def html_doc(title: str, body: str, running: str) -> str:
    extra = f'@page {{ @top-right {{ content: "{running}"; }} }} @page cover {{ @top-right {{ content: none; }} }}'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f'<style>{CSS}\n{extra}</style></head><body>{body}</body></html>')


def toc_row(cls: str, target: str, text: str) -> str:
    return (f'<div class="row {cls}"><a class="t" href="#{target}">{text}</a><span class="dots"></span>'
            f'<span class="pn" data-for="{target}"></span></div>')


def cover(title: str, sub: str, kicker: str, facts: list[tuple[str, str]], snap: str, extra: str = "") -> str:
    cells = "".join(f"<div><b>{html.escape(a)}</b>{html.escape(b)}</div>" for a, b in facts)
    return (f'<section class="cover"><div class="kicker">{kicker}</div><h1>{title}</h1><div class="sub">{sub}</div>'
            f'<div class="facts">{cells}</div>{extra}<div class="foot">Repository snapshot <b>{snap}</b> (SHA-256 prefix over the '
            f'{len(json.loads((HERE / "generated" / "inventory.json").read_text(encoding="utf-8"))["files"])} inventoried files) · '
            f'built {time.strftime("%d %b %Y")} · the repository is not a Git repository, so this snapshot ID replaces a commit ID. '
            f'Labels: <b>MEASURED</b>, <b>SIMULATED</b>, <b>ESTIMATE</b>, <b>ILLUSTRATIVE</b>, <b>HISTORICAL</b>, '
            f'<b>INFERENCE</b>, <b>PROPOSED</b>.</div></section>')


# ── masterclass ──────────────────────────────────────────────────────────
def build_masterclass(reg: Registry, chs: list[dict], snap: str) -> dict:
    reg.doc = "masterclass"
    used: set[str] = set()
    parts_html, toc = [], ['<nav class="toc"><h1 id="contents"><a class="hself" href="#contents">Contents</a></h1>']
    outline: list[tuple[int, str, str]] = [(1, "Contents", "contents")]
    current_part = None
    heads_by_ch: dict[str, list] = {}
    for c in chs:
        if c.get("part") != current_part:
            current_part = c.get("part")
            pid = f"part-{re.sub(r'[^a-z0-9]+', '-', current_part.lower())}"
            outline.append((1, f"Part: {current_part}", pid))
            part_banner = (f'<div class="part" id="{pid}"><div class="kicker">Part</div><h1><a class="hself" href="#{pid}">{html.escape(current_part)}</a></h1>'
                           f'<p>{html.escape(c.get("part_blurb", ""))}</p></div>')
        else:
            part_banner = ""
            toc.append(f'<div class="row grp"><span class="t">{html.escape(current_part)}</span></div>')
        body = md_to_html(reg, c["id"], c["body"])
        body, heads = add_heading_ids(body, c["id"], used)
        heads_by_ch[c["id"]] = heads
        letters = [(hid, txt) for lvl, hid, txt in heads if lvl == 2 and re.match(r"^[A-Q]\. ", txt)]
        missing = [L for L in SECTION_LETTERS if not any(t.startswith(L + ". ") for _, t in letters)] if c.get("major", True) else []
        if missing:
            reg.errors.append(f"[{c['id']}] missing sections {''.join(missing)}")
        status = c.get("labels", "")
        head = (f'<div class="chapter-head"><div class="kicker">Chapter {c["num"]}</div><h1 id="ch-{c["id"]}">{html.escape(c["title"])}</h1>'
                f'<div class="meta">{inline(reg, c["id"], status)}</div></div>')
        parts_html.append(f'<section class="chapter">{part_banner}{head}{body}</section>')
        outline.append((2, f'{c["num"]}. {c["title"]}', f'ch-{c["id"]}'))
        outline.extend((3 if lvl == 2 else 4, t, hid) for lvl, hid, t in heads if lvl in (2, 3))
        toc.append(toc_row("l1", f"ch-{c['id']}", f'{c["num"]}. {html.escape(c["title"])}'))
        if letters:
            toc.append('<div class="letters">' + " ".join(f'<a href="#{hid}" title="{html.escape(t)}">{t.split(".")[0]}</a>' for hid, t in letters)
                       + "</div>")
    back = build_backmatter(reg, chs)
    toc.append('<div class="row grp"><span class="t">Revision and reference</span></div>')
    for bid, btitle in back["toc"]:
        toc.append(toc_row("l1", bid, btitle))
        outline.append((1, btitle, bid))
    toc.append("</nav>")
    nfig = sum(1 for k in reg.numbers if k.startswith("fig:"))
    cov = cover("Alan Engineering Masterclass", "From first principles to production: computer science, AI and infrastructure "
                "engineering taught through one real interview system.", "Engineering textbook",
                [(str(len(chs)), "chapters, each with sections A–Q"), (str(nfig), "numbered figures"),
                 (str(len(reg.questions)), "interview answers in the handbook")], snap)
    intro = (CONTENT / "front.md").read_text(encoding="utf-8")
    intro_html = md_to_html(reg, "front", intro)
    intro_html, fheads = add_heading_ids(intro_html, "front", used)
    outline[1:1] = [(1, t, hid) for lvl, hid, t in fheads if lvl == 1]
    body = cov + "".join(toc) + f'<section class="chapter">{intro_html}</section>' + "".join(parts_html) + back["html"]
    doc = html_doc("Alan Engineering Masterclass", body, "Alan Engineering Masterclass")
    pages = pdfmod.build(doc, BUILD / "masterclass.html", OUT / "Engineering_Masterclass.pdf", "Alan Engineering Masterclass",
                         outline=[o for o in outline if o[0] <= 3])
    return {"pages": pages, "heads": heads_by_ch}


def build_backmatter(reg: Registry, chs: list[dict]) -> dict:
    parts, toc = [], []
    # Chapter summaries
    rows = "".join(f'<tr><td><a href="#ch-{c["id"]}">{c["num"]}. {html.escape(c["title"])}</a></td><td>{inline(reg, "back", html.escape(c.get("summary", "")))}</td></tr>'
                   for c in chs)
    parts.append(f'<section class="chapter"><h1 id="rev-summaries">Revision: chapter summaries</h1><table><thead><tr><th style="width:30%">Chapter</th>'
                 f'<th>One-paragraph summary</th></tr></thead><tbody>{rows}</tbody></table></section>')
    toc.append(("rev-summaries", "Revision: chapter summaries"))
    for name, title in (("revision.md", None),):
        p = CONTENT / name
        if p.is_file():
            h = md_to_html(reg, "revision", p.read_text(encoding="utf-8"))
            h, heads = add_heading_ids(h, "rev", set())
            parts.append(f'<section class="chapter">{h}</section>')
            toc.extend((hid, t) for lvl, hid, t in heads if lvl == 1)
    # Flashcards
    cards = yaml.safe_load((CONTENT / "flashcards.yaml").read_text(encoding="utf-8"))
    cells = "".join(f'<div class="card"><span class="tag">{html.escape(c["tag"])}</span><div class="front">{inline(reg, "cards", html.escape(c["q"]))}</div>'
                    f'<div class="back">{inline(reg, "cards", html.escape(c["a"]))}</div></div>' for c in cards)
    parts.append(f'<section class="chapter"><h1 id="rev-flashcards">Flashcards ({len(cards)})</h1><p class="small muted">Cover the lower half of '
                 f'each card, answer aloud, then check. Tags name the chapter.</p><div class="grid2">{cells}</div></section>')
    toc.append(("rev-flashcards", f"Flashcards ({len(cards)})"))
    # Glossary
    gl = yaml.safe_load((CONTENT / "glossary.yaml").read_text(encoding="utf-8"))
    rows = "".join(f"<tr><td><b>{html.escape(k)}</b></td><td>{inline(reg, 'glossary', html.escape(v))}</td></tr>" for k, v in sorted(gl.items(), key=lambda kv: kv[0].lower()))
    parts.append(f'<section class="chapter"><h1 id="rev-glossary">Glossary ({len(gl)} terms)</h1><table><thead><tr><th style="width:24%">Term</th><th>Meaning in this book</th>'
                 f'</tr></thead><tbody>{rows}</tbody></table></section>')
    toc.append(("rev-glossary", f"Glossary ({len(gl)} terms)"))
    return {"html": "".join(parts), "toc": toc}


# ── handbook ─────────────────────────────────────────────────────────────
Q_PARTS = [("title", "1. Question"), ("level", "2. Difficulty level"), ("concepts", "3. Concepts being tested"),
           ("expects", "4. What the interviewer expects"), ("assumptions", "5. Clarifying assumptions"),
           ("answer", "6. Detailed model answer"), ("reasoning", "7. Step-by-step technical reasoning"),
           ("diagram", "8. Diagram"), ("code", "9. Code or pseudocode"), ("complexity", "10. Complexity analysis"),
           ("example", "11. Worked example or capacity calculation"), ("alternatives", "12. Alternative solutions"),
           ("tradeoffs", "13. Design trade-offs"), ("edge", "14. Edge cases and failure scenarios"),
           ("testing", "15. Testing strategy"), ("repo", "16. Connection to the actual repository"),
           ("followups", "17. Follow-up questions"), ("wrong", "18. Common incorrect answers"), ("takeaway", "19. Key interview takeaway")]


def build_handbook(reg: Registry, snap: str) -> dict:
    reg.doc = "handbook"
    qs = sorted(reg.questions.values(), key=lambda q: q["id"])
    areas: dict[str, list] = {}
    for q in qs:
        areas.setdefault(q["area"], []).append(q)
    toc = ['<nav class="toc"><h1 id="contents"><a class="hself" href="#contents">Contents</a></h1>']
    body = []
    for area, items in areas.items():
        toc.append(f'<div class="row grp"><span class="t">{html.escape(area)}</span></div>')
        for q in items:
            toc.append(toc_row("", f"q-{q['id']}", f'{q["id"]} · {html.escape(q["short"])} <span class="level">{q["level"]}</span>'))
    toc.append("</nav>")
    for q in qs:
        parts = [f'<section class="qa"><div class="qa-head"><div class="qid">{q["id"]} · {html.escape(q["area"])} · FAANG-style '
                 f'<span class="level">{q["level"]}</span></div><h1 id="q-{q["id"]}">{html.escape(q["short"])}</h1></div>']
        for key, label in Q_PARTS:
            val = q.get(key)
            if key == "diagram":
                if val:
                    content = figure_html(reg, val, q["id"])
                    reg.numbers.setdefault(f"fig:{val}", "H")
                else:
                    content = f"<p class='muted small'>{inline(reg, q['id'], html.escape(q.get('diagram_note', 'Not needed: the reasoning above is linear.')))}</p>"
            elif key == "followups":
                content = "".join(f"<p><b>Q:</b> {inline(reg, q['id'], html.escape(f['q']))}</p>" + md_to_html(reg, q["id"], "**A:** " + f["a"]) for f in val or [])
                if len(val or []) < 2:
                    reg.errors.append(f"[{q['id']}] fewer than two follow-ups")
            elif key == "level":
                content = f"<p>{q['level']}</p>"
            elif key == "concepts":
                content = f"<p>{inline(reg, q['id'], html.escape(', '.join(val)))}</p>" if isinstance(val, list) else md_to_html(reg, q["id"], str(val))
            elif key == "title":
                content = md_to_html(reg, q["id"], str(val))
            else:
                if not val:
                    reg.errors.append(f"[{q['id']}] empty part {key}")
                    val = "—"
                content = md_to_html(reg, q["id"], str(val))
            parts.append(f'<div class="qa-part"><div class="lab">{label}</div>{content}</div>')
        parts.append("</section>")
        body.append("".join(parts))
    levels = {}
    for q in qs:
        levels[q["level"]] = levels.get(q["level"], 0) + 1
    intro = '<h1 id="hb-intro"><a class="hself" href="#hb-intro">How to use this handbook</a></h1>' + md_to_html(reg, "hb-intro", (CONTENT / "handbook_intro.md").read_text(encoding="utf-8"))
    cov = cover("FAANG-Style Interview Handbook", "Question-specific answers in a 19-part format, each tied to the Alan repository.",
                "Interview preparation", [(str(len(qs)), "questions"), (str(len(areas)), "areas"),
                                          (" / ".join(f"{levels.get(k, 0)}" for k in ("Foundational", "Intermediate", "Senior", "Staff", "Principal")),
                                           "Found. / Inter. / Senior / Staff / Principal")], snap)
    doc = html_doc("FAANG-Style Interview Handbook", cov + "".join(toc) + f'<section class="chapter">{intro}</section>' + "".join(body),
                   "Alan · FAANG-style interview handbook")
    outline = [(1, "Contents", "contents"), (1, "How to use this handbook", "hb-intro")]
    for area, items in areas.items():
        outline.append((1, area, f"q-{items[0]['id']}"))
        outline.extend((2, f"{q['id']} · {q['short']} ({q['level']})", f"q-{q['id']}") for q in items)
    pages = pdfmod.build(doc, BUILD / "handbook.html", OUT / "FAANG_Interview_Handbook.pdf", "FAANG-Style Interview Handbook (Alan)",
                         outline=outline)
    return {"pages": pages}


# ── simple documents (reference, cheat sheet) ─────────────────────────────
def build_simple(reg: Registry, snap: str, name: str, src: str, out: str, title: str, sub: str, kicker: str,
                 wrap_class: str = "", extra_html: str = "", extra_md: str = "") -> dict:
    reg.doc = name
    text = (CONTENT / src).read_text(encoding="utf-8") + "\n" + extra_md
    chunks = re.split(r"(?m)^# ", text)
    used: set[str] = set()
    body, toc = [], ['<nav class="toc"><h1 id="contents"><a class="hself" href="#contents">Contents</a></h1>']
    counter = 0
    outline = [(1, "Contents", "contents")]
    for chunk in chunks:
        if not chunk.strip():
            continue
        counter += 1
        prescan(f"{name}{counter}", str(counter), "# " + chunk, reg)
    for chunk in chunks:
        if not chunk.strip():
            continue
        h = md_to_html(reg, name, "# " + chunk)
        h, heads = add_heading_ids(h, name, used)
        for lvl, hid, t in heads:
            if lvl == 1:
                toc.append(toc_row("l1", hid, html.escape(t)))
            if lvl <= 2:
                outline.append((lvl, t, hid))
        body.append(f'<section class="chapter {wrap_class}">{h}</section>')
    toc.append("</nav>")
    if name == "cheatsheet":
        toc = []  # five short sections: the bookmarks are enough
    cov = cover(title, sub, kicker, [], snap)
    generated = extra_html
    doc = html_doc(title, cov + "".join(toc) + "".join(body) + generated, title)
    return {"pages": pdfmod.build(doc, BUILD / f"{name}.html", OUT / out, title, outline=outline)}


def build_diagrams(reg: Registry, chs: list[dict], snap: str) -> dict:
    reg.doc = "diagrams"
    body = ['<section class="chapter"><h1 id="dg-intro"><a class="hself" href="#dg-intro">How to read these diagrams</a></h1>'
            + md_to_html(reg, "dg", (CONTENT / "diagrams_intro.md").read_text(encoding="utf-8")) + "</section>"]
    toc = ['<nav class="toc"><h1 id="contents"><a class="hself" href="#contents">Contents</a></h1>']
    order = []
    outline = [(1, "Contents", "contents"), (1, "How to read these diagrams", "dg-intro")]
    for c in chs:
        figs = [m.group(1) for m in re.finditer(r"^::: fig ([\w.-]+)", c["body"], re.M)]
        if figs:
            order.append((c, figs))
    for c, figs in order:
        toc.append(toc_row("l1", f"dg-{c['id']}", f'Chapter {c["num"]}. {html.escape(c["title"])} ({len(figs)})'))
        items = "".join(figure_html(reg, f, f"dg-{c['id']}") for f in dict.fromkeys(figs))
        outline.append((1, f'Chapter {c["num"]}. {c["title"]}', f"dg-{c['id']}"))
        outline.extend((2, f'Figure {reg.numbers.get("fig:" + f, "")}. {reg.figures[f]["title"]}', f"fig-{f}") for f in dict.fromkeys(figs) if f in reg.figures)
        body.append(f'<section class="chapter"><h1 id="dg-{c["id"]}"><a class="hself" href="#dg-{c["id"]}">Chapter {c["num"]}. {html.escape(c["title"])}</a></h1>{items}</section>')
    toc.append("</nav>")
    n = sum(len(set(f)) for _, f in order)
    cov = cover("Architecture Diagrams", "Every figure of the masterclass in one place, in chapter order, with its caption and data source.",
                "Consolidated diagrams", [(str(n), "figures"), (str(len(order)), "chapters")], snap)
    doc = html_doc("Alan Architecture Diagrams", cov + "".join(toc) + "".join(body), "Alan · architecture diagrams")
    return {"pages": pdfmod.build(doc, BUILD / "diagrams.html", OUT / "Architecture_Diagrams.pdf", "Alan Architecture Diagrams", outline=outline)}


def main(argv: list[str]) -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    want = set(argv) or {"masterclass", "handbook", "reference", "cheatsheet", "diagrams"}
    snap = snapshot_id()
    reg = load_registry()
    chs = chapters(reg)
    results: dict = {"snapshot": snap}
    t0 = time.time()
    if "masterclass" in want:
        results["masterclass"] = build_masterclass(reg, chs, snap)
    if "handbook" in want:
        results["handbook"] = build_handbook(reg, snap)
    if "reference" in want:
        import reference
        results["reference"] = build_simple(reg, snap, "reference", "reference.md", "Engineering_Reference.pdf",
                                            "Engineering Reference", "A concise implementation reference generated from the code inventory.",
                                            "Implementation reference", extra_md=reference.generated_markdown())
    if "cheatsheet" in want:
        results["cheatsheet"] = build_simple(reg, snap, "cheatsheet", "cheatsheet.md", "Engineering_Cheat_Sheet.pdf",
                                             "Engineering Cheat Sheet", "Formulas, constants, algorithms and architecture on a few dense pages.",
                                             "Revision", wrap_class="cheat")
    if "diagrams" in want:
        results["diagrams"] = build_diagrams(reg, chs, snap)
    if (OUT / "Engineering_Masterclass.pdf").is_file() and (OUT / "FAANG_Interview_Handbook.pdf").is_file():
        results["cross_links"] = pdfmod.fix_cross_links(OUT / "Engineering_Masterclass.pdf", OUT / "FAANG_Interview_Handbook.pdf")
    state = {"snapshot": snap, "errors": reg.errors, "src_refs": reg.src_refs, "excerpts": reg.excerpt_count,
             "figures_used": reg.used_figs, "figures_defined": sorted(reg.figures),
             "masterclass_pages": results.get("masterclass", {}).get("pages", {}),
             "handbook_pages": results.get("handbook", {}).get("pages", {}),
             "heads": results.get("masterclass", {}).get("heads", {}), "seconds": round(time.time() - t0, 1)}
    (HERE / "generated" / "build_state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(f"built {sorted(want)} in {state['seconds']} s; {len(reg.errors)} problem(s)")
    for e in reg.errors[:80]:
        print("  -", e)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
