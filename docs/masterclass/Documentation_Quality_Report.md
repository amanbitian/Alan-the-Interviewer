# Documentation Quality Report — Alan Engineering Masterclass

Built 1 Dec 2026 from repository snapshot **895ff8ca0736**. That ID is a SHA-256 prefix over the 600 inventoried files; the folder is not a Git repository, so there is no commit ID. Every number below comes from `source/generated/audit.json`, `source/generated/build_state.json` or `Repository_Coverage_Matrix.xlsx`, which `audit.py` regenerates.

## 1. Deliverables

| Deliverable | Pages | Bookmarks | Content |
|---|---|---|---|
| `Engineering_Masterclass.pdf` | 155 | 373 (parts → chapters → sections A–Q) | 20 chapters, 71 figures, 23 numbered tables, 31 numbered equations, 22 worked examples/traces, 20 labs, 60 flashcards, 90-entry glossary, study paths, self-assessment, reading list |
| `FAANG_Interview_Handbook.pdf` | 112 | 73 | 56 questions in the 19-part format |
| `Engineering_Reference.pdf` | 37 | 21 | hand-written subsystem reference + module, route, table, setting, call-type, prompt and test tables generated from the code |
| `Engineering_Cheat_Sheet.pdf` | 4 | 5 | 18 formulas, measured numbers, architecture, algorithms, common mistakes |
| `Architecture_Diagrams.pdf` | 44 | 93 | all 71 figures in chapter order, with captions and sources |
| `Repository_Coverage_Matrix.xlsx` | 10 sheets | — | Summary, Files, Concepts, API routes, Tables, Settings, Questions, Figures, Excluded, Limitations |
| Editable sources | `source/` | — | `source/README.md`; one command rebuilds everything |

All PDFs:

- have searchable, selectable text with embedded fonts (TrueType subsets, plus one Type 3 glyph set from a chart superscript, which is embedded by definition);
- have a clickable contents page with page numbers (the 4-page cheat sheet uses bookmarks only) and PDF bookmarks;
- have numbered, cross-linked figures, tables and equations.

The masterclass opens the handbook through 37 relative cross-document links. Each link was checked to land on the right page; for example, Q42 lands on handbook page 85.

## 2. Coverage (reverse audit)

### Files

| Measure | Count |
|---|---|
| Relevant source files (inventoried) | **600** (about 159,000 lines) |
| Files parsed by the inventory script (Python AST, TypeScript regex, route decorators, `__tablename__`, `ALAN_*` names) | 600 |
| Fully documented (validated source reference or code excerpt in a chapter) | **139** |
| Partially documented (named in chapter or handbook text, or covered at subsystem level and listed in the generated Reference) | **441** |
| Pending | **0** |
| Not applicable (empty package markers, trivial files) | 20 |
| Excluded categories, each with a reason (sheet "Excluded") | 15 |

By category (fully / partially / not applicable):

| Category | Fully | Partially | Not applicable |
|---|---|---|---|
| backend | 105 | 174 | 18 |
| frontend | 12 | 31 | 1 |
| voice | 2 | 0 | 0 |
| scripts | 5 | 1 | 1 |
| evaluation | 14 | 20 | 0 |
| prompts | 1 | 25 | 0 |
| tests | 0 | 127 | 0 |
| tools | 0 | 11 | 0 |
| configs | 0 | 10 | 0 |
| docs | 0 | 23 | 0 |
| evaluation results | 0 | 16 | 0 |
| evaluation reports | 0 | 3 | 0 |

**What "fully documented" means.** The file is referenced in a chapter, and the build verified that the file exists and the named symbol occurs in it. It does **not** mean every function in the file is explained.

"Partially documented" is a real limitation for readers who want line-level detail. The main areas are:

- 174 backend files covered only at subsystem level: ported entity, repository and DTO modules, and the Tier 4 fraud-stack internals;
- the 26 prompt files, described as a set;
- the 127 test files, counted and grouped but not explained one by one.

**Excluded, with reasons:**

- `.env`: secrets.
- Virtual environments and `node_modules`: vendored dependencies.
- `frontend/dist` and `tools/ts_parity/.bundles`: generated build output.
- Caches.
- `data/`: databases, media and candidate test data. Never read.
- `voice/voices` (biometric recordings) and the voice server log.
- `backups/` and `docs/history/`: byte copies of earlier versions.
- `output/`, `outputs/`, `tmp/`: generated output.
- `conversation/`: earlier design conversations.
- `docs/video/`: binary media.
- `docs/*.patch`: changes already in the live tree.
- The masterclass itself.

