"""Whisper model study: accuracy, technical terms, hallucination, speed, memory
and two-interviews-at-once, for every model cached on this PC, with and
without the interview's vocabulary hints — the way live Alan calls it
(CPU, int8, beam 1, silence filter, no conditioning on previous text).

    .venv-win/Scripts/python.exe evaluation/speech/whisper_study.py [--build]

Test audio (evaluation/speech/study_data/):
* real_guide_*      your two voice-clone recordings; you read the fixed guide
                    text, so the words are known (you may have skipped a few)
* synth_*           technical answers spoken in your cloned voice (exact
                    words known), each also with café-level noise (_noisy)
* real_answer_*     the stored interview answers; no human transcript, so the
                    largest model with hints is the reference (agreement only)

Runs offline from the local model cache.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
DATA = ROOT / "evaluation" / "speech" / "study_data"
OUT = ROOT / "evaluation" / "speech" / "whisper_study_results.json"
DB = ROOT / "data" / "my-interview" / "alan.db"
MEDIA = ROOT / "data" / "my-interview" / "media" / "media"
VOICE_DIR = ROOT / "voice" / "voices"
VOICE_ID = "d0c78815-531f-4f38-887d-52873db229c6"
MODELS = ["tiny.en", "base.en", "distil-small.en", "small.en", "medium", "large-v3-turbo", "large-v3"]
SR = 16000

# (id, text, key terms that must survive, the vocabulary an interview plan for that role would carry)
SYNTH = [
    ("ds1", "I trained a gradient boosted model with XGBoost and tuned it with Optuna, then checked calibration with a reliability curve.",
     ["XGBoost", "Optuna", "calibration"], "XGBoost, Optuna, LightGBM, scikit-learn, calibration, AUC"),
    ("ds2", "For the A/B test we used CUPED to reduce variance and a two-sided t-test with a five percent significance level.",
     ["CUPED", "t-test", "variance"], "CUPED, A/B test, t-test, p-value, Bayesian, uplift"),
    ("ml1", "We fine-tuned a LLaMA model with LoRA adapters, served it with vLLM, and tracked hallucinations with RAGAS.",
     ["LLaMA", "LoRA", "vLLM", "RAGAS"], "LLaMA, LoRA, vLLM, RAGAS, PyTorch, Hugging Face, RAG"),
    ("ml2", "The embedding index lived in FAISS and we re-ranked candidates with a cross-encoder before the LLM call.",
     ["FAISS", "cross-encoder", "LLM"], "FAISS, embeddings, cross-encoder, LLM, retrieval"),
    ("sql1", "I wrote a window function with DENSE_RANK partitioned by department to get the second highest salary.",
     ["window function", "DENSE_RANK", "partitioned"], "SQL, window function, DENSE_RANK, ROW_NUMBER, CTE"),
    ("sql2", "The dashboard in Looker read from a dbt model on Snowflake, refreshed every hour by Airflow.",
     ["Looker", "dbt", "Snowflake", "Airflow"], "Looker, dbt, Snowflake, Airflow, BigQuery, Tableau"),
    ("be1", "Our Kafka consumers wrote to PostgreSQL, and we made the handler idempotent with an outbox table.",
     ["Kafka", "PostgreSQL", "idempotent", "outbox"], "Kafka, PostgreSQL, Redis, idempotent, outbox, gRPC"),
    ("be2", "We moved the service to Kubernetes, added a Redis cache, and cut p99 latency from 800 to 250 milliseconds.",
     ["Kubernetes", "Redis", "p99", "800", "250"], "Kubernetes, Redis, p99, Docker, Terraform"),
    ("code1", "I would use a hash map from value to index, so the lookup is O of one and the whole pass is O of n.",
     ["hash map", "index", "O of n"], "hash map, two pointers, O of n, binary search"),
    ("code2", "Return true if the course graph has no cycle; I would run a topological sort with Kahn's algorithm.",
     ["return true", "topological sort", "Kahn's"], "topological sort, Kahn's algorithm, DFS, BFS, graph"),
    ("qt1", "The strategy hedged delta with futures and we measured the Sharpe ratio net of slippage on tick data.",
     ["delta", "futures", "Sharpe", "slippage"], "delta, gamma, futures, Sharpe ratio, VWAP, slippage"),
    ("pm1", "I prioritised with RICE, defined the north star metric as weekly active teams, and ran the launch with a PRD.",
     ["RICE", "north star", "PRD"], "RICE, OKR, north star metric, PRD, roadmap"),
    ("hr1", "As an HR business partner I ran the performance calibration and rolled out a new HRIS on Workday.",
     ["HR business partner", "calibration", "HRIS", "Workday"], "HRIS, Workday, calibration, onboarding, attrition"),
    ("cn1", "In the cost transformation project we built a zero-based budget and found twelve percent savings in procurement.",
     ["zero-based budget", "twelve percent", "procurement"], "zero-based budgeting, procurement, EBITDA, synergies"),
]


# ── text measures ────────────────────────────────────────────────────────────
NUM = {"zero": "0", "one": "1", "two": "2", "five": "5", "twelve": "12", "eight hundred": "800", "two hundred fifty": "250"}


def words(text: str) -> list[str]:
    t = text.lower().replace("-", " ").replace("/", " ")
    t = re.sub(r"(\d),(\d)", r"\1\2", t)
    return re.sub(r"[^a-z0-9' ]+", " ", t).split()


def wer_counts(ref: list[str], hyp: list[str]) -> tuple[int, int, int, int]:
    """(substitutions, deletions, insertions, ref length) by edit distance."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    i, j, s, dl, ins = n, m, 0, 0, 0
    while i > 0 or j > 0:
        if i > 0 and j > 0 and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            s += ref[i - 1] != hyp[j - 1]
            i, j = i - 1, j - 1
        elif i > 0 and d[i][j] == d[i - 1][j] + 1:
            dl, i = dl + 1, i - 1
        else:
            ins, j = ins + 1, j - 1
    return s, dl, ins, n


