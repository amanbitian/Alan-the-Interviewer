# Alan masterclass — editable sources

Everything in `docs/masterclass/*.pdf` and `Repository_Coverage_Matrix.xlsx` is generated from this folder. Edit the sources, then rebuild.

## Layout

| Path | What |
|---|---|
| `content/chapters/NN-*.md` | The 20 textbook chapters (front matter + sections A–Q) |
| `content/questions/*.yaml` | The 56 handbook answers (19 parts each) |
| `content/facts.yaml` | **Single source** of every measured or estimated number, with kind and source |
| `content/concepts.yaml` | Concept inventory (ID, source symbol, chapter, search term) |
| `content/front.md`, `revision.md`, `flashcards.yaml`, `glossary.yaml` | Front and back matter |
| `content/reference.md`, `cheatsheet.md`, `handbook_intro.md`, `diagrams_intro.md` | Other documents |
| `diagrams_*.py`, `charts*.py` | Every figure (SVG), registered with `@fig(id, title, caption, source)` |
| `lib/svg.py`, `lib/render.py`, `lib/pdf.py`, `assets/book.css` | Diagram toolkit, Markdown + directives renderer, Chrome PDF step, styles |
| `inventory.py` | Phase 1 inventory → `generated/inventory.json` |
| `build.py` | Builds all PDFs → `generated/build_state.json` |
| `audit.py` | Coverage matrix + quality checks → `Repository_Coverage_Matrix.xlsx`, `generated/audit.json` |
| `check_question_code.py` | Executes handbook code that prints results and compares with `# expected` lines |
| `montage.py`, `preview.py` | Render pages to PNG for visual review |

## Rebuild

Requirements: Python 3.11+, packages in `requirements.txt`, and Chrome or Edge (headless; set `CHROME_BIN` if not found).

```powershell
python -m venv $env:TEMP\mc-venv
& $env:TEMP\mc-venv\Scripts\python.exe -m pip install -r docs\masterclass\source\requirements.txt
& $env:TEMP\mc-venv\Scripts\python.exe docs\masterclass\source\inventory.py
& $env:TEMP\mc-venv\Scripts\python.exe docs\masterclass\source\build.py
& $env:TEMP\mc-venv\Scripts\python.exe docs\masterclass\source\audit.py
& $env:TEMP\mc-venv\Scripts\python.exe docs\masterclass\source\check_question_code.py
```

`build.py` prints every problem it finds: unknown figures, facts or cross-references, source references whose file or symbol no longer exists, code excerpts that no longer contain their expected text, and chapters missing any of sections A–Q. A clean build prints `0 problem(s)`.

## Directives in chapter Markdown

`::: fig ID` · `::: tcap ID | Caption` · `::: eq ID` … `:::` · `::: excerpt PATH | A-B | NEEDLE` · `::: KIND [Title]` … `:::` (boxes: objectives, theory, impl, warn, perf, measured, example, myth, takeaway, lab, interview, inference, illus, proposal, trace) · inline `{{fact:ID}}`, `[[src:PATH#SYMBOL]]`, `[[fig:ID]]`, `[[tab:ID]]`, `[[eq:ID]]`, `[[ch:ID]]`, `[[q:ID]]`, and labels `{impl} {theory} {alt} {M} {S} {E} {I} {H} {INF} {PROP}`.

Privacy: the scripts never read `.env` or `data/`; settings are listed by name with code defaults only, and secret-like names never show a value.
