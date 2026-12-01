---
id: resume
num: 17
part: "Document intelligence"
part_blurb: "Parsing documents, judging their quality, matching them to requirements, and keeping every edit traceable."
title: "The Resume Scorer: parsing, quality rubric, ATS checks, job matching, market fit, versions and export"
labels: "{impl} Bounded PDF/DOCX/TXT/MD extraction with OCR fallback, heading detection, deterministic rubric with coverage-weighted scores, ATS parse checks, keyword/stem/negation/alternative matching, model adjudication with code-checked evidence ids, digest caching, market snapshots, versioned drafts with line provenance, export round-trip. {theory} BM25, embeddings, cosine similarity, retrieval metrics. {alt} Embedding retrieval for matching."
summary: "A résumé is extracted within strict limits, split into lines with sections, and checked by deterministic rules; optional local-model judgements add semantic checks with evidence ids verified in code. Scores are weighted averages that are withheld when coverage is too low. Job matching combines catalogue skills (minus denied ones), alternatives, terms and light stems, with the model reviewing unclear requirements. Every saved version records where each line came from; exports must survive a text round trip."
---

## A. Learning objectives

::: objectives
- Describe a bounded document-extraction pipeline and its failure modes (scanned PDFs, reading order, columns).
- Explain Alan's heading detection rules and why they fixed 60 of 77 résumés.
- Compute a coverage-weighted score and decide when it must be withheld.
- Implement requirement matching with negation and Boolean alternatives; compare it with BM25 and embeddings.
- Explain digest-keyed caching, partial reports, line provenance and the export round-trip check.
:::

## B. Prerequisite knowledge

Regular expressions; [[ch:llm-serving]] (résumé calls are loopback-only, never retried); [[ch:storage]] (optimistic save); [[ch:evaluation]] (precision and recall).

## C. First-principles explanation

**Document intelligence** turns semi-structured documents into structured facts with *evidence*: every judgement should point to the line it is based on. Three hard problems recur: (1) getting the text out in the right order (PDF stores glyphs at coordinates, not paragraphs; columns and tables scramble order; scans have no text at all), (2) segmenting into sections and items, (3) matching free text to requirements robustly (synonyms, inflections, negation, alternatives).

**Bounded extraction.** Untrusted files can be huge or adversarial. Alan caps input at 8 MB, 16 pages and 48,000 characters, extracts native text first and runs Tesseract OCR only on pages without usable text, at most four per PDF. A second parser (when installed) compares reading order; a missing comparison lowers *coverage* rather than failing.

**Sections.** Résumés use many heading styles. Round 13's `heading_section`: an exact alias match; otherwise a short line (1–6 words, ≤ 60 characters, no digits or punctuation like `.,;!?|@/`, no role noun such as "manager") that is in capitals or ends with ":" — or a Title-Case phrase of ≤ 4 words that starts or ends with a section keyword. Job titles in capitals ("PROJECT MANAGER") are rejected by the role-noun test. Effect: résumés with no scorable lines {{fact:resume_headings}}.

**Rubric with coverage.** The quality score has seven categories (impact 25, experience 20, writing 15, skills 10, structure 10, brevity 10, consistency 10) and named checks in each. Some checks are deterministic, some semantic (model). A score is meaningful only if enough of it was actually evaluated: Alan computes the share of weight that was scored (*coverage*) and withholds the score below 65 % or when a critical check ("Outcome", "Essential content") is missing. Honest uncertainty beats a confident number built on half the evidence.

**Matching requirements.** A requirement like "3+ years of Python or Go; experience with Kubernetes" needs: skills from a catalogue (regexes with aliases, e.g. "postgres" → PostgreSQL); *alternatives* ("Python or Go" needs one, not both); *negation* ("Never used Kubernetes" is not evidence); competency requirements that are not catalogue skills ("translate a business decision into a measurable modelling problem"), matched by shared word *stems* ("modeling" ~ "models"). Lines from work sections with context beat a bare mention in a skills list. Unclear rows can be reviewed by the model, in batches.