def term_hit(term: str, text: str) -> bool:
    norm = lambda x: " ".join(words(x)).replace("'", "")  # noqa: E731
    t, h = norm(term), norm(text)
    variants = {t, t.replace(" ", ""), {"o of n": "o(n)", "twelve percent": "12 percent"}.get(t, t)}
    hh = h.replace(" ", "")
    return any(v and (v in h or v.replace(" ", "") in hh) for v in variants) or (t == "twelve percent" and "12" in h)


def rss_mb() -> float:
    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.WorkingSetSize / 2**20


# ── data ─────────────────────────────────────────────────────────────────────
def build() -> None:
    import httpx
    from alan.services.alan import voice_clone as vc

    DATA.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    for p in VOICE_DIR.glob("*.wav"):
        x, rate = sf.read(str(p), dtype="float32", always_2d=False)
        sf.write(str(DATA / f"real_guide_{p.stem[:8]}.wav"), x, rate)
        (DATA / f"real_guide_{p.stem[:8]}.txt").write_text(vc.GUIDE_TEXT, encoding="utf-8")
    c = httpx.Client(base_url="http://127.0.0.1:18095", timeout=180)
    for sid, text, terms, hint in SYNTH:
        r = c.post("/synthesize", json={"voiceId": VOICE_ID, "text": text})
        r.raise_for_status()
        (DATA / f"synth_{sid}.wav").write_bytes(r.content)
        x, rate = sf.read(str(DATA / f"synth_{sid}.wav"), dtype="float32", always_2d=False)
        # café-level background: pink-ish noise at 10 dB below the speech
        white = rng.standard_normal(len(x)).astype(np.float32)
        pink = np.convolve(white, np.ones(8, dtype=np.float32) / 8, mode="same")
        speech_rms = float(np.sqrt(np.mean(x ** 2)) or 1e-4)
        noise = pink / (np.sqrt(np.mean(pink ** 2)) or 1) * speech_rms * 10 ** (-10 / 20)
        sf.write(str(DATA / f"synth_{sid}_noisy.wav"), np.clip(x + noise, -1, 1), rate)
        for suffix in ("", "_noisy"):
            (DATA / f"synth_{sid}{suffix}.json").write_text(json.dumps({"text": text, "terms": terms, "hint": hint}), encoding="utf-8")
        print("built", sid, flush=True)


def items() -> list[dict]:
    from alan.services.alan import voice_clone as vc

    out = []
    for p in sorted(DATA.glob("real_guide_*.wav")):
        out.append({"id": p.stem, "kind": "real_known", "audio": vc.decode_to_mono(p.read_bytes(), SR),
                    "ref": p.with_suffix(".txt").read_text(encoding="utf-8"), "terms": [], "hint": None})
    for p in sorted(DATA.glob("synth_*.wav")):
        meta = json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
        out.append({"id": p.stem, "kind": "synth_noisy" if p.stem.endswith("_noisy") else "synth_clean",
                    "audio": vc.decode_to_mono(p.read_bytes(), SR), "ref": meta["text"], "terms": meta["terms"], "hint": meta["hint"]})
    con = sqlite3.connect(DB)
    rows = con.execute("select session_id, audio_gcs_path from alan_interview_turns where role='candidate' and audio_gcs_path is not null").fetchall()
    hint_cache: dict[str, str | None] = {}
    os.environ.setdefault("ALAN_DATABASE_URL", f"sqlite:///{DB.as_posix()}")
    from alan.services.alan.speech_vocabulary import vocabulary_hint

    for sid, path in rows:
        if sid not in hint_cache:
            plan = con.execute("select plan_json from alan_interview_plans where session_id=?", (sid,)).fetchone()
            hint_cache[sid] = vocabulary_hint(json.loads(plan[0])) if plan else None
        f = MEDIA / path
        if f.exists():
            out.append({"id": "real_answer_" + Path(path).stem[:13], "kind": "real_answer", "audio": vc.decode_to_mono(f.read_bytes(), SR),
                        "ref": None, "terms": [], "hint": hint_cache[sid]})
    return out


