# Formulas

::: eq cs-little
L = λ · W   (Little's Law)
:::

::: eq cs-mm1
ρ = λS;  W<sub>q</sub> = ρ/(1−ρ)·S (M/M/1);  W<sub>q</sub> = ρS / (2(1−ρ)) (M/D/1)
:::

::: eq cs-btree
B-tree height = ⌈log<sub>f</sub> N⌉
:::

::: eq cs-backoff
job delay = b·2<sup>n−1</sup>;  LLM retry = 0.2·2<sup>n</sup> s + U(0, 0.1) s
:::

::: eq cs-attn
Attention = softmax(QK<sup>T</sup>/√d<sub>k</sub> + M)·V;  prefill O(n²d), decode O(nd)/token
:::

::: eq cs-kv
KV bytes/token = 2·L·H<sub>kv</sub>·d<sub>k</sub>·b   (Qwen3-8B FP16: 144 KiB)
:::

::: eq cs-dec
weights ≈ P·bits/8;  decode tok/s ≤ bandwidth / weight bytes
:::

::: eq cs-spec
E[tokens/pass] = (1 − α<sup>k+1</sup>)/(1 − α)
:::

::: eq cs-pcm
PCM bit rate = f<sub>s</sub>·b·channels  (16 kHz·16 bit mono = 256 kbit/s)
:::

::: eq cs-rtf
RTF = generation time / audio time;  first audio ≈ RTF·d<sub>first piece</sub>
:::

::: eq cs-metrics
MAE = mean|ŷ−y|;  ρ<sub>S</sub> = 1 − 6Σd²/(n(n²−1));  κ = (p<sub>o</sub>−p<sub>e</sub>)/(1−p<sub>e</sub>);  F1 = 2PR/(P+R)
:::

::: eq cs-bm25
BM25 = Σ IDF(t)·f(k<sub>1</sub>+1)/(f + k<sub>1</sub>(1−b+b|d|/avgdl));  cos(a,b) = a·b/(‖a‖‖b‖)
:::

::: eq cs-ans
answer score = min(base{2,3,4; +1 if complete & verified}, caps{none ≤2, general ≤3, partly ≤3, contradiction ≤2}); wrong 1, flawed 2
:::

::: eq cs-blend
final = 0.4·live + 0.6·background;  bank pass ⇔ mean ≥ 3.3 (borderline < 3.6)
:::

::: eq cs-tech
section = Σw<sub>d</sub>s<sub>d</sub>;  overall = Σ m·μ·section / Σ m·μ (warm-up μ = 0.4)
:::

::: eq cs-stuck
stuck = minutes since progress + 0.5·min(3, failing streak) + 1[observer] + 0.5[no approach]
:::

::: eq cs-cov
résumé score = round(20·Σr<sub>i</sub>w<sub>i</sub>/Σw<sub>i</sub>) if coverage ≥ 0.65
:::

::: eq cs-avail
availability = MTBF/(MTBF+MTTR);  error budget = (1 − SLO)·events
:::

# Measured numbers to remember

| What | Value |
|---|---|
| Tests | {{fact:tests_pass}} |
| Live judge after speculative decoding | {{fact:spec_judge}} |
| Server time per turn | {{fact:spec_turn}} |
| Decode speed-ups | {{fact:spec_8b}}; {{fact:spec_27b}} |
| Grader replay (run 2) | {{fact:ds_grader_r2}} |
| Held-out fold 4 | {{fact:ds_fold4}} |
| Context (halo) effect | {{fact:halo_context}} |
| Blend effect | {{fact:combine_bias}} |
| First sound (endpointing) | {{fact:eot_first_sound}} |
| Cloned voice first sound | {{fact:voice_first_audio}} |
| Résumé headings fix | {{fact:resume_headings}} |
| Résumé own-job ranking | {{fact:resume_match_rules}} |

# Architecture in one table

| Layer | What | Key file |
|---|---|---|
| Browser | room (VAD, end-of-turn, Web Audio), editor, admin pages | `frontend/src/pages/interview/Room.tsx` |
| API | 10 routers, DTOs, auth, error envelope | `backend/alan/main.py`, `api/*` |
| Services | sessions, orchestrator, reviewer, resume | `services/alan/*`, `services/resume/*` |
| Engines | brain (general/domain), TechBrain | `services/alan/brain/*`, `tech/*` |
| LLM client | tiers, budgets, breakers, gates, lanes | `brain/brain_llm_client.py` |
| Jobs | DB rows, CAS claim, backoff, recovery | `queues.py`, `locks.py` |
| Storage | SQLite WAL, media files, plan cache | `db.py`, `models/*` |
| External processes | GPU gateway :18090, voice :18095, Docker | `amd_runtime.py`, `voice/server.py`, `tech/sandbox.py` |

# Algorithms at a glance

| Algorithm | Where | Complexity |
|---|---|---|
| CAS job claim | `queues.claim_next` | O(log N + k) |
| Lease lock with expiry takeover | `locks.held` | O(1) per try, 50 ms polling |
| Shingle containment | `conversation_guard.answer_overlap` | O(n) |
| Interval gaps/overlaps | `chronology_engine_service` | O(n log n) |
| Truncated-JSON repair | `json_repair.repair_truncated_json` | O(n²) worst |
| Lexicographic problem ranking | `problem_bank.choose_from_pool` | O(P log P) |
| Context doubling | `fit_num_ctx` | O(log(ceiling/base)) |
| Max-severity verdict | `m5_tiered_rules.max_severity` | O(k) |
| Negation-scoped skill match | `assessment.positive_skills` | O(S·L) |
| Light stemming | `assessment.stem` | O(suffixes) |
| Gapless audio scheduling | `tts.ts playPcm` | O(1)/chunk |
| Spearman with ties | `build_excel.spearman` | O(n log n) |

# Common mistakes

| Mistake | Correct idea |
|---|---|
| `async def` with blocking calls | `def` handlers on the thread pool |
| Check in one transaction, act in another | CAS, versions, locks or constraints |
| Trusting a lease alone | fencing tokens for slow holders |
| "Exactly-once" queues | at-least-once + idempotent processors |
| Model label as the decision | parts → code decides |
| Tuning on the test set | folds 1–3, verify fold 4 |
| One timeout for all calls | per-call-type budgets |
| Waiting longer to avoid cut-offs | word-aware waits + continuation |
| Storing partial artefacts | abort; store only complete |
| Keyword = evidence | negation scope, alternatives, context |