**Retrieval theory** {theory}. Classic ranking functions such as **BM25** weight a term by its rarity across documents (IDF) and saturate repeated occurrences (k<sub>1</sub>) with length normalisation (b). **Embeddings** map texts to vectors so that related meanings are close; **cosine similarity** measures closeness. Alan's résumé matcher uses neither ({alt}): with one résumé and a handful of requirements, explicit rules plus a small model review are more explainable. Cosine similarity *is* implemented elsewhere in Alan — on face embeddings for identity checks ([[ch:verdicts]]).

**Versions and provenance.** A résumé editor must never invent claims. Each saved version stores per-line provenance: original upload, a supported model suggestion the user accepted, or a user edit the user confirmed as factual. Saving new or changed claims without confirmation is refused (409).

**Export round trip.** After generating a PDF or DOCX, Alan extracts its text again and compares tokens with the source; any difference (missing glyphs in a font, truncation, reordering) blocks the download.

## D. Visual explanation

::: fig resume_pipeline

::: fig match_flow

## E. Mathematical foundations

::: eq rubric
score = round( 20 · Σ<sub>scored</sub> r<sub>i</sub>·w<sub>i</sub> / Σ<sub>scored</sub> w<sub>i</sub> ),  coverage = Σ<sub>scored</sub> w<sub>i</sub> / Σ<sub>applicable</sub> w<sub>i</sub>
:::

r<sub>i</sub> ∈ [0, 5] (so ×20 gives 0–100); each check's weight w<sub>i</sub> is its category weight divided by the number of checks in the category. Score withheld if coverage < 0.65 or a critical check is unscored.

::: example Worked example: coverage decides whether a score exists
Impact (25) has 9 checks → 2.78 each; structure (10) has 5 → 2 each. Suppose only these were scorable: 5 impact checks rated 3 (13.9 weight), 5 structure checks rated 4 (10 weight), plus experience fully rated 3.5 (20) and writing rated 4 (15): scored weight = 58.9 of 100 applicable → coverage 0.589 < 0.65 → **score withheld**, even though a weighted mean (≈ 72) could be computed. Adding the 4 remaining impact checks (incl. "Outcome") raises coverage to 0.70 → score shown.
:::

::: eq bm25
BM25(q, d) = Σ<sub>t∈q</sub> IDF(t) · f(t,d)·(k<sub>1</sub>+1) / ( f(t,d) + k<sub>1</sub>·(1 − b + b·|d|/avgdl) )
:::

::: example Worked example: BM25 for one term {theory}
Corpus of N = 100 résumé lines; "kubernetes" appears in n = 5. IDF = ln((N − n + 0.5)/(n + 0.5) + 1) = ln(95.5/5.5 + 1) = ln(18.36) = 2.91. A line of length 12 (avgdl 15) mentions it once, k<sub>1</sub> = 1.2, b = 0.75: denominator = 1 + 1.2·(0.25 + 0.75·0.8) = 1 + 1.2·0.85 = 2.02 → score = 2.91 · 2.2/2.02 = 3.17. A line "never used kubernetes" scores the same — BM25 has no notion of negation, one reason Alan uses explicit rules.
:::

