---
id: sandbox
num: 13
part: "Interview engines"
title: "Running untrusted code: the sandbox, visible and hidden tests, and technical scoring"
labels: "{impl} Docker and local runners with layered limits, function-style harness, output comparison modes, visible/hidden/large tests with pinned versions, deterministic score caps, hint penalties, weighted scores, bar table and downgrades, evidence quotes verified in code."
summary: "Candidate code runs in a Docker container with no network, a read-only root, 256 MB memory, one CPU and 64 processes, through a harness that prints one JSON line per test and never sees expected outputs. Model ratings per rubric dimension are then capped by deterministic rules (hidden-test pass rate, never tested, complexity never stated, hints) and combined by weights into a level-specific hire decision."
---

## A. Learning objectives

::: objectives
- Explain the threat model of executing a stranger's code and each isolation layer that answers it.
- Describe the harness protocol and why comparison happens outside the container.
- Choose an output-comparison mode for a problem (exact, unordered, nested, float, any-of).
- Compute a section's final score from model ratings, caps and penalties, and the hire level from the bar table.
- Explain why model-written evidence quotes are verified in code.
:::

## B. Prerequisite knowledge

Processes, containers and resource limits (a *cgroup* limits CPU, memory and process counts; a *namespace* isolates network and filesystem views). [[ch:tech-engine]] for sections and hints.

## C. First-principles explanation

**Threat model.** Candidate code is untrusted input that you *execute*. It may (accidentally or deliberately) loop forever, allocate all memory, fork-bomb, fill the disk, read files, reach the network (exfiltrate data, attack internal services) or try to escalate privileges. Each must be blocked by a mechanism that does not depend on the code's cooperation.

**Layers.** Docker gives namespaces and cgroups: `--network none` removes network interfaces; `--read-only` plus a 16 MB `tmpfs` stops disk filling and tampering; `--memory 256m`, `--cpus 1`, `--pids-limit 64` cap resources; `--security-opt no-new-privileges` blocks setuid escalation; `--pull=never` prevents pulling an unexpected image; a wall-clock timeout plus `docker rm -f` kills runaways. The code directory is mounted read-only. The local runner (development) uses a scrubbed environment and POSIX rlimits (CPU seconds, 1 MB file size, 64 open files, 512 MB address space on Linux) and, on macOS only, `sandbox-exec` with network denied; Round 7 made Alan refuse the local runner outside macOS unless `ALAN_TECH_ALLOW_UNJAILED` is set, because rlimits alone are not isolation.

**Harness protocol.** Problems are function-style: the candidate writes a function (or `Solution` method) named in the problem's signature. A fixed harness calls it once per test with JSON arguments and prints one JSON line per case. Consequences: (1) a timeout still reports every case that finished; (2) expected outputs never enter the container, so the candidate cannot read and return them; (3) the same protocol works for Python and JavaScript.

**Visible vs hidden tests.** Visible tests support the candidate during the interview (and their use is evidence of testing behaviour). Hidden tests — including trap cases and large inputs — run after the interview in the scoring job. Round 2 added four trap cases to the balanced-brackets problem after a count-only solution passed 7 of 10 hidden tests {M}.

**From ratings to decisions.** M5-tech rates each rubric dimension 1–5 with evidence. Deterministic rules then *cap* ratings that contradict observable facts: low hidden pass rate caps coding; failing large inputs caps problem solving and complexity; never stating complexity caps complexity at 2; never testing caps verification at 2; hints subtract penalties; a reveal caps problem solving at 2. Weighted dimension scores give a section score; minutes-weighted section scores (warm-up × 0.4) give the overall score; the level's bar table gives the hire level; downgrades apply last ([[fig:chart_hire_bar]]).

**Verifying quotes.** A model can invent evidence. `_is_excerpt` checks that each quoted excerpt (with "…" gaps allowed) occurs in order in the source transcript after case folding and quote normalisation; unverifiable quotes are not shown as evidence.

## D. Visual explanation

::: fig sandbox_layers

::: fig harness_flow

::: fig chart_hire_bar

## E. Mathematical foundations

::: eq weighted
section score = Σ<sub>d</sub> w<sub>d</sub>·s<sub>d</sub> / Σ<sub>d</sub> w<sub>d</sub>;  overall = Σ<sub>k</sub> m<sub>k</sub>·μ<sub>k</sub>·score<sub>k</sub> / Σ<sub>k</sub> m<sub>k</sub>·μ<sub>k</sub>
:::

