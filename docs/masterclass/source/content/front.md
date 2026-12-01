# How to use this book {#how-to-use}

This book teaches software engineering, distributed systems, applied AI and infrastructure engineering through one real system: **Alan**, a local AI interviewer. Every chapter starts from first principles, then shows exactly how the repository applies the idea — with real file paths and symbols, code excerpts copied from the repository at build time, and measured results from the project's own logs.

## What the labels mean

| Label | Meaning |
|---|---|
| {impl} | The repository implements this. A file path or symbol is given. |
| {theory} | Background theory. Alan does not implement it itself (for example, how a transformer works inside the model server). |
| {alt} | A design Alan does not use, shown for comparison. |
| {M} | Measured on this project's hardware or data; the source (usually a round of `log.md`) is named. |
| {S} | Simulated or replayed (for example, recorded answers run through real code). |
| {E} | A calculation under stated assumptions — an estimate, not a measurement. |
| {I} | Made-up numbers that explain a mechanism. |
| {H} | An earlier measurement that later changes superseded. |
| {INF} | An engineering inference: the original rationale is not recorded, so this is our reasoning. |
| {PROP} | A proposed improvement. Not implemented. |
| {C} | A value read from the code (a default or constant) or the recorded hardware/model set-up. Not a measurement. |

Boxes marked **ACTUAL REPOSITORY CODE** are excerpts read from the repository files when the PDF was built; the build fails a check if the excerpt no longer contains the expected text. Boxes marked **Illustrative code** are written for teaching.

## Chapter structure

Every major chapter has the same seventeen sections, so you always know where to look: **A** objectives · **B** prerequisites · **C** first principles · **D** diagrams · **E** mathematics with a worked example · **F** algorithms and complexity · **G** the actual implementation · **H** an end-to-end example · **I** design rationale and alternatives · **J** failures and edge cases · **K** performance · **L** testing · **M** improvements · **N** misconceptions · **O** takeaways · **P** interview preparation · **Q** a practical lab. Where a section is thin for a topic, it says why.

## Study paths

| Goal | Read | Time |
|---|---|---|
| **Foundation** (new to backend systems) | 1, 2, 3, 4, 6, 15, then the cheat sheet | 2–3 days |
| **AI engineer** | 1, 7, 8, 9, 10, 11, 18 | 2 days |
| **Senior backend interview** | 3, 4, 5, 6, 13, 19, 20 + handbook backend, database, concurrency, security questions | 2 days |
| **Staff / principal interview** | 1, 5, 8, 10, 14, 18, 20 + handbook Staff and Principal questions | 2 days |
| **Speech and real-time** | 15, 16, 6, 18 | 1 day |
| **Last evening before an interview** | Revision chapter summaries, flashcards, cheat sheet | 2 hours |

## Where the numbers come from

The repository is not a Git repository, so there is no commit to cite. The cover gives a **snapshot ID**: a SHA-256 prefix over every inventoried source file. All measurements come from `log.md` (Rounds 1–13, 29 Nov – 1 Dec 2026), `evaluation/*/results`, the evaluation reports and the README. They were taken on one Windows PC with an AMD Radeon RX 9070 XT (live model) and a Radeon AI PRO R9700 (background model and voice), mostly with **synthetic candidates**. No result in this book comes from real candidates. Repository data folders (`data/`) were not read, and no candidate or user data appears here.

## Companion documents

- **FAANG-Style Interview Handbook** — 56 question-specific answers in a 19-part format, cross-linked from section P of each chapter (labels such as [[q:Q42]] open it).
- **Engineering Reference** — module, route, table, setting and call-type tables generated from the code.
- **Engineering Cheat Sheet** — formulas, constants and algorithms on a few pages.
- **Architecture Diagrams** — every figure in one place.
- **Repository Coverage Matrix** (`.xlsx`) and **Documentation Quality Report** — what is covered, and what is not.
