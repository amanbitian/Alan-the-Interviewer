---
id: llm-theory
num: 7
part: "AI and LLM engineering"
part_blurb: "How language models work, how Alan serves and routes them, what each model stage does, and how the results were measured."
title: "Language models from first principles: transformers, attention, KV cache, quantization and speculative decoding"
labels: "{theory} Neural networks, transformers, attention, RoPE, tokenization. {impl} Alan's context fitting, thinking suppression, repeatable decoding, prompt-prefix warm-up and speculative decoding settings. Numbers marked ESTIMATE use public model-card and vendor values."
summary: "A decoder-only transformer predicts one token at a time. Prefill is parallel and compute-bound; decode is sequential and limited by memory bandwidth, so tokens/s ≈ bandwidth ÷ weight bytes. The KV cache trades memory for speed; quantization to Q4_K_M fits an 8B model in ~5 GB. Speculative decoding raised Alan's measured throughput 2.1–2.3× without changing outputs."
---

## A. Learning objectives

::: objectives
- Explain tokenization, embeddings, attention and feed-forward layers well enough to reason about cost.
- Derive the cost of attention in prefill and decode, and the size of a KV cache.
- Predict decode speed from memory bandwidth and model size, and check the prediction against Alan's measurements.
- Explain quantization formats (FP16, Q8_0, Q4_K_M) and their trade-offs.
- Explain speculative decoding, why its output equals normal decoding, and what limits its speed-up.
- Map each concept to the Alan setting that controls it (`num_ctx`, thinking, temperature/seed, warm-up, `--spec-type`).
:::

## B. Prerequisite knowledge

Vectors, matrix multiplication and the dot product; probability distributions and softmax (exponentiate and normalise so values sum to 1). No machine-learning background is assumed.

## C. First-principles explanation

**Neural network in one paragraph.** A neural network is a function made of layers. Each layer multiplies its input vector by a learned weight matrix, adds a bias and applies a non-linearity. Training adjusts the weights so the output predicts training targets, using gradients computed by back-propagation. A *language model* is trained to predict the next token of text. Alan never trains models; it only runs them (inference). [[ch:evaluation]] notes the prepared but unrun fine-tuning data.

**Tokens and embeddings.** Text is split into *tokens* — sub-word pieces from a fixed vocabulary built by byte-pair encoding (BPE): start from bytes, repeatedly merge the most frequent adjacent pair. Common words become one token; rare words several. Each token id indexes a row of an *embedding matrix*, giving a vector (4,096 numbers wide in Qwen3-8B). Alan estimates tokens from characters with `CTX_CHARS_PER_TOKEN = 3.5` — a deliberately pessimistic ratio for English (often ≈ 4) so the context window is not under-sized.

**Attention.** For each position the model computes three vectors: a query q, a key k and a value v. A position's output is a weighted average of all earlier values, weighted by how well its query matches each key ([[eq:attention]]). This lets a token "look back" at relevant context — the word "it" can attend to the noun it refers to. *Causal masking* hides future positions ([[fig:attention_matrix]]). *Multi-head* attention runs several attentions in parallel on slices of the vector. *Grouped-query attention (GQA)* lets several query heads share one key/value head (Qwen3-8B: 32 query heads, 8 KV heads), which cuts KV-cache memory by 4×.

**Position.** Attention by itself ignores order. *Rotary position embedding (RoPE)* rotates q and k by an angle proportional to the position, so their dot product depends on relative distance.

**Autoregressive generation.** The model outputs a probability for every vocabulary token; one is chosen (greedy = the most likely; sampling = draw at a temperature), appended, and the process repeats. Two phases follow:

- **Prefill**: process the whole prompt at once. All positions are known, so the work is large matrix-matrix products — limited by arithmetic throughput (compute-bound).
- **Decode**: one new token per step. The step is a matrix-*vector* product per layer: little arithmetic, but every weight must be read from memory — limited by memory bandwidth.