w<sub>d</sub> = dimension weights (coding: problem solving 0.35, coding 0.25, verification 0.15, complexity 0.10, communication 0.15); m<sub>k</sub> = section minutes; μ<sub>k</sub> = 0.4 for a warm-up, else 1.

::: example Worked example: an L5 coding section
Model ratings: problem solving 4.0, coding 4.0, verification 3.5, complexity 4.0, communication 4.0. Facts: hidden pass rate 0.80 (< 0.9 → coding capped at 3.0); one level-2 hint (−0.25 on problem solving); complexity stated; visible runs 3.
Final (from running `adjust_section` on these inputs): PS 3.8 (4.0 − 0.25 = 3.75, and `_clamp` rounds to one decimal, half to even → 3.8), coding 3.0, verification 3.5, complexity 4.0, communication 4.0. Rule trace: `hidden_tests_below_90pct` 4.0 → 3.0; `hint_penalty` 4.0 → 3.8.
Section score = 0.35·3.8 + 0.25·3.0 + 0.15·3.5 + 0.10·4.0 + 0.15·4.0 = 1.33 + 0.75 + 0.525 + 0.4 + 0.6 = 3.605 → reported 3.6.
With a 10-minute warm-up scoring 4.2 on every dimension and this 35-minute section: overall = (10·0.4·4.2 + 35·3.6)/(4 + 35) = (16.8 + 126)/39 = 3.66.
L5 bar: 3.66 ≥ 3.2 and < 3.7 → **lean no hire** (the repository function returns exactly this). Downgrade checks: coding 3.0 is not < 3 → no downgrade.
Interpretation: the hidden-test cap alone moved this candidate below "hire" — with coding left at 4.0 the same function returns **hire**. Limitation: weights are design choices, not fitted to outcomes.
:::

## F. Algorithms and data structures

**Output comparison** (`outputs_match`): normalise tuples to lists and dict keys to strings, then compare by mode — `exact`; `unordered` (sort both lists by canonical JSON, O(n log n)); `unordered_nested` (sort inner lists then outer — for problems like "all subsets"); `float` (`isclose` with 10<sup>−6</sup> relative and absolute tolerance); `any_of` (expected is a list of acceptable answers).

**Excerpt verification** (`_is_excerpt`): split the quote on "..." or "…", then find each part in the source *after* the previous match: O(|quote| · |source|) worst case with `str.find`, linear in practice.

**Caps** (`adjust_section`): ordered rules, each recorded as `{rule, dimension, from, to}` so the report explains every change.

## G. Actual repository implementation

::: excerpt backend/alan/tech/sandbox.py | 344-357 | --network

::: excerpt backend/alan/tech/scoring.py | 97-122 | hidden_tests_below_

