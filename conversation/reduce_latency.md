# Reducing latency in local Alan

**Audience:** engineers working on the local Python Alan.
**Goal:** cut the live-turn pause (candidate stops speaking → Alan's voice starts) from **~22 s
average today** to **≤ 1.5 s p50 / ≤ 3 s p95**, without changing what Alan decides.

Every number in §1 was **measured from this machine's own LLM call log** (`alan_llm_calls`, raw
Ollama timings). Numbers from outside sources are labelled as reported. Everything else is a
hypothesis to test in §5.

---

## Contents

1. [Where the time goes today (measured)](#1-where-the-time-goes-today-measured)
2. [The latency model](#2-the-latency-model)
3. [Every lever, ranked](#3-every-lever-ranked)
4. [Local LLM options: engines, models and decoding tricks](#4-local-llm-options-engines-models-and-decoding-tricks)
5. [Experiments](#5-experiments)
6. [Benchmark harness](#6-benchmark-harness)
7. [Recommended setups per hardware](#7-recommended-setups-per-hardware)
8. [Code changes needed](#8-code-changes-needed)
9. [Expected results](#9-expected-results)
10. [Sources](#10-sources)

---

## 1. Where the time goes today (measured)

**Setup:** Apple M4 (base chip), 16 GB, Ollama, `qwen2.5:7b-instruct` (4-bit), context 16k.
**Data:** 29 M4 calls and 18 other calls, read from `alan_llm_calls.response` (Ollama's
`load_duration`, `prompt_eval_*` and `eval_*` fields).

### 1.1 Average per call type

| Call | Calls | Prompt tokens | Prefill (reading the prompt) | Output tokens | Decode (writing) | Decode speed | **Total** |
|---|---|---|---|---|---|---|---|
| **m4_evaluator_fast** (live turn) | 29 | 4,047 | **13.6 s** | 125 | **7.0 s** | 18 tok/s | **21.6 s** |
| dynamic_followup (live turn) | 1 | 1,500 | 9.7 s | 15 | 0.6 s | 23 tok/s | 10.5 s |
| m1_plan (before the interview) | 3 | 4,941 | 18.5 s | 1,342 | 69.1 s | 19 tok/s | 90 s |
| m5_scorer (after) | 3 | 5,103 | 36.2 s | 918 | 55.7 s | 17 tok/s | 92 s |
| m5_scorer_summary (after) | 3 | 3,412 | 23.0 s | 836 | 50.3 s | 17 tok/s | 73 s |
| evidence_extractor (after) | 3 | 2,617 | 17.3 s | 588 | 34.4 s | 17 tok/s | 53 s |

**Cold prefill speed** (no cached prefix) is about **145–155 tokens/s** on this machine. Decode runs
at about **17–19 tokens/s**.

### 1.2 The key finding: prefix cache hits vs misses

Prefill time per M4 call, in order:

```
22.4  3.1  3.3  4.0  3.2  4.1  4.1  3.5  3.4  3.0  3.2  3.1  1.5  2.7
23.5 27.1  4.5 29.1  4.5 28.8 28.6 28.1 23.1 31.3  6.0 30.3  4.3 31.4 29.3   (seconds)
```

- **Hit (~3–4 s):** Ollama (llama.cpp underneath) reused the cached computation of the unchanged
  system prompt (~3.3k of ~4k tokens) and only had to read the ~600 changed tokens.
- **Miss (~23–31 s):** something else used the model in between and **evicted the cache**, so all
  ~4k tokens were read again at ~150 tokens/s.
- In the second half of the runs the **simulated candidate used the same model** between turns, so
  the cache missed almost every time. In real use, **background scoring of another session** has
  the same effect.

**So the first lever is free: make the M4 prefix cache always hit.** That alone turns ~22 s into
~10–11 s on this laptop. The rest of the gap is decode (7 s), the remaining prefill (3–4 s) and
the hardware.

### 1.3 Today's turn, broken down

| Stage | Cache miss | Cache hit |
|---|---|---|
| Wait for silence (turn detection) | 0.5–8 s (`patient` profile) | same |
| Upload + server work | < 0.2 s | < 0.2 s |
| Model load (when evicted from memory) | 0–2.4 s | 0 |
| **Prefill** | **23–31 s** | **3–4 s** |
| **Decode** (125 tokens) | **~7 s** | **~7 s** |
| Text-to-speech start (browser) | ~0.1 s | ~0.1 s |
| **Total after silence detection** | **~30–40 s** | **~10–11 s** |

---

## 2. The latency model

```
turn_latency = end_of_turn_wait
             + model_load            (0 if kept loaded)
             + prefill_tokens_uncached / prefill_speed
             + output_tokens_until_first_spoken_word / decode_speed      ← if streaming
             + tts_first_audio
```

What each term depends on:

| Term | Depends on | Ways to reduce it |
|---|---|---|
| End-of-turn wait | Turn-detection policy | Start the model early on the "eager" end-of-speech signal; better voice-activity detection |
| Model load | Keep-alive, memory pressure | `OLLAMA_KEEP_ALIVE=-1`, warm-up, don't run two big models on 16 GB |
| Uncached prefill tokens | Prompt length, **cache hit rate**, prompt layout | Prefix caching with dedicated slots, shorter prompts, stable content first |
| Prefill speed | Compute (GPU cores), engine, attention kernel | Better engine/kernels (MLX, flash attention), smaller or MoE model, faster hardware |
| Tokens before the first spoken word | Output field order, streaming | Stream and speak the `ack` field as soon as it's complete |
| Decode speed | **Memory bandwidth** ÷ bytes read per token | MoE (fewer active weights), lower-bit quantization, MTP / speculative decoding, faster memory |
| TTS first audio | TTS engine, streaming | Streaming TTS, pre-synthesised lines |

**Rules of thumb:**
- **Prefill is compute-bound**: more GPU cores and better kernels help.
- **Decode is memory-bandwidth-bound**: every output token reads all *active* weights once, so
  fewer active bytes means faster decode. That's why MoE models, 4-bit quantization and speculative
  decoding (several tokens per weight read) help decode.
- The base M4 has ~120 GB/s of memory bandwidth and a 10-core GPU. An M4 Pro/Max or an NVIDIA GPU is
  several times faster at both.

---

## 3. Every lever, ranked

Gain is for the live turn on the current Mac unless stated. Effort: S (hours), M (days), L (week+).

### 3.1 Free or near-free (do first)

| # | Lever | How | Expected gain | Effort | Changes Alan's decisions? |
|---|---|---|---|---|---|
| L1 | **Protect the M4 prefix cache** | Give M4 its own slot/model instance (`OLLAMA_NUM_PARALLEL` ≥ 2 so slots aren't shared; or a **separate Ollama instance/port** just for live calls); never run background calls on the live instance during an interview | **~22 s → ~11 s** (all calls hit) | S | No |
| L2 | **Keep models loaded** | `OLLAMA_KEEP_ALIVE=-1`; warm-up call at session start (prefills the M4 system prompt) | Removes 1–2.4 s loads and the first-turn miss | S | No |
| L3 | **Hold background work during live interviews** | Priority gate in `BrainLlmClient` (roadmap B12): M0/M1/M5/evidence/CX wait while a session is in progress | Keeps L1 hits at 100% | S | No |
| L4 | **Flash attention + quantized KV cache** | `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0` | Faster long-prompt prefill, less memory (more room for slots) | S | No (q8 KV quality loss is usually negligible; verify in E2) |
| L5 | **Smaller context for M4** | `num_ctx` 8k for live calls (prompt ~4.3k), 16–32k for M1/M5 | Less memory, slightly faster attention | S | No |
| L6 | **Thinking off on live calls** (Qwen 3.x / Gemma 4) | Per-call `think` flag (roadmap B2) | Avoids tens of seconds of hidden reasoning | S | No |

### 3.2 Application pipeline

| # | Lever | How | Expected gain | Effort | Changes decisions? |
|---|---|---|---|---|---|
| L7 | **Stream M4 and speak the acknowledgement early** | Ollama `stream: true`; incremental JSON scan; when the `ack` string closes, send it to the browser (server-sent events) and start TTS while the rest generates | The ack is the 3rd field (~30–40 tokens in): **~5 s less** at 18 tok/s; ~1 s on fast hardware | M | No (same output, earlier audio) |
| L8 | **Start M4 at the early end-of-speech signal** | UI sends a provisional utterance at `eagerEndThreshold`; the existing re-answer path cancels and resubmits if the candidate continues | Saves most of the 0.5–8 s silence wait | M | No (same input when the candidate is done) |
| L9 | **Avoid the second call when possible** | Dynamic follow-up adds a serial call (~10 s). Start it **in parallel** with M4 when the previous M4 needed a follow-up and no planned branch exists; discard if unused | Removes 10 s on dynamic turns | M | No |
| L10 | **Pre-synthesise known speech** | Opening, closing, the next primary question, time checks: synthesised while the candidate is talking | 0 s TTS on those lines | S–M | No |
| L11 | **Low-latency TTS** | Kokoro (CPU) / Chatterbox (GPU), sentence-level streaming | First audio ≤ 300 ms | M | No |
| L12 | **Latency mask** | A short neutral opener ("Okay…") spoken immediately, then the real reply | Perceived pause ≈ 0.5 s | S | **Product decision**; passes the tone gate |

### 3.3 Prompt and output size

| # | Lever | How | Expected gain | Effort | Changes decisions? |
|---|---|---|---|---|---|
| L13 | **Shorter M4 system prompt** | Current stand-in prompt ~3.3k tokens; a tight version at ~1.5k (fewer examples, same rules) | Cold prefill −40%; hit prefill unchanged | S | **Possibly**; must pass the M4 eval (E10) |
| L14 | **Stable-first prompt layout** | Keep everything constant (rules, plan stage context) at the start; put changing content (answer, recent turns) last | More tokens reused per hit | S | No if content is unchanged; **improved mode only** (production's payload order is fixed) |
| L15 | **Fewer output tokens** | The `ackReasoning` and `reasoning` fields cost ~40–60 of the ~125 tokens. Options: shorter caps in the prompt; drop them in improved mode | Decode −30–45% | S | **Yes, a contract change**: improved mode only, with eval |
| L16 | **Constrained JSON decoding** | Ollama `format` with a **JSON schema** (not just `"json"`), or llama.cpp grammar / vLLM xgrammar | No malformed JSON → no repairs or retries; can skip whitespace tokens | S | No |

### 3.4 Model and inference

| # | Lever | How | Expected gain | Effort | Changes decisions? |
|---|---|---|---|---|---|
| L17 | **MoE model for live calls** | e.g. `qwen3.6:35b-a3b` (~3B active) where memory allows; ~4B-active options on smaller machines | Decode speed several × a dense model of similar quality | S (config) | Yes (different model): eval required |
| L18 | **Smaller dense model for live calls** | 3–4B for M4 only; strong model for M1/M5 | ~2× faster prefill and decode | S | Yes: eval required (quality risk) |
| L19 | **MTP (multi-token prediction)** | Models shipping MTP heads (e.g. Qwen 3.6/3.8 `-mtp` builds). Run with an engine that uses them (llama.cpp `--spec-type draft-mtp`; vLLM MTP) | Reported **~1.3–1.9× decode** (community benchmark on Qwen3.8-27B); output unchanged by design | M | No (speculative decoding keeps the target model's output) |
| L20 | **Speculative decoding with a draft model** | A small same-family draft (e.g. 0.5–1.5B) proposes tokens; the main model verifies | Typically 1.5–2.5× decode on structured output | M | No |
| L21 | **EAGLE-3** | Trained draft heads; supported in vLLM/SGLang (reported) | Typically higher speed-up than plain drafts | M–L (needs a matching EAGLE head) | No |
| L22 | **Prompt-lookup / n-gram speculation** | Draft from the prompt itself; works well when output repeats input text (M4 often quotes the question) | 1.2–2× on copy-heavy outputs; no extra model | S | No |
| L23 | **Engine switch** | Apple: **MLX** (mlx-lm) vs Ollama/llama.cpp Metal. NVIDIA: **vLLM / SGLang** (prefix caching, CUDA graphs, EAGLE) or **llama.cpp server** | Varies; measure (E6) | M | No |
| L24 | **Quantization choice** | Q4_K_M (default) vs Q5/Q6 vs Q8 vs FP8/NVFP4 (NVIDIA). Lower bits = faster decode, small quality loss | ±20–40% decode | S | Small quality changes: eval |
| L25 | **Distil into a small fine-tuned model** | Fine-tune a 3–8B model on teacher-labelled M4 examples (stored in `alan_llm_calls`) | Small-model speed with closer to big-model quality | L | Yes: eval required |

### 3.5 Hardware

| Option | Prefill | Decode | Notes |
|---|---|---|---|
| Base M4, 16 GB (today) | ~150 tok/s cold | ~18 tok/s (7B Q4) | Fine for development, not for live interviews |
| M4 Pro / Max (48–128 GB) | Several × faster | ~2–4× (273–546 GB/s bandwidth) | Good single-machine option, quiet |
| NVIDIA 24–48 GB (4090 / L40S / RTX 6000 class) | 10–30× faster | ~5–10× | Best for vLLM/SGLang + EAGLE/MTP |
| Hosted fast model for M4 only | — | — | ~1–2 s; data leaves the machine for that call only |

---

## 4. Local LLM options: engines, models and decoding tricks

### 4.1 Inference engines

| Engine | Platform | Prefix cache | Speculative decoding / MTP | Structured output | Fit for Alan |
|---|---|---|---|---|---|
| **Ollama** (current) | Mac, Linux, Windows | Yes (llama.cpp slot reuse; evicted by other requests) | Draft-model / MTP support **not confirmed** in my search; check the release notes | `format` JSON / JSON schema | Easiest; enough with L1–L6 |
| **llama.cpp `llama-server`** | Mac (Metal), NVIDIA, CPU | Yes (`cache_prompt`, multiple slots, slot save/restore) | Draft model (`-md`), **MTP (`--spec-type draft-mtp`)** reported for Qwen3.8 | GBNF grammars, JSON schema | **Best next step on Mac**: same models (GGUF), more control |
| **MLX / mlx-lm** | Apple Silicon only | Prompt cache (reusable KV) | Draft model; MTP reported as requiring an unreleased mlx-lm PR | Via libraries (outlines) | Often faster on Apple Silicon; measure (E6) |
| **LM Studio** | Mac, Windows | Yes | Draft-model speculative decoding (llama.cpp and MLX back-ends) | JSON schema | GUI-friendly alternative |
| **vLLM** | NVIDIA (also some AMD) | Automatic prefix caching (block hash) | **EAGLE-3 (mature, reported)**, MTP, draft, n-gram | xgrammar / guided decoding | **Best on NVIDIA** for one big model |
| **SGLang** | NVIDIA | **RadixAttention** (token-level prefix tree; reported 20–40% lower time-to-first-token on prefix-heavy chats) | EAGLE (maturity reported inconsistently), MTP | xgrammar | Excellent for multi-turn prefix reuse |
| **TensorRT-LLM** | NVIDIA | Yes | EAGLE, Medusa, MTP | Yes | Fastest raw, highest setup cost |
| **ExLlamaV2/V3 + TabbyAPI** | NVIDIA | Yes | Draft-model speculation | JSON schema | Fast single-user decode on consumer GPUs |

### 4.2 Decoding acceleration explained

| Technique | What it does | Output identical to the main model? | Needs | Best when |
|---|---|---|---|---|
| **MTP (multi-token prediction)** | Extra heads trained with the model predict the next few tokens; the main model verifies them in one pass | **Yes** (rejected guesses are recomputed) | A model with MTP heads (`-mtp` builds) + an engine that uses them | Model ships MTP (Qwen 3.6/3.8 MTP builds) |
| **Draft-model speculation** | A small model guesses k tokens; the big one verifies | Yes (with standard verification) | Same tokenizer family draft model | No MTP heads available |
| **EAGLE / EAGLE-3** | A light head on the main model's features drafts tokens | Yes | A trained EAGLE head for that exact model | vLLM/SGLang/TensorRT-LLM on NVIDIA |
| **Medusa** | Several parallel heads draft tokens | Yes (with verification) | Trained Medusa heads | Older; mostly superseded by EAGLE |
| **Prompt-lookup / n-gram** | Drafts from text already in the prompt | Yes | Nothing | Output copies input (quotes, IDs, JSON keys) |
| **Lookahead decoding** | Parallel n-gram guesses, no draft model | Yes | Engine support | No draft available |

**Notes:**
- Speculation speeds up **decode only**, not prefill.
- Gains depend on the **acceptance rate**, which is usually high for structured JSON with repeated
  keys, a good fit for M4.
- On Apple Silicon at full precision, MTP can *reduce* speed because memory bandwidth saturates
  (reported); use 8-bit or 4-bit.

### 4.3 Model choices for the live turn (M4)

| Memory | Candidate | Why | Risk |
|---|---|---|---|
| 16 GB (today) | `qwen2.5:7b` with L1–L7 | Already working | Judgement errors (repeat misreads) |
| 16 GB | `gemma4:e4b` or a 3–4B Qwen for M4 only | ~2× faster | Weaker classification; eval needed |
| 16 GB | A Qwen3.x 8–9B **MTP** build (one was seen on Hugging Face as a community MTP GGUF) | Faster decode with MTP | Community build; verify quality and licence |
| 32 GB | `qwen3.8:27b-mtp` (thinking off) | Strongest dense model that fits; MTP helps decode | Dense prefill is slow on Mac |
| 32–48 GB | `qwen3.6:35b-a3b` (MoE, ~3B active), MTP build if available | Very fast decode; good quality | Memory 24 GB+ at 4-bit |
| NVIDIA 48 GB | `qwen3.6:35b-a3b` (M4) + `qwen3.8:27b` (M1/M5) on vLLM/SGLang + EAGLE/MTP | ≈ 1 s turns reported as feasible | Ops complexity |

---

## 5. Experiments

All experiments **replay real recorded M4 requests** from `alan_llm_calls` (§6). The same inputs
under each configuration give fair comparisons. Each one records p50/p95 total latency, prefill and
decode time, tokens/s, cache hit rate, and **M4 output agreement** with the baseline (classification
and next-question category) so speed never quietly costs quality.

| ID | Experiment | Hypothesis | Setup | Measure | Success threshold | Effort |
|---|---|---|---|---|---|---|
| **E0** | **Baseline** | — | Current config; replay 100 M4 requests in interview order, with and without background calls in between | All metrics | — (reference) | S |
| **E1** | **Prefix cache protection** | Dedicated slot/instance gives ~100% hits | (a) `OLLAMA_NUM_PARALLEL=2`; (b) a second Ollama on another port for live calls only; (c) llama-server with 2 slots + `cache_prompt` | Hit rate, prefill time | Hit rate ≥ 95%; p50 total ≤ 11 s on M4 | S |
| **E2** | **Flash attention + KV cache type** | FA speeds prefill; q8 KV keeps quality | `OLLAMA_FLASH_ATTENTION=1` × KV `f16` / `q8_0` / `q4_0` | Prefill tok/s, agreement | ≥ 10% faster prefill; agreement ≥ 98% | S |
| **E3** | **Context window size** | 8k is enough for M4 and faster | `num_ctx` 4k (control: must truncate), 8k, 16k | Latency; no truncation warnings | 8k with no truncation, not slower | S |
| **E4** | **Streaming ack** | Speaking `ack` early halves perceived latency | Stream; time to the `ack` string closing | Time to first audio | ≥ 40% lower time to first audio | M |
| **E5** | **Output length** (improved mode) | Dropping/shortening the reasoning fields cuts decode | Prompt variant with ≤ 10-word reasoning or none | Output tokens, decode time, agreement | −30% output tokens; agreement ≥ 97% | S |
| **E6** | **Engine comparison (Mac)** | MLX or llama-server beats Ollama | Same 4-bit model on Ollama, llama-server, mlx-lm, LM Studio | Prefill/decode tok/s, total | Pick the fastest at equal agreement | M |
| **E7** | **MTP** | MTP builds speed up decode 1.3–1.9× | `qwen3.8:27b` vs `qwen3.8:27b-mtp` (llama-server `--spec-type draft-mtp`, draft counts 1–3); Mac and NVIDIA if available | Decode tok/s, acceptance rate, agreement | ≥ 1.3× decode, identical outputs (temperature 0) | M |
| **E8** | **Draft-model speculation** | A 0.5–1.5B draft speeds up decode | Main 7–27B + small same-family draft; draft tokens 2–8 | Decode, acceptance | ≥ 1.4× decode | M |
| **E9** | **Prompt-lookup speculation** | M4 output copies the input often | llama.cpp / vLLM n-gram on vs off | Decode, acceptance | ≥ 1.2× decode | S |
| **E10** | **Shorter M4 system prompt** | 1.5k-token prompt keeps quality | Tight prompt variant vs current | Cold prefill, agreement vs a labelled set | Agreement within 2 points of baseline | S |
| **E11** | **Model swap for M4** | MoE or smaller model is faster with acceptable quality | `qwen2.5:7b` vs `gemma4:e4b` vs a 3–4B Qwen vs `qwen3.6:35b-a3b` (where memory allows) vs `qwen3.8:27b-mtp` | Latency, **classification accuracy on a labelled set** | Best latency with accuracy ≥ baseline | M |
| **E12** | **Quantization** | Q4 vs Q5/Q8 trade-off | Same model, Q4_K_M / Q5_K_M / Q8_0 | Decode tok/s, accuracy | Pick the lowest bits with no accuracy loss | S |
| **E13** | **Constrained JSON (schema)** | Schema decoding removes repairs and saves tokens | `format: <M4 JSON schema>` vs `format: json` | Repair rate, output tokens, latency | Repair rate 0; no slowdown | S |
| **E14** | **Early start at eager end-of-speech** | Starting early saves the silence wait | Browser test with recorded answers; eager vs final trigger | Human→AI latency; % provisional calls wasted | −1 s or more median; ≤ 30% wasted calls | M |
| **E15** | **Parallel dynamic follow-up** | Running it alongside M4 removes a serial call | Speculative follow-up when likely | Latency on dynamic turns, wasted calls | −8 s on dynamic turns on Mac | M |
| **E16** | **TTS engines** | Kokoro streaming gives ≤ 300 ms first audio | Browser vs Kokoro vs Chatterbox | Time to first audio; listener rating | ≤ 300 ms; rating ≥ browser | M |
| **E17** | **Hardware projection** | Results scale as the model predicts | Repeat E0, E1, E7 and E11 on an NVIDIA box (and/or M4 Pro/Max) | All | Turn ≤ 2 s p50 | M |
| **E18** | **Hosted M4 hybrid** | A hosted fast model gives ~1–2 s at negligible cost | M4 only via a hosted fast model; everything else local | Latency, cost/interview, agreement | ≤ 2 s p95 | S |

### Order of execution

```mermaid
flowchart LR
  E0[E0 baseline] --> E1[E1 cache protection]
  E1 --> E2[E2 FA + KV]
  E2 --> E3[E3 context]
  E3 --> E13[E13 JSON schema]
  E13 --> E4[E4 streaming ack]
  E4 --> E6[E6 engines]
  E6 --> E7[E7 MTP]
  E6 --> E8[E8 draft spec]
  E6 --> E9[E9 n-gram]
  E7 --> E11[E11 model swap]
  E8 --> E11
  E11 --> E12[E12 quantization]
  E4 --> E14[E14 eager start]
  E14 --> E15[E15 parallel follow-up]
  E4 --> E16[E16 TTS]
  E11 --> E17[E17 hardware]
  E11 --> E18[E18 hosted hybrid]
  E5[E5 output length] -.improved mode.-> E11
  E10[E10 short prompt] -.improved mode.-> E11
```

### Statistics

- ≥ 100 replayed calls per configuration (≥ 30 for slow ones). Report p50, p90 and p95 with
  bootstrap confidence intervals.
- Run every configuration under the **same load pattern** (with and without background calls).
- Temperature 0 for the speed comparisons; check agreement at Alan's real temperature too.
- Quality gate for any change that can alter outputs: classification agreement with the baseline
  ≥ 97%, and accuracy on the labelled M4 set (≥ 200 turns) no worse than baseline.

---

## 6. Benchmark harness

The stored M4 requests (`alan_llm_calls.request`) make a reliable replay harness possible. No new
interviews are needed.

| Piece | File (to create) | Job |
|---|---|---|
| Request extractor | `backend/scripts/bench/extract_requests.py` | Export M4 (and other) requests, in order, with session IDs, to `bench/requests.jsonl` |
| Replayer | `backend/scripts/bench/replay.py --engine ollama|llamacpp|mlx|vllm --model … --pattern live-only|with-background --stream` | Sends requests in interview order, interleaves background calls when asked, records per-call timings and outputs |
| Timing capture | Same script | Ollama: `load_duration`, `prompt_eval_*`, `eval_*`; OpenAI-compatible: time to first token and total from streaming; derive tok/s |
| Agreement checker | `backend/scripts/bench/agree.py` | Parses outputs with the real M4 parser (`parse_or_repair_evaluator_json`) and compares classification / next-question category with the baseline |
| Labelled M4 set | `bench/m4_labelled.jsonl` | ≥ 200 human-labelled turns (from local runs + reviewed production turns) |
| Report | `bench/reports/<date>-<exp>.md` | Table + latency histogram per configuration |

Example output row:

| config | n | hit% | prefill p50 | decode p50 | total p50 | total p95 | agree% | acc% |
|---|---|---|---|---|---|---|---|---|
| ollama qwen2.5:7b baseline | 100 | 52 | 13.6 s | 7.0 s | 21.6 s | 31.9 s | 100 | — |

(The numbers in this row are the measured averages from §1, shown as an illustration.)

---

## 7. Recommended setups per hardware

### 7.1 Apple M4, 16 GB (today)

| Setting | Value |
|---|---|
| Engine | Ollama now; trial llama-server and mlx-lm (E6) |
| Live model | `qwen2.5:7b-instruct` (or the winner of E11) |
| Dedicated live instance | Second Ollama on port 11435 for M4/follow-ups only (`ALAN_LLM_FAST_BASE_URL`) |
| Env | `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_NUM_PARALLEL=2` |
| Context | 8k live / 16k background |
| App | Priority gate, streaming ack, warm-up at session start |
| **Expected** | **~4–6 s to first word** (all cache hits + early ack); background scoring paused during interviews |

### 7.2 32 GB (Apple or NVIDIA)

| Setting | Value |
|---|---|
| Live model | `qwen3.8:27b-mtp` (thinking off) **or** a ~4B-active MoE (E11 decides) |
| Engine | llama-server with `--spec-type draft-mtp` (MTP) or MLX on Apple; vLLM on NVIDIA |
| **Expected** | ~2–4 s on Apple Pro/Max; ~1–2 s on NVIDIA |

### 7.3 48 GB NVIDIA

| Setting | Value |
|---|---|
| Live model | `qwen3.6:35b-a3b` (MTP/EAGLE if available) on **SGLang or vLLM** (prefix caching + speculation + CUDA graphs) |
| Background model | `qwen3.8:27b` on a separate instance or lower priority |
| **Expected** | **≤ 1–1.5 s p50 to first word** with streaming ack and early start |

---

## 8. Code changes needed

| # | Change | Where | Fidelity |
|---|---|---|---|
| C1 | Separate base URL + model for live call types (`ALAN_LLM_FAST_BASE_URL`) | `config.py`, `brain_llm_client.py` | Safe |
| C2 | Per-call `think`, `num_ctx`, `format` (JSON schema) | `brain_llm_client.py` `_invoke_ollama_native` | Safe |
| C3 | Priority gate: background calls wait while a live session is active | `brain_llm_client.py`, `queues.py` | Safe |
| C4 | Warm-up: at `start_interview`, send the M4 system prompt to the live instance (prefill only, `num_predict: 1`) | `orchestrator_service.py` | Safe |
| C5 | Streaming M4 + incremental JSON + SSE `ack` channel | `brain_llm_client.py`, `response_evaluator.py`, new `api/alan_stream.py`, UI `Room.tsx` | Safe: the final parse is identical |
| C6 | Eager provisional utterance | UI `answerCapture.ts`; backend already supports supersede | Safe |
| C7 | Speculative parallel dynamic follow-up | `brain_orchestrator.py` | Safe if the result is discarded when unused |
| C8 | Engine adapters: llama-server (OpenAI-compatible + `cache_prompt`), MLX server, vLLM | `brain_llm_client.py` | Safe |
| C9 | Prompt and output trims (L13–L15) | `prompts/defaults/m4_evaluator_fast.md` | **Improved mode only**, behind evals |
| C10 | Kokoro/Chatterbox TTS provider + pre-synthesis cache | `tts/impl/`, `orchestrator_service.py` | Safe |
| C11 | Benchmark harness (§6) | `backend/scripts/bench/` | Tooling |
| C12 | Latency dashboard: prefill/decode/cache-hit per call type from `alan_llm_calls` | Monitoring page | Tooling |

---

## 9. Expected results

Estimates for the live turn on the current Apple M4 16 GB machine. Each step assumes the steps
above it.

| Step | Turn latency (to first audible word) | Basis |
|---|---|---|
| Today | ~22 s average (30–40 s on misses) | Measured |
| + L1–L3 cache protection, keep-alive, priority gate | **~10–11 s** | Measured hit-path timings |
| + L4/L5 flash attention, 8k context | ~9–10 s | Estimate |
| + L7 streaming ack | **~5–6 s** | Ack after ~30–40 tokens at 18 tok/s + 3–4 s prefill |
| + L19/L20 MTP or draft speculation (if E7/E8 pass) | ~4–5 s | Reported 1.3–1.9× decode |
| + L8 eager start | perceived ~3–4 s | Overlaps silence wait |
| + L17/L18 faster model (if E11 passes) | ~2–3 s | Estimate |
| **NVIDIA 48 GB with SGLang/vLLM + speculation + all of the above** | **~1–1.5 s** | Estimate from hardware ratios |
| **Hosted fast model for M4 only (E18)** | ~1–2 s | Production-like |

**Bottom line:**
- The **base M4 laptop can reach roughly 4–6 s** with free and app-level changes.
- **Sub-2-second turns need faster hardware** (M4 Pro/Max or an NVIDIA GPU) **or a hosted model
  for M4 only**.
- The single biggest lever on this machine costs nothing: **stop the M4 prompt cache from being
  evicted.**

---

## 10. Sources

External claims in this document (reported, not verified here):

- MTP with llama.cpp, Qwen3.8-27B `--spec-type draft-mtp`, ~1.3–1.9× decode: [sudoingX/qwen38-mtp (GitHub)](https://github.com/sudoingX/qwen38-mtp)
- MTP build model cards and MLX notes: [Qwen3.8-27B-MTP-8bit](https://huggingface.co/petergilani/Qwen3.8-27B-MTP-8bit), [Qwen3.6-27B-MTP-8bit](https://huggingface.co/petergilani/Qwen3.6-27B-MTP-8bit)
- MTP guide and throughput figures: [Unsloth: How to Run MTP Models](https://unsloth.ai/docs/models/mtp), [Unsloth MTP (md)](https://unsloth.ai/docs/models/mtp.md)
- Community small MTP build: [QwenPaw-Flash-9B-MTP-GGUF](https://huggingface.co/SC117/QwenPaw-Flash-9B-MTP-GGUF)
- MTP speed-up article: [Geeky Gadgets: speed up Qwen 3.8 27B](https://www.geeky-gadgets.com/speed-up-qwen-3-8-27b/)
- vLLM MTP: [vLLM Ascend: Multi Token Prediction](https://docs.vllm.ai/projects/ascend/en/main/user_guide/feature_guide/Multi_Token_Prediction.html)
- Engine comparisons and prefix caching: [Ollama vs vLLM vs SGLang in 2026 (DEV)](https://dev.to/nextbytetech/ollama-vs-vllm-vs-sglang-in-2026-benchmarking-multi-gpu-tensor-parallelism-pagedattention-latency-1pi3), [vLLM vs SGLang 2026 (Spheron)](https://www.spheron.network/blog/vllm-vs-sglang-2026/), [vLLM vs SGLang 2026 (techsy)](https://techsy.io/en/blog/vllm-vs-sglang), [AI Inference Engines 2026 (TT Lab)](https://ttlab.hopto.org/blog/culture/2026-05-16-ai-inference-engines-2026-vllm-sglang-llama-cpp-tgi-tensorrt-llm-mlx-mistralrs-deepspeed-aphrodite-deep-dive?lang=en)
- Speculative decoding: [EAGLE-3 paper](https://arxiv.org/pdf/2503.01840), [Speculative decoding in vLLM (JarvisLabs)](https://jarvislabs.ai/blog/speculative-decoding-vllm-faster-llm-inference), [Efficient Speculative Decoding for Llama at Scale](https://arxiv.org/pdf/2508.08192), [RACER](https://arxiv.org/pdf/2604.14885), [Acceptance collapse in speculative decoding](https://arxiv.org/pdf/2607.21804)
- Other: [Hugging Face upvotes page](https://huggingface.co/DVD19/activity/upvotes)