### Concepts

| Measure | Count |
|---|---|
| Concepts in the inventory (`content/concepts.yaml`) | 131 |
| Fully documented (source symbol verified **and** the concept's term found in its target chapter) | 131 |
| Partially documented / not documented | 0 / 0 |

This check proves each concept is located in the code and named in the right chapter. It does not prove the explanation is deep enough; depth was reviewed by reading (sections 3 and 4).

### Interview questions

There are 56 questions. Each of the 15 required areas has at least one:

| Area | Questions |
|---|---|
| AI / machine learning | 8 |
| LLM infrastructure | 7 |
| Data structures and algorithms | 5 |
| Database | 5 |
| Senior system design | 5 |
| Concurrency and distributed systems | 4 |
| Debugging and incident response | 4 |
| Backend | 3 |
| Real-time speech | 3 |
| Performance | 3 |
| Foundational CS | 2 |
| Information retrieval | 2 |
| Security | 2 |
| Principal strategy | 2 |
| Staff capacity planning | 1 |

- **Levels:** Foundational 4, Intermediate 12, Senior 26, Staff 12, Principal 2.
- **Length:** 457–1,080 words per answer (median 639).
- **Completeness:** every answer has all 19 parts and at least two follow-ups.

### Curriculum

Every major chapter has sections A–Q; the build checks this. Every foundational topic is labelled IMPLEMENTED, SUPPORTING THEORY or ALTERNATIVE DESIGN. The book now uses a separate CONFIGURATION label for code defaults and recorded set-up values, so these are no longer shown as measurements.

Topics Alan does not implement are taught as theory or alternatives and labelled that way:

- BM25, dense embeddings and reranking. Résumé matching uses rules plus model review; cosine similarity is implemented only for face embeddings.
- Continuous batching.
- Monotonic fencing tokens.
- Distributed tracing.
- Property-based tests and fault injection.
- SLOs.
- API versioning. The compatibility contract is route parity with the TypeScript build.
- WebSockets. Alan uses HTTP polling and streamed HTTP responses.
- Memory-hard password hashing.

## 3. Automated verification

| Check | Result |
|---|---|
| Source references (`[[src:…]]`) checked against files and symbols | **204 / 204 valid** |
| Code excerpts copied from the repository at build time, each with an expected-text check | 19, all matched |
| Unknown facts, figures, tables, equations, chapters or questions | 0 (`0 problem(s)` from `build.py`) |
| Numbers single-sourced in `facts.yaml` with a kind and a source | 66 (53 measured/simulated/historical, 13 configuration) |
| Handbook code blocks that print results, executed and compared with `# expected` | 21 / 21 match |
| Worked examples re-run with the repository's own functions | answer scores (Ch. 9), bank verdicts (Ch. 11), JD level inference (Ch. 2), technical hire level (Ch. 13, Q33), résumé negation, any-of, headings and stems (Ch. 17) |
| Duplicate paragraphs (≥ 30 words) across chapters and answers | **0** |
| Broken internal links | **0** |
| Text overflowing page margins | **0** |
| Empty pages | **0** |
| Pages less than 30 % filled (margins excluded) | masterclass 4 (pp. 49, 59, 127, 145: chapter tails before a new chapter), reference 3 (section ends), diagrams 1, handbook 0 |

Corrections made during authoring after checking the code:

- **Handbook answers:**
  - Q16: the repair recovers more JSON than first stated.
  - Q33 and Ch. 13: `_clamp` rounds 3.75 to 3.8.
  - Q40: a rounding slip.
  - Q46: an arithmetic slip; the burn is 0.18 %, not 1.8 %.
- **Diagrams:**
  - faster-whisper had been drawn as a separate process; it runs inside Alan's process.
  - Circuit-breaker keys are per lane only in the AMD profile.
  - The AMD background queue serves ordinary work first, then the observer and narrative summary, then résumé jobs.
  - The plan-cache key also includes the decoding seed.
- **Other text:**
  - The voice server's request field is `voiceId`.
  - Test-coverage claims were narrowed to what the test files contain.

Layout fixes made from page renders:

- figure label collisions;
- overflowing timeline labels;
- notes overflowing sequence frames;
- a faded phase diagram;
- contents-page group rows that forced page breaks;
- the cheat-sheet column layout;
- seven near-empty "Part" divider pages, replaced by banners on chapter openings;
- a running header on cover pages;
- lists merged into paragraphs (5 places);
- handbook questions now flow continuously, which removed 18 near-empty pages (149 → 112 pages).

## 4. Independent review

A separate reviewer (a fresh agent with no authoring context) worked through the set:

- rendered every page of all five PDFs and ran its own layout scan;
- checked about 50 groups of factual claims against the code, `log.md` and the run-3 report, running two worked examples in the project's virtual environment;
- read 18 handbook answers in full, including Q13, Q22, Q32, Q42, Q44, Q54 and Q55.

It found **26 issues: 1 high, 10 medium, 15 low**. It also confirmed that:

- code constants, thresholds and symbol names are almost all correct;
- numbers taken from `log.md` are copied faithfully;
- no long sentence is repeated across the handbook.

The full findings are in the session notes file `masterclass-independent-review.md`.

| Finding | Severity | Status |
|---|---|---|
| F01: Q55 credited the held-out Spearman gain (0.670 → 0.746) to the 0.4/0.6 blend; it belongs to the Round 6 re-scorer with a rounded mean. Q55 also claimed the combined system beat the 27B alone, which the log does not show. | high | **Fixed**: credited correctly; the claim is withdrawn and the log's numbers for the 27B alone are cited |
| F02: Ch. 5 credited Round 4 priority for a run-3 measurement | medium | **Fixed** |
| F03: code defaults and set-up values were badged MEASURED | medium | **Fixed**: new CONFIGURATION label; 13 facts reclassified |
| F04: Q42 listed two estimates as measured | medium | **Fixed** |
| F05 / F26: Ch. 1 latency budget contradicted Fig. 18.1 about STT, and mixed two benchmark cases in one sentence | medium / low | **Fixed** |
| F06: the missing-prompt fallback was called "silent"; the resolver does log a warning | medium | **Fixed** (Ch. 1, takeaways) |
| F07: Q33 uncapped case should be 3.85 / 3.89 | medium | **Fixed** |
| F08: impossible κ example | medium | **Fixed**: consistent 2×2 table, κ = 0.58 |
| F09: overlapping labels in Fig. 7.6 and Fig. 18.3 | medium | **Fixed**: legends; re-rendered and checked |
| F10: Q22 reasoning (compute-bound claim, estimate called measured, unlabelled α) | medium | **Fixed** |
| F11: Q36/Q42 compression arithmetic | medium | **Fixed**: 3.8 GB per 1,000 interviews, 50 GB for 90 days, 0.28 TB/day |
| F12: near-empty spill-over pages | low | **Mostly fixed**: handbook 0; masterclass 4 chapter-tail pages remain |
| F13: narrow table columns split long names (e.g. the settings table in the Reference) | low | **Open** |
| F14: heading near a page bottom (masterclass p. 18) | low | Not re-checked after the reflow |
| F15–F21, F23, F24: wrong noise floor, blend-bias wording, badge placement, Q32 rate, Q44 proposed flag shown as existing, Q55 overclaim and unlabelled number, Ch. 8 sentence, phase-budget caption, cheat-sheet contents page | low | **Fixed** |
| F22: several names for one concept; unexplained model name; M-stages used before they are defined | low | **Partly fixed**: synonyms added to the glossary, the 27B name explained, M-stages defined in Ch. 1 B. The terminology is not unified throughout the text. |
| F25: a code comment in `answer_rescorer.py` says 0.18 where `log.md` says 0.19 | low | **Not changed**: repository code is outside this task's scope. The book uses the log value. |

## 5. Remaining gaps

1. **Real-world validity.** Every quality and latency number comes from synthetic candidates on one PC (`log.md`, "Known limits"). The book labels this everywhere, but cannot remove it.
2. **Line-level depth.** 441 files are documented at subsystem level or by name only (section 2).
3. **Hardware and model figures.** GPU VRAM and bandwidth, and the Qwen3-8B architecture, are vendor and model-card values, not verified in the repository. They are labelled ESTIMATE where used. The 27B parameter count is taken from the model's name.
4. **Capacity plan (Q42, Ch. 18).** Datacenter inference throughput, batched Whisper speed and datacenter TTS speed are stated assumptions.
5. **Not recorded in the repository.** Prefix-cache hit rates, speculative-decoding acceptance rates, container start-up times and per-turn STT latency are missing from the logs. The analyses that need them say so.
6. **Open layout items.** F13 (column splits in wide tables), F14, the remaining 4 tail pages in the masterclass, and terminology unification (F22).
7. **Plain-English writing.** The writing follows ASD-STE100-inspired rules. No STE checker was run, and no formal compliance is claimed.

## 6. How to reproduce

See `source/README.md`. Run, in order:

1. `inventory.py`
2. `build.py` (expect `0 problem(s)`)
3. `audit.py`
4. `check_question_code.py`