**KV cache.** During decode, the keys and values of earlier positions do not change. Storing them (the KV cache) means each step only computes the new position's q, k, v and attends over the cache: O(n) per step instead of recomputing everything ([[fig:kv_cache]]). The cache is the main memory cost of long contexts. A *prefix cache* goes further: if a new request starts with the same tokens (a fixed system prompt), the server reuses their cached K/V and skips that prefill. Alan's *warm-up* calls exploit this ([[ch:llm-serving]]).

**Context window.** The maximum number of tokens (prompt + output) the server allocates KV memory for. Too small: the prompt is truncated or rejected. Too large: memory wasted and slower attention. Alan sizes it per call ([[eq:fitctx]]).

**Quantization.** Weights trained in 16-bit floats can be stored in fewer bits. Block quantization (GGUF's Q4_K_M) groups weights into blocks, stores a scale (and minimum) per block, and 4-bit integers per weight; averaged with the scales, about 4.85 bits per weight. Benefits: 3.3× less memory than FP16 and, because decode is bandwidth-bound, proportionally faster decode. Cost: small accuracy loss, larger on small models and on arithmetic-heavy tasks. Both of Alan's models run Q4_K_M ({{fact:hw_live}}; {{fact:hw_bg}}). "Qwen3.8-27B" is the name recorded in `log.md`; its architecture is not documented in the repository, so this book uses only its parameter count (taken from the name) and its measured speed.

**Speculative decoding.** Decode is slow because each step reads all weights to produce one token. If a cheap *drafter* proposes k tokens, the large model can check all k in one pass (that pass is like a tiny prefill: k positions at once, barely more expensive than one). It keeps the longest prefix it agrees with and adds one token of its own. With greedy verification, the output is *exactly* what the large model alone would produce; only speed changes ([[fig:spec_decode]]). Alan uses drafters that need no second model: n-gram matching (`ngram-mod`, the next tokens often repeat text already in the prompt — JSON keys, quoted answer fragments) and the 27B GGUF's built-in multi-token-prediction head (`draft-mtp`).

**Continuous batching** {theory}. A server that serves many users at once can add new requests to the running batch at every decode step instead of waiting for the batch to finish, raising GPU utilisation. It helps throughput, not single-request latency. In Alan's AMD profile the background lane serves one request at a time (`brain_llm_client` comment), so batching is not used there; Alan queues requests itself by priority instead.

**Structured output.** Alan asks for JSON that matches a JSON Schema (`response_format: json_schema` or Ollama `format`). Servers implement this with *grammar-constrained decoding*: at each step, tokens that would break the grammar get probability zero. The output is then syntactically valid by construction; whether it is *semantically* right is a separate question Alan answers in code ([[ch:model-stages]]).

**Hallucination and uncertainty.** A model produces fluent text whether or not it has grounds for it. Mitigations used in Alan: ask for evidence ids and quotes and check them in code (the technical scorer verifies that a quoted excerpt really occurs in the transcript, `_is_excerpt`; the Resume Scorer assigns evidence ids in code); decompose judgements into parts and decide in code; use a second, larger model for disputed correctness; never let a model's verdict label override deterministic rules.

**Thinking models.** Qwen3 can emit hidden reasoning before its answer. That costs output tokens — on the live lane, the 384–512-token budget could be spent on reasoning and the JSON truncated. Alan sends `reasoning_effort: "none"`/`enable_thinking: false` for calls outside `ALAN_LLM_THINK_CALL_TYPES` (`ALAN_AMD_SUPPRESS_THINKING`), and strips `<think>` blocks if they appear (`_strip_think_blocks`). Log.md: "Thinking stayed off for every model call in all three live runs."

**Repeatable decoding.** With temperature 0 and a fixed seed (`ALAN_LLM_REPEATABLE`, `ALAN_LLM_SEED`), the same request gives the same output on the same server build. Round 4 measured it: run 4 rescored twice gave 15 of 15 identical verdicts and scores {M}. This also makes the plan cache valid ([[fig:plan_cache_key]]).

## D. Visual explanation

::: fig transformer_block

::: fig attention_matrix

::: fig kv_cache

::: fig prefill_decode

::: fig spec_decode

## E. Mathematical foundations

::: eq attention
Attention(Q, K, V) = softmax( Q·K<sup>T</sup> / √d<sub>k</sub> + M ) · V
:::

Q, K, V are n × d<sub>k</sub> matrices (n positions, d<sub>k</sub> = head size, 128 for Qwen3-8B); M is the causal mask (0 or −∞). Dividing by √d<sub>k</sub> keeps dot products in a range where softmax is not saturated. Cost per head: Q·K<sup>T</sup> is n·n·d<sub>k</sub> multiply-adds → O(n²·d) for prefill; one decode step is O(n·d).

::: eq kvbytes
KV bytes per token = 2 · L · H<sub>kv</sub> · d<sub>k</sub> · b
:::

::: example Worked example: KV cache of the live model {E}
Qwen3-8B (model card): L = 36 layers, H<sub>kv</sub> = 8, d<sub>k</sub> = 128; FP16 cache b = 2 bytes.
2 · 36 · 8 · 128 · 2 = 147,456 bytes = 144 KiB per token.
At Alan's live context `ALAN_LLM_NUM_CTX_FAST` = 8,192 tokens: 8,192 × 144 KiB = 1,152 MiB ≈ 1.2 GB per sequence.
Without GQA (32 KV heads) it would be 4.5 GiB. Interpretation: on a 16 GB card holding ~5 GB of weights and ~7.4 GB already used by the desktop (log.md benchmark note), the live lane can afford roughly one long sequence — consistent with one live request at a time.
:::

::: eq weights
weight bytes ≈ P · bits / 8,    decode tokens/s ≤ B<sub>mem</sub> / weight bytes
:::

::: example Worked example: is decode bandwidth-bound? {E}
P = 8.2 × 10<sup>9</sup>, Q4_K_M ≈ 4.85 bits → 8.2e9 × 4.85 / 8 ≈ 4.97 GB.
RX 9070 XT memory bandwidth ≈ 640 GB/s (vendor spec) → ceiling ≈ 640 / 4.97 ≈ 129 tokens/s.
Measured without speculative decoding: 87 tokens/s {M} → 67 % of the ceiling. For the 27B on the R9700: 27e9 × 4.85/8 ≈ 16.4 GB → ceiling ≈ 39 tokens/s; measured 32 {M} → 82 %.
Interpretation: both lanes run close to the bandwidth limit, so the only ways to go much faster are fewer bytes per token (smaller or more quantized model) or more tokens per weight read (speculative decoding, batching). Limitation: the ceiling ignores KV-cache reads and kernel overheads, which is why measured values sit below it.
:::

::: eq specdec
E[tokens per large-model pass] = (1 − α<sup>k+1</sup>) / (1 − α)
:::

α is the probability that one drafted token is accepted (assumed independent), k the draft length. With k = 4: α = 0.6 gives 2.31 tokens per pass; α = 0.8 gives 3.36. Alan's measured throughput ratios — 200/87 = 2.30 for the 8B and 68/32 = 2.13 for the 27B — sit in this range; the log does not report α or k, so the match is consistent, not proof.

::: eq fitctx
num_ctx = min(ceiling, base · 2<sup>j</sup>) for the smallest j ≥ 0 with base · 2<sup>j</sup> ≥ prompt_tokens + min(num_predict, 6,000)
:::

## F. Algorithms and data structures

`fit_num_ctx` (Ollama only) doubles the context from the tier's base until the estimated prompt plus an output reserve fits, never past `ALAN_LLM_NUM_CTX_MAX`:

::: excerpt backend/alan/services/alan/brain/brain_llm_client.py | 322-332 | ceiling

::: trace Trace: an oversized background prompt
Inputs: base 16,384 (`ALAN_LLM_NUM_CTX`), ceiling 32,768, prompt of 70,000 characters in 2 messages, num_predict 4,096.

1. prompt_tokens = 70,000 / 3.5 + 16·2 = 20,032.
2. needed = 20,032 + min(4,096, 6,000) = 24,128.
3. ctx = 16,384 < 24,128 → ctx = min(32,768, 32,768) = 32,768 ≥ needed → stop.
Result: this one call gets a 32,768 window instead of a truncated prompt. Complexity O(log(ceiling/base)) = 1 doubling here.
:::

Gateway (AMD) mode does not grow windows per call; instead the lane must be loaded with enough context, and `validate_deployment` refuses to start unless `context_window ≥` the configured budget. The amd-dual-gpu doc recommends 32,768 for the background lane because "the gateway rejects an over-long request rather than truncating it".

## G. Actual repository implementation

| Concept | Setting / symbol | Default / value |
|---|---|---|
| Live context | `ALAN_LLM_NUM_CTX_FAST` | {{fact:cfg_ctx_fast}} |
| Background context | `ALAN_LLM_NUM_CTX` | {{fact:cfg_ctx}} |
| One-call ceiling (Ollama) | `ALAN_LLM_NUM_CTX_MAX`, [[src:backend/alan/services/alan/brain/brain_llm_client.py#fit_num_ctx]] | {{fact:cfg_ctx_max}} |
| Token estimate | `CTX_CHARS_PER_TOKEN` | 3.5 characters/token |
| Thinking off | `ALAN_AMD_SUPPRESS_THINKING`, [[src:backend/alan/services/alan/brain/brain_llm_client.py#_strip_think_blocks]] | on in the AMD profile |
| Repeatable | `ALAN_LLM_REPEATABLE`, `ALAN_LLM_SEED` | temperature 0 + seed in improved mode |
| Prefix warm-up | [[src:backend/alan/services/alan/brain/evaluator_warm_up.py]], `BrainLlmClient.warm_up` | at plan-ready and interview start |
| Structured output | `BrainCallArgs.jsonSchema` | JSON schema → `response_format` |
| Speculative decoding | gateway `--spec-type` (outside Alan, `data/model-benchmark-2026-11-30/gateway.toml`) | ngram-mod (8B), draft-mtp (27B) |

Speculative decoding is configured in the GPU gateway, not in Alan's code: Alan sends ordinary requests and benefits transparently.

## H. End-to-end worked example

One live judgement after speculative decoding, using measured and estimated numbers:

1. Prompt ≈ 2,000 tokens {E} (system prompt + plan stage + recent turns). With a warm prefix (the system prompt cached by warm-up), only the new tail is prefilled.
2. Output ≈ 130 tokens: the Round 1 log says the trimmed `m4_domain` output fell "from about 170 to about 128 tokens per turn" {M}.
3. Decode at 200 tokens/s {M} → 130/200 ≈ 0.65 s; plus prefill of the uncached tail and HTTP overhead.
4. Measured judge time after the change: {{fact:spec_judge}}.

The arithmetic says decode is about half the judge time; the rest is prefill and overhead — which is why prompt trimming and prefix caching mattered as much as raw decode speed.

## I. Architecture and design rationale

::: tcap model_alts | Choices for the live judge (from the Model benchmark section of log.md)
| Option | Agreement with hand labels | Time per judgement | Decision |
|---|---|---|---|
| Qwen3-8B on 9070 XT {impl} | 87.8 % {S} | 1.5 s {S} | kept |
| Gemma 4 12B QAT on 9070 XT {alt} | 92.1 % {S} | 8.6 s {S} (3.3 s on an empty card) | rejected on latency |
| 27B as live judge {alt} | better ranking | ~20 s per answer {M} | rejected on latency |

The trade-off is explicit: a better judge that is 5× slower breaks the conversation. Alan instead keeps the fast judge live and corrects its bias after the interview with the 27B ([[ch:evaluation]]).

## J. Failure scenarios and edge cases

- **Context overflow on the gateway**: the request is rejected (not truncated) → the call fails → retries → breaker. Mitigation: load lanes with enough context; startup validation.
- **Thinking leaks into output**: `<think>` blocks are stripped; JSON repair handles minor syntax damage ([[ch:model-stages]]).
- **Quantization damage**: possible on arithmetic-heavy judgements; the correctness second opinion uses the larger model.
- **Non-determinism across server builds**: repeatable decoding holds on one build; a gateway upgrade can change outputs — `model_identity()` puts the loaded models into the plan-cache key, but not the server build.

## K. Performance analysis

::: fig chart_quant

::: fig chart_bandwidth

::: fig chart_spec

Measured: {{fact:spec_8b}}, {{fact:spec_27b}}; per-turn server time {{fact:spec_turn}}; output agreement {{fact:spec_agree_8b}} for the 8B judge. Methodology: `spec_bench.py` replayed stored calls first, then live interviews ran one at a time. Limitation: one machine, one interview at a time; concurrent load was not re-measured after the change.

## L. Testing and verification

`test_local_gap_fixes.py` covers `fit_num_ctx`; `test_llm_local_controls.py` covers the think flag and other per-call controls; `test_llm_brain_client.py` the request building; `test_amd_runtime.py` the context-window validation. Model quality is verified by the evaluation harness, not unit tests ([[ch:evaluation]]).

## M. Improvements and production considerations

{PROP} Record the gateway build and spec settings in `alan_llm_calls` for reproducibility. {PROP} Measure prefix-cache hit rates (the log mentions "prompt cache hits" for the judge but no rate). {PROP} Try a KV cache in 8-bit to halve its memory on the 16 GB card.

## N. Common misconceptions

::: myth
**"A faster GPU makes decode faster in proportion to its FLOPS."** Decode is bandwidth-bound; FLOPS mostly help prefill.
:::

::: myth
**"Speculative decoding trades accuracy for speed."** With greedy verification the output is identical; Alan's 38/40 and 24/25 agreement checks found tiny differences, attributed to floating-point and batching effects in the server rather than to the algorithm (an engineering inference {INF}).
:::

::: myth
**"JSON mode means correct answers."** It means parseable answers. Correctness is checked separately.
:::

## O. Key takeaways

::: takeaway
1. Prefill is compute-bound (O(n²) attention); decode is bandwidth-bound (one weight read per token).
2. KV cache = 2·L·H<sub>kv</sub>·d·b bytes per token; GQA cuts it by the head-sharing factor.
3. tokens/s ≤ bandwidth ÷ weight bytes; Alan's lanes run at 67–82 % of that ceiling.
4. Q4_K_M ≈ 4.85 bits/weight: an 8B model fits in ~5 GB.
5. Speculative decoding: same output, 2.1–2.3× measured speed-up, no draft model needed.
6. Thinking off, temperature 0 + seed, and JSON schemas make outputs short, repeatable and parseable.
:::

## P. Interview preparation

::: interview
**Q. Estimate the KV cache for an 8B GQA model at 8k context.** ≈ 1.2 GB (worked above). Deeper version with batching: [[q:Q21]].

**Q. Why did speculative decoding help Alan's 27B less than its 8B?** [[q:Q22]].
:::

## Q. Practical laboratory

::: lab Lab 7 — compute and check a decode ceiling
1. Read the live lane's model file size from the gateway's `/api/status` (or the GGUF file on disk).
2. Compute ceiling = 640 GB/s ÷ size.
3. Time a 200-token completion with `curl` to the live lane (`/v1/9070xt/interviewer`, `max_tokens: 200`, temperature 0, a long fixed prompt) and compute tokens/s from the response's `usage`.
4. Expected: measured ≤ ceiling; with speculative decoding on, ratios above the ceiling are possible because several tokens share one weight read.
5. Troubleshooting: include `"chat_template_kwargs": {"enable_thinking": false}` or the reasoning tokens will distort the count.
:::
