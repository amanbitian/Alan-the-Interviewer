"""Data charts (matplotlib -> inline SVG). Every chart states whether its values are
measured, simulated, estimated or illustrative, and where they come from."""
from __future__ import annotations

import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from figures import fig  # noqa: E402

plt.rcParams.update({
    "svg.fonttype": "none", "font.family": ["Segoe UI", "Arial", "sans-serif"], "font.size": 9,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#e2e8f0",
    "grid.linewidth": 0.6, "axes.edgecolor": "#94a3b8", "axes.titlesize": 10, "axes.titleweight": "bold",
    "legend.frameon": False, "legend.fontsize": 8.5, "xtick.color": "#334155", "ytick.color": "#334155",
})
C = ["#2563eb", "#0f766e", "#b45309", "#7c3aed", "#b91c1c", "#64748b"]


def _svg(f) -> str:
    buf = io.StringIO()
    f.savefig(buf, format="svg", bbox_inches="tight")
    plt.close(f)
    s = buf.getvalue()
    s = s[s.index("<svg"):]
    # Responsive width.
    import re
    s = re.sub(r'width="([\d.]+)pt" height="([\d.]+)pt"', lambda m: f'width="100%" style="max-width:{float(m.group(1)) * 1.33:.0f}px"', s, count=1)
    return s


def _bars(ax, labels, series, names, colors=None, fmt="{:g}", horizontal=False):
    n = len(series)
    w = 0.8 / n
    for i, (vals, name) in enumerate(zip(series, names)):
        xs = [x + (i - (n - 1) / 2) * w for x in range(len(labels))]
        bars = (ax.barh if horizontal else ax.bar)(xs, vals, w * 0.95, label=name, color=(colors or C)[i % len(C)])
        for b, v in zip(bars, vals):
            if horizontal:
                ax.text(b.get_width(), b.get_y() + b.get_height() / 2, " " + fmt.format(v), va="center", fontsize=8)
            else:
                ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(v), ha="center", va="bottom", fontsize=8)
    (ax.set_yticks if horizontal else ax.set_xticks)(range(len(labels)))
    (ax.set_yticklabels if horizontal else ax.set_xticklabels)(labels)


@fig("chart_backoff", "Retry schedules: job backoff vs LLM call backoff",
     "Left: delay before retry n of a durable job is backoff·2^(n−1) (queues.execute_job); claim extraction uses 5 s and "
     "3 attempts, post-session 10 s and 2 attempts. Right: an LLM call retry waits 200·2^n ms plus up to 100 ms of random "
     "jitter (BrainLlmClient._call_with_retry); the band shows the jitter range. Values are computed from the code constants.",
     "Computed from backend/alan/queues.py and brain_llm_client.py constants (exact, not measured)")
def _backoff():
    f, (a, b) = plt.subplots(1, 2, figsize=(7.6, 2.6))
    for base, att, name, c in ((5, 3, "claim extraction (5 s, 3 attempts)", C[0]), (10, 2, "post-session (10 s, 2 attempts)", C[2])):
        xs = list(range(1, att))
        a.plot(xs, [base * 2 ** (n - 1) for n in xs], "o-", color=c, label=name)
        for x in xs:
            a.annotate(f"{base * 2 ** (x - 1)} s", (x, base * 2 ** (x - 1)), textcoords="offset points", xytext=(4, 4), fontsize=8)
    a.set_xlabel("failed attempt n"); a.set_ylabel("delay before next try (s)"); a.set_title("Durable jobs"); a.legend(loc="upper left")
    a.set_xticks([1, 2]); a.set_ylim(0, 25); a.set_xlim(0.7, 2.5)
    xs = [0, 1, 2]
    lo = [200 * 2 ** n for n in xs]
    hi = [200 * 2 ** n + 100 for n in xs]
    b.fill_between(xs, lo, hi, color=C[3], alpha=0.25, label="jitter range")
    b.plot(xs, lo, "o-", color=C[3], label="200·2ⁿ ms")
    b.set_xticks(xs); b.set_xlabel("retry index n"); b.set_ylabel("sleep (ms)"); b.set_title("LLM call (retriable 5xx / 429 / network)")
    b.legend(loc="upper left")
    return _svg(f)


@fig("chart_spec", "Speculative decoding on the dual GPUs (measured)",
     "Throughput before and after enabling llama.cpp speculative decoding without a separate draft model. The 8B used "
     "n-gram drafting (`ngram-mod`), the 27B its embedded multi-token-prediction head (`draft-mtp`). Agreement with the "
     "non-speculative output: 38 of 40 judgements and 24 of 25 outputs unchanged.",
     "log.md Round 6e (spec_bench.py on stored calls; live interviews one at a time) — MEASURED")