| Concern | Symbol |
|---|---|
| Runners | [[src:backend/alan/tech/sandbox.py#outputs_match]], `_execute`, `_limits`, `_unjailed`, `readiness` |
| Visible runs | [[src:backend/alan/tech/workspace.py#MIN_RUN_GAP_S]], `run_visible` |
| Scoring | [[src:backend/alan/tech/scoring.py#adjust_section]], `weighted_score`, `decide_hire_level`, `_is_excerpt`, `TechScoringPipeline` |
| Constants | [[src:backend/alan/tech/constants.py#BAR_TABLE]], `HIDDEN_TEST_CAPS`, `DIMENSION_WEIGHTS`, `CORE_DIMENSIONS`, `DEFAULT_HINT_PENALTY`, `REVEAL_PROBLEM_SOLVING_CAP` |
| Settings | [[src:backend/alan/tech/config.py]] `ALAN_TECH_SANDBOX`, `ALAN_TECH_RUN_TIMEOUT_S` (6 s), `ALAN_TECH_HIDDEN_TIMEOUT_S` (12 s), `ALAN_TECH_MAX_CODE_BYTES` (60,000) |
| Reviewer view | [[src:backend/alan/tech/review.py]], [[src:frontend/src/admin/AlanReviewer/TechReviewTab.tsx]] (code replay, runs, hints) |

Hire level → recommended action: strong hire and hire → proceed; lean hire, lean no hire and no hire → recruiter review (`HIRE_LEVEL_ACTION`). Adjusted scores live in `alan_tech_scores` and the locked recommendation in `alan_tech_decisions` (architecture.md).

## H. End-to-end worked example

A candidate solves "valid brackets" by counting opening and closing characters.

1. Visible tests (3 cases, all balanced/unbalanced counts) pass: 3/3.
2. Hidden tests after the interview include trap cases such as `")("` and `"([)]"` (Round 2): a count-only solution fails them → pass rate below 0.9 → coding capped at 3.0; if below 0.5 → 2.0.
3. M5-tech had rated coding 4 based on the transcript; the cap records `hidden_tests_below_90pct: 4.0 → 3.0`.
4. The report shows the failing hidden categories (not the inputs) and the rule trace.

## I. Architecture and design rationale

::: tcap sbx_alts | Isolation options for candidate code
| Option | Isolation strength | Start-up cost | Ops | Alan |
|---|---|---|---|---|
| Subprocess + rlimits {impl} | weak (same kernel, same user, file access) | ms | none | local only (macOS sandbox-exec) |
| Docker with flags {impl} | medium-strong (namespaces, cgroups) | ~0.5–5 s (cold on Windows > 5 s, `readiness` comment) | Docker | default off macOS |
| gVisor / Firecracker microVM {alt} | strong (separate kernel boundary) | 100 ms–1 s | more ops | not used |
| Remote judge service {alt} | strong (separate machine) | network | service | not used |

{INF} Docker is the sweet spot for a single interviewer machine: no new infrastructure beyond Docker Desktop, strong enough limits for accidental damage and typical attacks.

## J. Failure scenarios and edge cases

| Scenario | Behaviour |
|---|---|
| Infinite loop | wall-clock timeout; container force-removed; finished cases still reported; `error_kind: timeout` |
| Syntax error | `compile_error` with the first lines of the traceback |
| Prints extra output | harness lines are JSON; non-JSON noise does not count as results |
| Docker not running | `readiness` reports it on Health; runs fail with `sandbox_error` |
| Image missing | `--pull=never` fails fast rather than downloading |
| Concurrency | no global cap on containers (architecture.md); per-session 1.5 s gap only |

## K. Performance analysis

Cold Docker starts on Windows "can take over 5 s" (`readiness` comment), which is why visible-run timeouts are 6 s and readiness uses 20 s. No container start-latency distribution was measured in the logs. Large-input hidden tests double as a complexity check (`large_inputs_failed` caps).

## L. Testing and verification

`test_role_coding_bank.py` and `test_topic_coding_bank.py` run every reference solution (Python and JavaScript) through the Docker sandbox; `test_tech_units.py` covers `adjust_section`, `weighted_score`, `decide_hire_level`, `outputs_match`; `test_tech_e2e.py` drives a whole technical interview. These need Docker and are the tests that failed in the 29 Nov baseline before Docker was available.

## M. Improvements and production considerations

{PROP} A global semaphore on running containers; a warm pool of containers to hide cold starts; seccomp profile tightening; a microVM runner for shared deployments; per-problem large-input timing calibrated by the reference solution.

## N. Common misconceptions

::: myth
**"Docker is a security boundary equal to a VM."** Containers share the host kernel; a kernel exploit escapes. The flags reduce, not remove, the risk.
:::

::: myth
**"Passing visible tests means correct."** Trap and large hidden tests exist precisely because visible tests are weak.
:::

## O. Key takeaways

::: takeaway
1. Untrusted code: no network, read-only root, memory/CPU/PID limits, no privilege escalation, timeout + force remove.
2. Harness prints one JSON line per case; expected outputs never enter the container.
3. Comparison modes: exact, unordered, unordered_nested, float, any_of.
4. Model ratings are capped by observable facts; every cap is recorded.
5. Hire level = bar table at the target level, then downgrades.
6. Model-quoted evidence is verified against the transcript.
:::

## P. Interview preparation

::: interview
**Q. Design a secure code-execution service for an interview platform.** [[q:Q32]].

**Q. Compute this candidate's hire level from these ratings.** [[q:Q33]].
:::

## Q. Practical laboratory

::: lab Lab 13 — break your own sandbox (safely)
1. Start Docker; from `backend`, open Python and run `from alan.tech.sandbox import Sandbox; sb = Sandbox()`.
2. Run a problem whose solution is `while True: pass` → expect `error_kind == "timeout"` after ~6 s.
3. Run code that calls `urllib.request.urlopen("http://example.com")` → expect a runtime error (no network).
4. Run code that writes 50 MB to `/tmp` → expect a write error (16 MB tmpfs).
5. Troubleshooting: if Docker images are missing, run `docker pull python:3.12-alpine` and `docker pull node:20-alpine` (the defaults in `tech/config.py`).
:::
