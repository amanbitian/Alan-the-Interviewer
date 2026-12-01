"""Phase 3 reverse-coverage audit and automated quality checks.

    python docs/masterclass/source/audit.py

Reads generated/inventory.json and generated/build_state.json (run build.py first), the content
sources and the rendered PDFs; writes Repository_Coverage_Matrix.xlsx and generated/audit.json.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf
import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE.parent
GEN = HERE / "generated"
CONTENT = HERE / "content"

DIR_MAP = [  # (path prefix, chapter id, feature)
    ("backend/alan/api/schemas/", "backend", "API contracts (DTOs)"),
    ("backend/alan/api/voice_clone", "tts", "Voice clone API"),
    ("backend/alan/api/resume", "resume", "Resume Scorer API"),
    ("backend/alan/api/alan_review", "verdicts", "Reviewer API"),
    ("backend/alan/api/alan_tech", "tech-engine", "Technical interview API"),
    ("backend/alan/api/", "backend", "HTTP API"),
    ("backend/alan/models/resume", "resume", "Resume storage"),
    ("backend/alan/models/", "storage", "Data model"),
    ("backend/alan/repositories/", "storage", "Repositories"),
    ("backend/alan/services/admin/alan_monitoring", "verdicts", "Monitoring"),
    ("backend/alan/services/admin/", "llm-serving", "Prompt and policy administration"),
    ("backend/alan/services/alan/brain/scoring/", "verdicts", "M5 scoring rules"),
    ("backend/alan/services/alan/brain/tier4/", "verdicts", "Fraud stack (Tier 4)"),
    ("backend/alan/services/alan/brain/types/", "model-stages", "Model output types"),
    ("backend/alan/services/alan/brain/prompts/", "llm-serving", "Seed prompts"),
    ("backend/alan/services/alan/brain/brain_llm", "llm-serving", "LLM client"),
    ("backend/alan/services/alan/brain/", "model-stages", "Interview brain"),
    ("backend/alan/services/alan/tts/", "tts", "Text to speech"),
    ("backend/alan/services/alan/types/", "state", "Shared types"),
    ("backend/alan/services/alan_interview/", "workflows", "Challenge launcher"),
    ("backend/alan/services/resume/", "resume", "Resume Scorer"),
    ("backend/alan/tech/bank/", "tech-engine", "Problem bank"),
    ("backend/alan/tech/sandbox", "sandbox", "Sandbox"),
    ("backend/alan/tech/scoring", "sandbox", "Technical scoring"),
    ("backend/alan/tech/", "tech-engine", "Technical engine"),
    ("backend/alan/services/alan/", "interview-engines", "Interview services"),
    ("backend/alan/queues", "concurrency", "Durable jobs"),
    ("backend/alan/locks", "concurrency", "Lease locks"),
    ("backend/alan/db", "storage", "Database"),
    ("backend/alan/security", "security", "Security"),
    ("backend/alan/metrics", "reliability", "Metrics"),
    ("backend/alan/amd_runtime", "llm-serving", "Dual-GPU runtime"),
    ("backend/alan/", "system", "Core"),
    ("backend/scripts/", "reliability", "Operations scripts"),
    ("backend/prompts/", "llm-serving", "Prompt texts"),
    ("backend/tests/", "reliability", "Tests"),
    ("frontend/src/admin/", "verdicts", "Admin and reviewer UI"),
    ("frontend/src/pages/local/resume/", "resume", "Resume Scorer UI"),
    ("frontend/src/pages/local/", "workflows", "Admin pages"),
    ("frontend/src/pages/interview/", "audio", "Interview room"),
    ("frontend/src/lib/tts", "tts", "Playback"),
    ("frontend/src/lib/", "audio", "Capture libraries"),
    ("frontend/src/api/", "backend", "API client"),
    ("frontend/", "system", "Frontend shell"),
    ("voice/", "tts", "Voice server"),
    ("evaluation/", "evaluation", "Evaluation"),
    ("tools/", "reliability", "Parity and benchmark tools"),
    ("docs/", "system", "Existing documentation"),
    ("", "system", "Project root"),
]

LIMITATIONS = [
    ("L01", "No real-candidate validation; all quality and latency results use synthetic candidates on one PC", "log.md Known limits", "Open"),
    ("L02", "Admission controls and session locks are process-local except the lease locks; no horizontal scaling", "architecture.md", "Open"),
    ("L03", "No global cap on concurrent sandbox containers", "architecture.md", "Open"),
    ("L04", "Snapshot sequence allocated as max+1 without a unique constraint (race)", "architecture.md", "Open"),
    ("L05", "SQLite foreign keys declared but not enforced (PRAGMA foreign_keys off)", "architecture.md", "Open"),
    ("L06", "create_all + additive column repair is not a migration system", "architecture.md, db.py", "Open"),
    ("L07", "Optional daemon-thread work (observer, warm-ups) lost on restart; warm-ups bypass admission", "architecture.md", "Open"),
    ("L08", "Missing technical prompt silently falls back to the general track (warning planned)", "README, log.md Round 13", "Decided, warning pending"),
    ("L09", "Candidate upload and Resume Scorer use different document readers", "log.md Round 13", "Decided"),
    ("L10", "Résumé jobs can hold the background model while an interview plan waits", "log.md Round 13", "Decided"),
    ("L11", "Model job-match review is generous with related-but-not-equivalent evidence", "log.md Round 13", "Open (stricter prompt is the next lever)"),
    ("L12", "Vision, face-model and voice-analysis paths verified with fakes only", "README", "Open"),
    ("L13", "~379 parity tests skipped without the original TypeScript repository", "log.md Round 13, README", "Open"),
    ("L14", "No encryption at rest; no retention/deletion policy for media and transcripts", "architecture.md", "Open"),
    ("L15", "Auth disabled by default for local use (guarded by loopback bind)", "README, security.py", "By design"),
    ("L16", "Fine-tuning data prepared but not run (no torch/peft in the environment)", "log.md Round 5/6e", "Open"),
    ("L17", "Halo/order effects of the live judge on real candidates not yet measured", "log.md Round 6b", "Open"),
    ("L18", "Cloned-voice first sound 6.5–7.3 s in 3 of 5 room runs (attributed to CPU load, not proven)", "log.md Round 12", "Open"),
    ("L19", "No SLOs, alerting, distributed tracing or soak tests", "this audit", "Open"),
    ("L20", "Unresolved: what counts as fraud vs recruiter review for contradicted claims (policy)", "evaluation/regression/run3/REPORT.md", "Policy decision (HL1C default)"),
]


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def chapter_texts() -> dict[str, str]:
    out = {}
    for p in sorted((CONTENT / "chapters").glob("*.md")):
        raw = p.read_text(encoding="utf-8")
        cid = re.search(r"^id:\s*(\S+)", raw, re.M).group(1)
        out[cid] = raw
    return out


def questions() -> list[dict]:
    qs = []
    for f in sorted((CONTENT / "questions").glob("*.yaml")):
        qs.extend(yaml.safe_load(f.read_text(encoding="utf-8")) or [])
    return qs


def map_dir(path: str) -> tuple[str, str]:
    for prefix, ch, feat in DIR_MAP:
        if path.startswith(prefix):
            return ch, feat
    return "system", "Project root"


def paragraphs(text: str) -> list[str]:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    out = []
    for para in re.split(r"\n\s*\n", text):
        norm = " ".join(re.sub(r"[^a-z0-9 ]", " ", para.lower()).split())
        if len(norm.split()) >= 30:
            out.append(norm)
    return out


def pdf_checks(pdf: Path) -> dict:
    d = pymupdf.open(pdf)
    W = d[0].rect.width
    overflow, empty, sparse, fonts_not_embedded = [], [], [], set()
    chars = 0
    for i, page in enumerate(d):
        text = page.get_text()
        chars += len(text)
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for span in line["spans"]:
                    x0, y0, x1, y1 = span["bbox"]
                    if span["text"].strip() and (x1 > W - 8 or x0 < 8):
                        overflow.append((i + 1, span["text"][:40]))
        if i > 0 and len(text.strip()) < 40 and not page.get_images() and len(page.get_drawings()) < 5:
            empty.append(i + 1)
        H = page.rect.height
        blocks = [b for b in page.get_text("blocks") if b[4].strip() and b[1] > 45 and b[3] < H - 45]
        if blocks:
            used = max(b[3] for b in blocks) / page.rect.height
            if used < 0.3:
                sparse.append(i + 1)
        for f in page.get_fonts():
            if f[1] in ("", "n/a"):
                fonts_not_embedded.add(f[3])
    return {"pages": d.page_count, "chars": chars, "overflow_spans": overflow[:20], "overflow_count": len(overflow),
            "empty_pages": empty, "sparse_pages": sparse, "fonts_not_embedded": sorted(fonts_not_embedded),
            "bookmarks": len(d.get_toc())}


def main() -> int:
    inv = load(GEN / "inventory.json")
    state = load(GEN / "build_state.json")
    chs = chapter_texts()
    qs = questions()
    mc_pages = state.get("masterclass_pages", {})
    ch_page = {cid: mc_pages.get(f"ch-{cid}") for cid in chs}

    # explicit source references by file (masterclass only = substantive explanation)
    refs = defaultdict(set)
    any_refs = defaultdict(set)
    for doc, chapter, path, sym, ok, why in state["src_refs"]:
        if ok:
            any_refs[path].add(f"{doc}:{chapter}")
            if doc == "masterclass":
                refs[path].add(chapter)
    q_text = {q["id"]: yaml.safe_dump(q, allow_unicode=True) for q in qs}

    rows = []
    status_count = Counter()
    for f in inv["files"]:
        path = f["path"]
        base = Path(path).name
        stem = Path(path).stem
        ch, feat = map_dir(path)
        named = sorted(cid for cid, t in chs.items() if base in t or (len(stem) > 6 and f"{stem}." in t) or path in t)
        qids = sorted(qid for qid, t in q_text.items() if base in t or path in t)
        if f["category"] in ("backend", "frontend", "voice", "script", "tool") and f["lines"] <= 3 and not f.get("symbols"):
            status, evidence = "Not applicable", "empty package marker or trivial file"
        elif path in refs:
            status, evidence = "Fully documented", "validated source reference/excerpt in chapter(s): " + ", ".join(sorted(refs[path]))
        elif named:
            status, evidence = "Partially documented", "named in chapter text: " + ", ".join(named)
        elif qids:
            status, evidence = "Partially documented", "named in handbook answers"
        elif f["category"] in ("backend", "frontend", "voice", "script", "tool", "evaluation", "prompt", "test"):
            status, evidence = "Partially documented", f"subsystem covered in chapter '{ch}'; listed in the generated Reference"
        else:
            status, evidence = "Pending", "not referenced by name; covered only by subsystem mapping"
        status_count[status] += 1
        chapters = sorted(refs.get(path, set()) | set(named)) or [ch]
        syms = ", ".join(s["name"] for s in (f.get("symbols") or [])[:8])
        concept_names = [c[1] for c in yaml.safe_load((CONTENT / "concepts.yaml").read_text(encoding="utf-8"))
                         if isinstance(c, list) and c[2] and c[2].split("#")[0] == path]
        rows.append([path, f["category"], f["lines"], syms, feat, "; ".join(concept_names[:4]),
                     ", ".join(chapters), ", ".join(str(ch_page.get(c) or "") for c in chapters if ch_page.get(c)),
                     ", ".join(qids[:8]), status, evidence])

    # concepts
    concepts = yaml.safe_load((CONTENT / "concepts.yaml").read_text(encoding="utf-8"))
    crow, cstat = [], Counter()
    for cid, name, src, sub, purpose, deps, diff, chap, term in concepts:
        path, _, sym = (src or "").partition("#")
        if path:
            text = (ROOT / path).read_text(encoding="utf-8", errors="replace") if (ROOT / path).is_file() else None
            src_ok = text is not None and (not sym or re.search(r"(?<![\w$])" + re.escape(sym) + r"(?![\w$])", text))
            ver = "source verified" if src_ok else "SOURCE NOT FOUND"
        else:
            src_ok, ver = True, "theory (no source)"
        term = str(term)
        in_chapter = chap in chs and term.lower() in chs[chap].lower()
        status = "Fully documented" if (src_ok and in_chapter) else ("Partially documented" if src_ok else "Pending")
        cstat[status] += 1
        crow.append([cid, name, src or "—", sub, purpose, deps or "—", diff, chap, ch_page.get(chap) or "", status,
                     f"{ver}; term '{term}' {'found' if in_chapter else 'NOT found'} in chapter"])

    # quality checks
    dup = Counter()
    where = defaultdict(list)
    for cid, t in chs.items():
        for p in paragraphs(t):
            dup[p] += 1
            where[p].append(cid)
    for q in qs:
        for key in ("answer", "reasoning", "tradeoffs", "edge", "testing", "wrong", "takeaway", "alternatives"):
            for p in paragraphs(str(q.get(key) or "")):
                dup[p] += 1
                where[p].append(q["id"])
    duplicates = [(where[p], p[:120]) for p, n in dup.items() if n > 1]
    q_parts = ["title", "level", "concepts", "expects", "assumptions", "answer", "reasoning", "code", "complexity", "example",
               "alternatives", "tradeoffs", "edge", "testing", "repo", "followups", "wrong", "takeaway"]
    q_missing = [(q["id"], k) for q in qs for k in q_parts if not q.get(k)]
    q_short = [q["id"] for q in qs if len(q.get("followups") or []) < 2]
    q_words = {q["id"]: len(yaml.safe_dump(q).split()) for q in qs}
    pdfs = {p.name: pdf_checks(p) for p in sorted(OUT.glob("*.pdf"))}

    audit = {
        "files_total": len(inv["files"]), "file_status": status_count, "concepts_total": len(concepts), "concept_status": cstat,
        "src_refs_total": len(state["src_refs"]), "src_refs_ok": sum(1 for r in state["src_refs"] if r[4]),
        "excerpts": state["excerpts"], "build_errors": state["errors"],
        "figures_defined": len(state["figures_defined"]), "figures_used": len(state["figures_used"]),
        "figures_unused": sorted(set(state["figures_defined"]) - set(state["figures_used"])),
        "duplicate_paragraphs": duplicates, "question_missing_parts": q_missing, "question_few_followups": q_short,
        "question_words_min": min(q_words.values()), "question_words_median": sorted(q_words.values())[len(q_words) // 2],
        "questions": len(qs), "questions_by_level": Counter(q["level"] for q in qs), "questions_by_area": Counter(q["area"] for q in qs),
        "pdfs": pdfs, "routes": len(inv["routes"]), "tables": len(inv["tables"]), "env": len(inv["env"]),
        "excluded": inv["excluded"], "snapshot": state["snapshot"],
    }
    (GEN / "audit.json").write_text(json.dumps(audit, indent=1, default=list), encoding="utf-8")

    # workbook
    wb = Workbook()
    hdr_fill = PatternFill("solid", fgColor="1E293B")

    def sheet(title, header, data, widths):
        ws = wb.create_sheet(title)
        ws.append(header)
        for r in data:
            ws.append(list(r))
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = hdr_fill
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        return ws

    ws = wb.active
    ws.title = "Summary"
    summary = [
        ("Repository snapshot", state["snapshot"]),
        ("Relevant source files (inventoried)", len(inv["files"])),
        ("Files inspected by the inventory script", len(inv["files"])),
        ("Files fully documented (validated source reference)", status_count["Fully documented"]),
        ("Files partially documented", status_count["Partially documented"]),
        ("Files pending", status_count["Pending"]),
        ("Files not applicable", status_count["Not applicable"]),
        ("Excluded categories", len(inv["excluded"])),
        ("Concepts in inventory", len(concepts)),
        ("Concepts fully documented", cstat["Fully documented"]),
        ("Concepts partially documented", cstat["Partially documented"]),
        ("Concepts pending", cstat["Pending"]),
        ("Source references checked / valid", f"{len(state['src_refs'])} / {audit['src_refs_ok']}"),
        ("Repository code excerpts", state["excerpts"]),
        ("API routes / tables / settings", f"{len(inv['routes'])} / {len(inv['tables'])} / {len(inv['env'])}"),
        ("Interview questions", len(qs)),
        ("Figures defined / used", f"{audit['figures_defined']} / {audit['figures_used']}"),
        ("Duplicate paragraphs (≥ 30 words)", len(duplicates)),
    ]
    ws.append(["Measure", "Value"])
    for r in summary:
        ws.append(list(r))
    ws.column_dimensions["A"].width = 52
    ws.column_dimensions["B"].width = 40
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = hdr_fill
    sheet("Files", ["Source path", "Category", "Lines", "Symbols (first 8)", "Feature", "Engineering concepts", "Chapter(s)",
                    "Masterclass page", "Interview question IDs", "Status", "Verification evidence"], rows,
          [52, 12, 7, 40, 24, 30, 22, 10, 18, 18, 50])
    sheet("Concepts", ["Concept ID", "Concept", "Source#symbol", "Subsystem", "Purpose", "Dependencies", "Difficulty", "Chapter",
                       "Page", "Status", "Verification"], crow, [9, 28, 50, 14, 36, 14, 12, 16, 7, 18, 46])
    pre = {}
    for f in inv["files"]:
        if "/api/" in f["path"] or f["path"] == "voice/server.py":
            m = re.search(r'router\s*=\s*APIRouter\(\s*prefix="([^"]*)"', (ROOT / f["path"]).read_text(encoding="utf-8", errors="replace"))
            pre[f["path"]] = m.group(1) if m else ""
    sheet("API routes", ["Method", "Full path", "File", "Chapter"],
          [[r["method"], pre.get(r["file"], "") + r["path"], r["file"], map_dir(r["file"])[0]] for r in inv["routes"]], [8, 60, 50, 16])
    sheet("Tables", ["Table", "Model class", "File", "Chapter"],
          [[t["table"], t["class"], t["file"], map_dir(t["file"])[0]] for t in inv["tables"]], [36, 34, 50, 14])
    env_where = defaultdict(set)
    for f in inv["files"]:
        for e in f.get("env", []):
            env_where[e].add(f["path"])
    sheet("Settings", ["Setting", "Referenced in"], [[e, ", ".join(sorted(env_where[e]))[:300]] for e in inv["env"]], [42, 100])
    sheet("Questions", ["ID", "Short title", "Area", "Level", "Concepts", "Diagram", "Words"],
          [[q["id"], q["short"], q["area"], q["level"], ", ".join(q["concepts"]), q.get("diagram") or "—", q_words[q["id"]]] for q in qs],
          [7, 44, 30, 12, 50, 18, 8])
    figs = state["figures_used"]
    sheet("Figures", ["Figure ID", "Used in"], [[k, ", ".join(sorted(set(v)))] for k, v in sorted(figs.items())], [26, 80])
    sheet("Excluded", ["Path pattern", "Reason"], inv["excluded"], [50, 100])
    sheet("Limitations", ["ID", "Limitation or unresolved question", "Source", "Status"], LIMITATIONS, [6, 90, 36, 28])
    wb.save(OUT / "Repository_Coverage_Matrix.xlsx")
    print(json.dumps({k: audit[k] for k in ("files_total", "file_status", "concept_status", "src_refs_total", "src_refs_ok",
                                            "excerpts", "figures_unused", "question_missing_parts", "question_few_followups",
                                            "question_words_min", "question_words_median")}, indent=1, default=list))
    print("duplicates:", len(duplicates))
    for w, p in duplicates[:10]:
        print("  ", w, p)
    for n, c in pdfs.items():
        print(n, {k: c[k] for k in ("pages", "overflow_count", "empty_pages", "fonts_not_embedded", "bookmarks")}, "sparse:", c["sparse_pages"][:30])
    return 0


if __name__ == "__main__":
    sys.exit(main())