def _spec_chart():
    f, (a, b) = plt.subplots(1, 2, figsize=(7.6, 2.5))
    _bars(a, ["8B live judge", "27B background"], [[87, 32], [200, 68]], ["before", "after"], fmt="{:g}")
    a.set_ylabel("tokens / s"); a.set_title("Decode throughput"); a.legend()
    _bars(b, ["turn p50", "turn p95", "judge", "27B rescore"], [[2.4, 3.5, 2.41, 1.86], [1.49, 2.5, 1.37, 1.02]], ["before", "after"], fmt="{:g}")
    b.set_ylabel("seconds"); b.set_title("Latency per turn / call"); b.legend()
    return _svg(f)


@fig("chart_quant", "Weight memory of an 8B and a 27B model by number format",
     "Bytes = parameters × bits per weight ÷ 8. Q4_K_M averages about 4.85 bits per weight (block scales included). "
     "8.2 B parameters for Qwen3-8B is the public model card value; 27 B is taken from the background model's name. "
     "KV cache and activations come on top. VRAM lines are vendor specifications.",
     "Calculated — ESTIMATE (assumptions in the caption)")
def _quant():
    fmts = [("FP16", 16), ("Q8_0", 8.5), ("Q6_K", 6.56), ("Q4_K_M", 4.85)]
    f, ax = plt.subplots(figsize=(7.6, 2.6))
    labels = [n for n, _ in fmts]
    s8 = [8.2 * b / 8 for _, b in fmts]
    s27 = [27 * b / 8 for _, b in fmts]
    _bars(ax, labels, [s8, s27], ["8.2 B params", "27 B params"], fmt="{:.1f}")
    ax.axhline(16, color=C[4], ls="--", lw=1, label="RX 9070 XT: 16 GB")
    ax.axhline(32, color=C[3], ls="--", lw=1, label="R9700: 32 GB")
    ax.set_ylabel("GB of weights"); ax.legend(loc="upper right")
    return _svg(f)


@fig("chart_bandwidth", "Decode speed vs the memory-bandwidth ceiling",
     "Each decode step reads every weight once, so tokens/s ≤ bandwidth ÷ weight bytes. Ceiling bars use 640 GB/s (vendor "
     "specification for both cards) and the Q4_K_M sizes from the previous figure. Measured bars are without speculative "
     "decoding. The 8B reaches about 68 % of its ceiling, the 27B about 82 %.",
     "Ceiling: ESTIMATE; measured: log.md Round 6e — MEASURED")
def _bw():
    f, ax = plt.subplots(figsize=(7.6, 2.4))
    ceil = [640 / (8.2 * 4.85 / 8), 640 / (27 * 4.85 / 8)]
    _bars(ax, ["Qwen3-8B on RX 9070 XT", "27B on R9700"], [ceil, [87, 32]], ["ceiling (estimate)", "measured"], fmt="{:.0f}",
          colors=["#cbd5e1", C[0]])
    ax.set_ylabel("tokens / s"); ax.legend()
    return _svg(f)


@fig("chart_eval_runs", "Dataset run 1 vs run 2: answer-level agreement with labels",
     "1,215 answers from 77 candidates graded by Alan's real evaluator code and compared with the workbook's labels. Higher "
     "is better for Spearman, exact and within-1; lower is better for MAE. Run 2 adds the six optimisations of Round 6 "
     "(re-scoring on the 27B among them).",
     "log.md Round 6 (grader replay) — MEASURED on a synthetic labelled dataset")
def _evalruns():
    f, (a, b) = plt.subplots(1, 2, figsize=(7.6, 2.6), gridspec_kw={"width_ratios": [3, 1.3]})
    _bars(a, ["Spearman", "exact", "within-1", "good vs weak"], [[0.624, 0.354, 0.834, 0.741], [0.731, 0.523, 0.943, 0.807]],
          ["run 1", "run 2"], fmt="{:.2f}")
    a.set_ylim(0, 1.08); a.set_title("Agreement (higher is better)"); a.legend(loc="upper left")
    _bars(b, ["MAE"], [[0.87], [0.54]], ["run 1", "run 2"], fmt="{:.2f}")
    b.set_title("Error (lower)"); b.set_ylim(0, 1.0)
    return _svg(f)


@fig("chart_combine", "Why the final score is 0.4 × live + 0.6 × background",
     "Mean signed error (score − label) per candidate group on run 2's stored scores. The live 8B judge sees the "
     "conversation and is lenient on weak candidates (+0.44); the context-free 27B is unbiased (0.00). The old rounded mean "
     "added bias; the weighted, unrounded blend brings the weak-candidate bias to +0.09. Values other than those three are "
     "not reported in the log and are not shown.",
     "log.md Rounds 6b and 6d — MEASURED")
