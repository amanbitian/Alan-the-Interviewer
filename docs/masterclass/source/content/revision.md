# Revision: concept map and self-assessment {#rev-map}

## How the ideas connect

| If you understand… | …you can explain | Chapters |
|---|---|---|
| ACID + compare-and-set | the durable job queue, lease locks, idempotent answers | 4 → 5 → 3 |
| Finite-state machines + snapshots | session lifecycle, answer continuation, coding phases | 6 → 12 |
| Bandwidth-bound decode | why speculative decoding and quantization matter, why the live lane limits concurrency | 7 → 8 → 18 |
| "Model proposes, code decides" | M4 parts → score, M5 tiers → verdict, hint policy, résumé evidence ids, prompt-injection defence | 9 → 14 → 12 → 17 → 19 |
| Held-out evaluation + baselines | the 0.4/0.6 blend, the 3.3 bar, rejected changes | 10 → 11 |
| Queueing (Little's Law, M/M/1) | job priority, the live-priority gate, capacity limits | 5 → 8 → 18 |
| Streaming + scheduling | end-of-turn, instant acknowledgement, sentence-first TTS, Web Audio | 15 → 16 |
| Defence in depth | sandbox flags, signed URLs, bind guard, fallbacks | 13 → 19 → 20 |

## Self-assessment (answer, then check the chapter)

**Foundational**

1. Name the three interview engines and the configuration that selects each. (Ch. 1)
2. What does `expire_on_commit=False` change, and what is its risk? (Ch. 4)
3. Why does the job claim need `AND status='waiting'` in the UPDATE? (Ch. 5)
4. Compute the PCM data rate of 16 kHz, 16-bit mono audio. (Ch. 15)
5. What are the three end-of-turn waits and when does each apply? (Ch. 15)

**Intermediate**

6. Compute the score of an answer with parts: relevant, general, complete, sound, verification yes. (Ch. 9 — answer: 3, the specificity cap)
7. A bank interview has scores 4.0, 3.0, 3.5, unanswered. Pass? (Ch. 11 — mean 2.875: fail)
8. Why is the résumé score sometimes withheld? (Ch. 17)
9. What does the claim token protect, and what does it not? (Ch. 5)
10. How many KV-cache bytes per token does Qwen3-8B need in FP16? (Ch. 7 — 144 KiB)

**Senior and above**

11. Derive the decode ceiling of the live lane and compare with the measurement. (Ch. 7)
12. Explain the halo effect measured in Round 6b and how the blend corrects it. (Ch. 10)
13. Where does one live GPU saturate under an M/M/1 model, and why does measurement differ? (Ch. 18)
14. Which failures does Alan handle fail-open and which fail-closed, and why? (Ch. 14, 20)
15. List three security gaps that block a multi-tenant deployment. (Ch. 19)

## Common engineering mistakes this codebase avoided (or fixed)

| Mistake | Where it appeared | Fix |
|---|---|---|
| Check-then-act across transactions | duplicate answers | natural key + lease lock (Round 6d) |
| Trusting a model's label | vague answers scored as good | parts decided in code (Rounds 4–5) |
| Tuning on the test set | judge weights, "implication" part | folds 1–3 vs fold 4; revert (Round 6e) |
| Rounding before combining | +0.4 weak-candidate bias | weighted, unrounded blend (Round 6d) |
| One timeout for all calls | healthy M5 calls timed out | per-call-type budgets |
| Background work before binding the port | a second process claimed jobs | start only when serving (Round 7) |
| Storing a partial artefact | cut-off TTS clip | abort the stream (Round 13) |
| A single silence threshold | interruptions or slow replies | word-aware waits + continuation (Round 8) |

## Troubleshooting guide

| Symptom | First checks |
|---|---|
| Interview never starts ("preparing") | `/api/local/jobs` for the claim-extraction job; background lane on Health |
| Alan interrupts candidates | browser transcript on/off; `ALAN_END_*`; continuation audit events |
| Long silences before Alan speaks | `alan_llm_calls.queueMs` vs `latencyMs`; voice server health |
| Coding run fails for everyone | Docker running? images pulled? `readiness` on Health |
| Verdict looks wrong | Scorecard tab `finalTrigger`; rule trace; per-question scores |
| Résumé score missing | coverage in the report; model reachable on loopback; partial flag |

## Recommended reading

- Kleppmann, *Designing Data-Intensive Applications* (O'Reilly, 2017) — transactions, replication, queues (Ch. 4–5).
- Gray & Reuter, *Transaction Processing: Concepts and Techniques* (1992) — locking, recovery.
- Kleppmann, "How to do distributed locking" (2016 blog post) — leases and fencing tokens (Ch. 5).
- Vaswani et al., "Attention Is All You Need" (NeurIPS 2017) — transformers (Ch. 7).
- Ainslie et al., "GQA" (2023); Su et al., "RoFormer / RoPE" (2021) — attention variants and positions.
- Leviathan, Kalman & Matias, "Fast Inference from Transformers via Speculative Decoding" (ICML 2023).
- Dettmers et al. on quantization; the llama.cpp GGUF documentation for K-quants.
- Radford et al., "Robust Speech Recognition via Large-Scale Weak Supervision" (Whisper, 2022).
- Robertson & Zaragoza, "The Probabilistic Relevance Framework: BM25 and Beyond" (2009).
- Beyer et al., *Site Reliability Engineering* (Google/O'Reilly, 2016) — SLIs, SLOs, error budgets (Ch. 20).
- Harchol-Balter, *Performance Modeling and Design of Computer Systems* (2013) — queueing (Ch. 18).
- OWASP Top 10 for LLM Applications — prompt injection (Ch. 19).
- Cohen, "A Coefficient of Agreement for Nominal Scales" (1960) — κ (Ch. 10).