# ── run ──────────────────────────────────────────────────────────────────────
OPTIONS = {"language": "en", "vad_filter": True, "beam_size": 1, "condition_on_previous_text": False}


def transcribe(model, audio, hint):
    segs, info = model.transcribe(audio, **({**OPTIONS, "hotwords": hint} if hint else OPTIONS))
    return " ".join(s.text.strip() for s in segs if s.text and s.text.strip()).strip(), info.duration


def run() -> None:
    from faster_whisper import WhisperModel

    data = items()
    total_audio = sum(len(i["audio"]) for i in data) / SR
    print(f"{len(data)} clips, {total_audio:.0f} s of audio", flush=True)
    results = {"clips": [{k: i[k] for k in ("id", "kind", "ref", "terms", "hint")} for i in data], "models": {}}
    longest = max(data, key=lambda i: len(i["audio"]) if i["kind"] != "real_known" else 0)
    for name in MODELS:
        before = rss_mb()
        t0 = time.time()
        model = WhisperModel(name, device="cpu", compute_type="int8", local_files_only=True)
        load_s = time.time() - t0
        transcribe(model, data[0]["audio"][: SR * 2], None)                 # warm-up
        mem = rss_mb() - before
        rec = {"loadSeconds": round(load_s, 2), "memoryMB": round(mem), "text": {}, "textHint": {}}
        spent = {"plain": 0.0, "hint": 0.0}
        for it in data:
            for mode, key in (("plain", "text"), ("hint", "textHint")):
                if mode == "hint" and not it["hint"]:
                    rec[key][it["id"]] = rec["text"][it["id"]]
                    continue
                t1 = time.time()
                rec[key][it["id"]], _ = transcribe(model, it["audio"], it["hint"] if mode == "hint" else None)
                spent[mode] += time.time() - t1
        rec["secondsPerAudioSecond"] = round(spent["plain"] / total_audio, 4)
        # two interviews at once: the same 20-ish second answer twice in parallel
        clip = longest["audio"][: SR * 20]
        t1 = time.time()
        transcribe(model, clip, None)
        single = time.time() - t1
        done: list[float] = []

        def one():
            t = time.time()
            transcribe(model, clip, None)
            done.append(time.time() - t)

        threads = [threading.Thread(target=one) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        rec["answer20sSeconds"] = round(single, 2)
        rec["answer20sTwoAtOnceSeconds"] = round(max(done), 2)
        results["models"][name] = rec
        print(f"{name:>16}: load {load_s:.1f}s, mem +{mem:.0f} MB, {rec['secondsPerAudioSecond']} s/s, "
              f"20 s answer {single:.2f}s alone / {max(done):.2f}s two at once", flush=True)
        del model
    OUT.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print("saved", OUT)


def analyse() -> dict:
    r = json.loads(OUT.read_text(encoding="utf-8"))
    clips = {c["id"]: c for c in r["clips"]}
    ref_model = "large-v3"
    table = {}
    for name, rec in r["models"].items():
        row = {"memoryMB": rec["memoryMB"], "loadSeconds": rec["loadSeconds"], "speed": rec["secondsPerAudioSecond"],
               "answer20s": rec["answer20sSeconds"], "answer20sTwo": rec["answer20sTwoAtOnceSeconds"]}
        for mode, key in (("plain", "text"), ("hint", "textHint")):
            agg: dict[str, list] = {}
            terms_hit = terms_total = 0
            for cid, c in clips.items():
                hyp = words(rec[key][cid])
                if c["ref"] is not None:
                    s, d, ins, n = wer_counts(words(c["ref"]), hyp)
                    agg.setdefault(c["kind"], []).append((s + d + ins, n, ins))
                    for t in c["terms"]:
                        terms_total += 1
                        terms_hit += term_hit(t, rec[key][cid])
                else:
                    ref = words(r["models"][ref_model]["textHint"][cid])
                    s, d, ins, n = wer_counts(ref, hyp)
                    agg.setdefault("real_answer", []).append((s + d + ins, max(n, 1), ins))
            for kind, vals in agg.items():
                row[f"{mode}:{kind}"] = round(sum(v[0] for v in vals) / max(1, sum(v[1] for v in vals)), 3)
            row[f"{mode}:terms"] = round(terms_hit / terms_total, 3) if terms_total else None
        table[name] = row
    return table


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--analyse-only", action="store_true")
    args = ap.parse_args()
    if args.build:
        build()
    if not args.analyse_only:
        run()
    table = analyse()
    (OUT.with_name("whisper_study_table.json")).write_text(json.dumps(table, indent=1), encoding="utf-8")
    for name, row in table.items():
        print(name, json.dumps(row))


if __name__ == "__main__":
    main()