def _combine():
    f, ax = plt.subplots(figsize=(7.6, 2.3))
    names = ["live 8B judge", "27B re-scorer", "old: rounded mean", "new: 0.4·live + 0.6·27B"]
    vals = [0.44, 0.00, 0.40, 0.09]
    bars = ax.barh(names, vals, color=[C[2], C[1], "#94a3b8", C[0]])
    for bb, v in zip(bars, vals):
        ax.text(v + 0.01, bb.get_y() + bb.get_height() / 2, f"+{v:.2f}", va="center", fontsize=8.5)
    ax.axvline(0, color="#334155", lw=0.8); ax.set_xlim(-0.05, 0.55); ax.invert_yaxis()
    ax.set_xlabel("bias on weak and middling candidates (score − label)")
    return _svg(f)


@fig("chart_bank_bar", "Question-bank verdicts after recalibration (bar 3.3, band 0.3)",
     "Run 2's 69 question-bank candidates rescored offline. Each bar is the number of candidates in an outcome; the dark part "
     "is how many of them the workbook labels as a pass. One labelled pass falls below the bar (at the earlier 3.5 bar "
     "there were none, but more false automatic passes); borderline passes go to a recruiter.",
     "log.md Round 6d — MEASURED (offline rescoring of stored scores)")
def _bank():
    f, ax = plt.subplots(figsize=(7.6, 2.3))
    outs = ["automatic pass\n(≥ 3.6)", "borderline pass\n(3.3–3.6) → recruiter", "fail\n(< 3.3)"]
    tot, lab = [19, 25, 25], [15, 18, 1]
    ax.bar(outs, tot, color="#cbd5e1", label="candidates")
    ax.bar(outs, lab, color=C[1], label="labelled pass")
    for i, (t, l) in enumerate(zip(tot, lab)):
        ax.text(i, t + 0.4, f"{l} of {t}", ha="center", fontsize=8.5)
    ax.set_ylabel("candidates"); ax.legend(); ax.set_ylim(0, 30)
    return _svg(f)


@fig("chart_hire_bar", "Hire bar per target level (BAR_TABLE)",
     "The weighted score (1–5) needed for each hire level. The same score means less at a higher level: 3.5 is a Lean Hire "
     "at L4 but a Lean No Hire at L5 and No Hire at L6. Downgrades (core dimension < 3 at L4+, coding < 3, integrity red flag) "
     "apply after this lookup.",
     "tech/constants.py BAR_TABLE (exact values)")
def _hire():
    levels = ["L3", "L4", "L5", "L6"]
    table = {"L3": [(4.3, "strong_hire"), (3.7, "strong_hire"), (3.2, "hire"), (2.7, "lean_hire"), (0.0, "no_hire")],
             "L4": [(4.3, "strong_hire"), (3.7, "hire"), (3.2, "lean_hire"), (2.7, "lean_no_hire"), (0.0, "no_hire")],
             "L5": [(4.3, "strong_hire"), (3.7, "hire"), (3.2, "lean_no_hire"), (2.7, "no_hire"), (0.0, "no_hire")],
             "L6": [(4.5, "strong_hire"), (4.0, "hire"), (3.5, "lean_no_hire"), (3.0, "no_hire"), (0.0, "no_hire")]}
    col = {"strong_hire": "#047857", "hire": "#34d399", "lean_hire": "#fde68a", "lean_no_hire": "#fdba74", "no_hire": "#fca5a5"}
    f, ax = plt.subplots(figsize=(7.6, 2.7))
    for i, lv in enumerate(levels):
        rows = sorted(table[lv])
        for j, (lo, name) in enumerate(rows):
            hi = rows[j + 1][0] if j + 1 < len(rows) else 5.0
            lo2 = max(lo, 1.0)
            if hi <= lo2:
                continue
            ax.barh(i, hi - lo2, left=lo2, color=col[name], edgecolor="white")
            if hi - lo2 >= 0.45:
                ax.text((lo2 + hi) / 2, i, name.replace("_", " "), ha="center", va="center", fontsize=7.5)
    ax.set_yticks(range(4)); ax.set_yticklabels(levels); ax.set_xlim(1, 5); ax.set_xlabel("weighted score")
    ax.axvline(3.5, color="#334155", ls=":", lw=1); ax.text(3.52, 3.45, "score 3.5", fontsize=8)
    ax.grid(axis="y", visible=False)
    return _svg(f)