::: eq cosine
cos(a, b) = a·b / (‖a‖ ‖b‖)  (= a·b when both are L2-normalised, as in Alan's face embeddings)
:::

Example: a = (0.6, 0.8), b = (0.8, 0.6) → 0.48 + 0.48 = 0.96 (very similar).

**Market fit.** For the 25 most frequent skills in an imported job sample, with frequency f<sub>k</sub> and factor φ<sub>k</sub> (supported 1, mentioned 0.3, not evidenced 0): fit = 100 · Σ f<sub>k</sub>φ<sub>k</sub> / Σ f<sub>k</sub>. The frequencies describe the *sample* (date, size and employer count are shown), not the market.

## F. Algorithms and data structures

**Negation-aware skill extraction** (`positive_skills`): for each catalogue skill match, look at the 60 characters before it; if they end with a negation cue (never, no, not, without, lack…, unfamiliar with, n't, nor) within the same clause (no `.;,:()` in between, ≤ 40 characters), skip it. O(S·L) for S skills and line length L.

**Alternatives** (`skills_any_of`): find spans of named skills in order; every gap between consecutive skills must be ",", "/", "or", ", or" or "either", and no gap may contain "and" or "&" → any-of. "Python, Java or Go" → any-of; "Python and SQL" → all-of.

**Stemming** (`stem`): strip the first matching suffix from a fixed list (izations, ization, …, ing, ed, es, ly, al, s) if ≥ 4 characters remain — a light Porter-style stemmer. A competency requirement is *partly* evidenced when a work line shares ≥ 3 stems and ≥ 1/3 of the requirement's stems (`STEM_MIN`, `STEM_SHARE` — "the best of the settings swept", Round 13).

::: trace Trace: requirement "Never mind tools — strong experience evaluating ranking models"
Requirement stems (after stop/generic words): {strong?, evaluat, rank, model} — "experience", "strong" are stop words → {evaluat, rank, model}. Line: "Evaluated learning-to-rank models with NDCG on 2M queries" → stems {evaluat, learning-to-rank?, model, ndcg, queri…}. Shared: {evaluat, model} = 2 < STEM_MIN 3 → not partial by stems; it still becomes a candidate line (≥ 2 shared stems) and can be classed "mentioned" or sent to model review as unclear. Lesson: thresholds trade false matches against misses; Round 13 measured the trade-off on 77 résumés.
:::

**Batching and caching** (`semantic.evaluate`): at most 60 bullets (evenly sampled), batches of 18, each line keyed by digest(model, target role/level/locale, section, text); cached results are reused, only missing lines are sent. Model rows are accepted only if their `id` is one of the batch's ids and the ratings array has the expected length — evidence ids are *assigned and checked in code*.

## G. Actual repository implementation

::: excerpt backend/alan/services/resume/assessment.py | 368-380 | _NEGATION

| Concern | Symbol |
|---|---|
| Extraction | [[src:backend/alan/services/resume/documents.py#extract]], `MAX_BYTES`, `MAX_PAGES`, `_ocr` |
| Sections, rubric, ATS, matching | [[src:backend/alan/services/resume/assessment.py#heading_section]], `deterministic`, `weighted`, `quality`, `ats`, `match_job`, `positive_skills`, `skills_any_of`, `stem` |
| Model judgements | [[src:backend/alan/services/resume/semantic.py#evaluate]], `adjudicate`, `rewrite`, `MATCH_LIMIT`, `MATCH_BATCH` |
| Storage, jobs, versions | [[src:backend/alan/services/resume/workspace.py#save]], `upload`, `start_run`, `process_resume_job`, `restore`, `compare` |
| Exports | [[src:backend/alan/services/resume/exports.py#export]] |
| Tables | [[src:backend/alan/models/resume.py]] `resume_documents`, `resume_versions`, `resume_runs`, `resume_market_snapshots`, `resume_semantic_cache` |
| API | [[src:backend/alan/api/resume.py]] (owner-scoped; `PrivateJson` responses) |
| UI | [[src:frontend/src/pages/local/resume/ResumeScorerPage.tsx]], `ResumeEditor.tsx`, `ResumeReport.tsx` |
| Benchmark | [[src:evaluation/resume/bench_resume_scorer.py]] |

ATS checks and weights: file integrity 5, extractable text 25, reading order 20, essential-field recall 25, section identification 15, columns/tables/text boxes 6, headers or footers 2, character corruption 2. Résumé jobs run on their own worker lane with rewrites before analysis, on the background model lane, with prompts and replies excluded from content logs (README).

## H. End-to-end worked example

1. Upload `cv.pdf` (2 pages). SHA-256 checksum checked for duplicates; original stored under `data/resume-originals/`. Native text found on both pages → no OCR.
2. Lines split; "WORK EXPERIENCE" (capitals, keyword) and "Projects:" (colon) become headings; "SENIOR DATA ANALYST" is rejected (role noun).
3. Deterministic checks: contact details, action verbs (`ACTION` regex), date ranges, personal data lines (`PERSONAL` regex flags "Date of birth:"), numbers.
4. With the local model on: 22 bullets → 2 batches (18 + 4); impact ratings per line; coverage 0.92 → score 71.
5. Match against a pasted JD: "Docker or Kubernetes" → any-of; line "Containerised services with Docker" → supported. "Never used Kubernetes" elsewhere does not count. 3 unclear competency rows → one model batch.
6. The user accepts a supported rewrite suggestion and edits another line, confirming it as factual → version 2 with provenance per line. Export PDF → round trip passes → download.

## I. Architecture and design rationale

::: tcap match_alts | Matching approaches
| Approach | Explainable | Handles negation/alternatives | Handles paraphrase | Infrastructure | Alan |
|---|---|---|---|---|---|
| Exact keywords {alt} | yes | no | no | none | baseline (86 % of own-job requirements not evidenced, Round 13 comment) |
| Rules + stems + model review {impl} | yes (evidence ids) | yes | partly (stems, model) | local model optional | yes |
| BM25 ranking {alt} | partly | no | no | index | no |
| Embedding retrieval {alt} | weak | no | yes | embedding model | no |

Measured (rules only, 77 résumés): own vs unrelated job 3 vs 0 → 12 vs 3; own job higher {{fact:resume_match_rules}}. With the 27B (8 résumés): {{fact:resume_match_model}} — the model is generous with related-but-not-equivalent lines; a stricter review prompt is the noted next lever {M}.

## J. Failure scenarios and edge cases

- **Scanned PDF > 4 pages**: OCR stops at 4; coverage drops; score may be withheld.
- **Model unavailable**: report marked `partial` with the missing checks and redone on the next request; finished checks come from the cache (Round 13).
- **Two tabs editing**: optimistic check on `base` revision → 409.
- **Export font lacks glyphs**: round trip fails → user told to choose DOCX or configure a font.
- **Queue full** (30 live résumé jobs): 429.
- **Non-loopback model URL**: résumé inference refused.

## K. Performance analysis

Measured: {{fact:resume_time}} with the 27B {M}; repeat scoring identical (repeatable decoding) {M}. Résumé jobs can still hold the background model while an interview plan waits — left unchanged by decision (Round 13), mitigated by the AMD background priority (résumé calls are queued after other background work).

## L. Testing and verification

`test_resume_workspace.py` (versions, provenance, 409, partial reports, exports), `test_gap_b20_resume.py`, `test_document_text.py`, `test_domain_resume_text.py`; benchmark `bench_resume_scorer.py` with results in `evaluation/resume/results/`: `bench-20261201-091732-nomodel.json`, `bench-20261201-100200-nomodel.json`, `bench-20261201-100202-nomodel-flex.json` (the flexible-heading variant), `bench-20261201-101819-nomodel.json` (rules only, 77 résumés) and `bench-20261201-101011-flex.json`, `bench-20261201-102628.json` (with the 27B, 8 résumés).

## M. Improvements and production considerations

{PROP} Stricter model review prompt for "related but not equivalent" evidence; precision/recall of requirement matching against hand labels; a shared document reader for candidate upload and the Resume Scorer (they still differ, Round 13 decision).

## N. Common misconceptions

::: myth
**"A keyword hit is evidence."** "Never used Kubernetes" contains the keyword.
:::

::: myth
**"Always show a score."** A score computed on 40 % of the rubric misleads; Alan withholds it.
:::

## O. Key takeaways

::: takeaway
1. Bound every input: bytes, pages, characters, OCR pages.
2. Heading rules (capitals/colon/Title-Case keyword, no role nouns) made 77 of 77 résumés scorable.
3. Scores are coverage-weighted and withheld below 65 % coverage or without critical checks.
4. Matching = skills minus negations, any-of alternatives, terms, light stems, model review of unclear rows.
5. Evidence ids are assigned and verified in code; model output is cached by content digest.
6. Every version records line provenance; exports must survive a text round trip.
:::

## P. Interview preparation

::: interview
**Q. Build a requirement matcher that handles negation and alternatives.** [[q:Q38]] (coding).

**Q. BM25 or embeddings for résumé search at scale?** [[q:Q39]].
:::

## Q. Practical laboratory

::: lab Lab 17 — test the matcher's edge cases
1. In Python (from `backend`): `from alan.services.resume.assessment import positive_skills, skills_any_of, SKILL_PATTERNS`.
2. `positive_skills("Never used Kubernetes, but deployed Docker daily")` → expect `{"Docker"}` only.
3. `skills_any_of("Python, Java or Go", {"Python", "Java", "Go"})` → `True`; `skills_any_of("Python and SQL", {"Python", "SQL"})` → `False`.
4. Troubleshooting: skill names must match catalogue keys exactly (see `SKILLS`).
:::
