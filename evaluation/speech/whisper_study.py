"""Which Whisper model should Buddy use? (follow-up to speech_check.py)

    .venv-win/Scripts/python.exe evaluation/speech/whisper_study.py

Every cached model, run exactly as live Buddy runs it (CPU, int8, greedy,
VAD, no conditioning on earlier text), with and without the interview's
vocabulary hint. Test set (evaluation/speech/study_data/):

  guide     your two voice-clone recordings of the guide text (real speech,
            known words; you may have skipped a few, so not a perfect truth)
  tech      14 technical answers spoken in your cloned voice (known words)
  noisy     the same 14 with background noise at 10 dB SNR
  answers   the stored interview answers (words unknown: large-v3 with the
            hint is the reference, so this is agreement, not error)
  silence   3 s of room noise and an empty answer: any words are invented

Measured per model: word error (or disagreement), technical-term recall,
invented words on silence, speed on this CPU (alone and with two interviews
at once), load time and memory. Offline: models come from the local cache.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "evaluation" / "speech" / "study_data"
DB = ROOT / "data" / "my-interview" / "alan.db"
MEDIA = ROOT / "data" / "my-interview" / "media" / "media"
os.environ.setdefault("BUDDY_DATABASE_URL", f"sqlite:///{DB.as_posix()}")
sys.path.insert(0, str(ROOT / "backend"))

MODELS = ["tiny.en", "base.en", "small.en", "distil-small.en", "medium", "large-v3-turbo", "large-v3"]
REFERENCE = "large-v3"
SR = 16000
OPTIONS = {"language": "en", "vad_filter": True, "beam_size": 1, "condition_on_previous_text": False}

TECH = [
    ("I fine-tuned a BERT model with LoRA on our support tickets and tracked precision, recall and F1 in MLflow.",
     ["BERT", "LoRA", "precision", "recall", "F1", "MLflow"], "BERT, LoRA, MLflow, F1, PyTorch, XGBoost, precision, recall"),
    ("For the churn model we used XGBoost with SHAP values, and the AUC went from 0.71 to 0.83.",
     ["churn", "XGBoost", "SHAP", "AUC"], "XGBoost, SHAP, AUC, churn, scikit-learn, LightGBM"),
    ("We ran an A/B test with a two-sided t-test, checked for sample ratio mismatch, and used CUPED to cut variance.",
     ["A/B", "t-test", "sample ratio mismatch", "CUPED", "variance"], "A/B test, t-test, CUPED, p-value, sample ratio mismatch"),
    ("I wrote a window function with ROW_NUMBER over a partition by customer ID, then joined it to the orders table.",
     ["window function", "ROW_NUMBER", "partition by", "customer ID", "orders"], "SQL, ROW_NUMBER, PARTITION BY, LEFT JOIN, CTE"),
    ("Our dashboards are in Looker and Power BI, built on dbt models in Snowflake.",
     ["Looker", "Power BI", "dbt", "Snowflake"], "Looker, Power BI, dbt, Snowflake, Tableau"),
    ("The service is written in Go behind an nginx proxy, with Postgres, Redis for caching and Kafka for events.",
     ["Go", "nginx", "Postgres", "Redis", "Kafka"], "Go, nginx, Postgres, Redis, Kafka, Kubernetes"),
    ("We deploy on Kubernetes with Helm charts, and p99 latency dropped from 450 to 120 milliseconds.",
     ["Kubernetes", "Helm", "p99", "450", "120"], "Kubernetes, Helm, p99, gRPC, Terraform"),
    ("In the function I return true if the stack is empty, otherwise I pop and compare the brackets.",
     ["return true", "stack", "pop", "brackets"], "stack, return true, brackets, O(n)"),
    ("I priced the options with Black-Scholes, hedged the delta daily, and the Sharpe ratio was about 1.4.",
     ["Black-Scholes", "delta", "Sharpe ratio", "1.4"], "Black-Scholes, delta, gamma, Sharpe ratio, VWAP"),
    ("The order book feed comes in over UDP multicast, and we keep the matching engine latency under ten microseconds.",
     ["order book", "UDP multicast", "matching engine", "microseconds"], "order book, UDP multicast, matching engine, FPGA"),
    ("Our north star metric was weekly active teams, and I prioritised the roadmap with RICE scoring.",
     ["north star metric", "weekly active teams", "RICE"], "north star metric, RICE, OKRs, roadmap, PRD"),
    ("I redesigned the onboarding process in Workday and cut time to productivity by three weeks.",
     ["onboarding", "Workday", "time to productivity"], "Workday, onboarding, HRIS, attrition"),
    ("For the client we built a cost model in Excel, ran a MECE issue tree, and found eleven million in savings.",
     ["cost model", "Excel", "MECE", "issue tree", "eleven million"], "MECE, issue tree, Excel, EBITDA"),
    ("I led a team of four engineers and we shipped the migration two weeks ahead of schedule.",
     ["four engineers", "migration", "two weeks"], ""),
]
NUMBER_WORDS = {"0.71": "zero point seven one", "0.83": "zero point eight three", "450": "four hundred fifty",
                "120": "one hundred twenty", "1.4": "one point four"}


# ── text ─────────────────────────────────────────────────────────────────────
def norm(text: str) -> str:
    t = text.lower().replace("_", " ").replace("-", " ").replace("/", " ")
    t = re.sub(r"[^a-z0-9.' ]+", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    return " ".join(t.split())


def words(text: str) -> list[str]:
    return norm(text).split()


def wer(ref: list[str], hyp: list[str]) -> tuple[int, int]:
    """(edits, reference length)"""
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1], len(ref)


def term_found(term: str, hyp: str) -> bool:
    h = " " + norm(hyp).replace(" ", "") + " "
    options = [term] + ([NUMBER_WORDS[term]] if term in NUMBER_WORDS else [])
    return any(norm(o).replace(" ", "") in h for o in options)


# ── data ─────────────────────────────────────────────────────────────────────
def build_dataset() -> list[dict]:
    import httpx

    from buddy.services.buddy.voice_clone import GUIDE_TEXT, decode_to_mono, to_wav

    DATA.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    for wav in sorted((ROOT / "voice" / "voices").glob("*.wav")):
        items.append({"id": f"guide-{wav.stem[:8]}", "set": "guide", "audio": decode_to_mono(wav.read_bytes(), SR),
                      "ref": GUIDE_TEXT, "terms": [], "hint": ""})
    voice = os.environ.get("STUDY_VOICE") or sorted((ROOT / "voice" / "voices").glob("*.wav"))[-1].stem
    rng = np.random.default_rng(7)
    with httpx.Client(base_url="http://127.0.0.1:18095", timeout=300) as c:
        for i, (text, terms, hint) in enumerate(TECH):
            path = DATA / f"tech{i:02d}.wav"
            if not path.exists():
                r = c.post("/synthesize", json={"voiceId": voice, "text": text})
                r.raise_for_status()
                path.write_bytes(r.content)
            clean = decode_to_mono(path.read_bytes(), SR).astype(np.float32)
            items.append({"id": f"tech{i:02d}", "set": "tech", "audio": clean, "ref": text, "terms": terms, "hint": hint})
            # Busy room: low-passed noise at 10 dB below the speech.
            noise = np.convolve(rng.standard_normal(len(clean)), np.ones(6) / 6, mode="same").astype(np.float32)
            noise *= np.sqrt(np.mean(clean ** 2) / max(np.mean(noise ** 2), 1e-12)) / np.sqrt(10)
            noisy = np.clip(clean + noise, -1, 1)
            (DATA / f"tech{i:02d}_noisy.wav").write_bytes(to_wav(noisy, SR))
            items.append({"id": f"tech{i:02d}-noisy", "set": "noisy", "audio": noisy, "ref": text, "terms": terms, "hint": hint})
    from buddy.services.buddy.speech_vocabulary import vocabulary_for_session

    con = sqlite3.connect(DB)
    for sid, path in con.execute("select session_id, audio_gcs_path from alan_interview_turns "
                                 "where role='candidate' and audio_gcs_path is not null order by created_at"):
        f = MEDIA / path
        if not f.exists():
            continue
        audio = decode_to_mono(f.read_bytes(), SR)
        try:
            hint = vocabulary_for_session(sid) or ""
        except Exception:  # noqa: BLE001
            hint = ""
        kind = "answers" if len(audio) > SR * 1.5 else "silence"
        items.append({"id": f"answer-{Path(path).stem[:13]}", "set": kind, "audio": audio, "ref": None, "terms": [], "hint": hint})
    room = (np.convolve(rng.standard_normal(SR * 3), np.ones(6) / 6, mode="same") * 0.003).astype(np.float32)
    items.append({"id": "room-noise-3s", "set": "silence", "audio": room, "ref": "", "terms": [], "hint": ""})
    return items


# ── machine ──────────────────────────────────────────────────────────────────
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
    return pmc.WorkingSetSize / 2 ** 20


def transcribe(model, audio, hint: str) -> str:
    opts = {**OPTIONS, **({"hotwords": hint} if hint else {})}
    segs, _ = model.transcribe(audio, **opts)
    return " ".join(s.text.strip() for s in segs if s.text and s.text.strip()).strip()


def main() -> None:
    import gc

    from faster_whisper import WhisperModel

    items = build_dataset()
    print(f"test set: {len(items)} clips, {sum(len(i['audio']) for i in items) / SR / 60:.1f} min", flush=True)
    results: dict[str, dict] = {}
    for name in MODELS:
        gc.collect()
        before = rss_mb()
        t0 = time.time()
        model = WhisperModel(name, device="cpu", compute_type="int8", local_files_only=True)
        load_s = time.time() - t0
        transcribe(model, np.zeros(SR, dtype=np.float32), "")      # warm-up
        mem = rss_mb() - before
        out: dict[str, dict] = {}
        spent = audio_s = 0.0
        for it in items:
            row = {}
            for mode in ("plain", "hint"):
                if mode == "hint" and not it["hint"]:
                    row[mode] = row["plain"]
                    continue
                t = time.time()
                row[mode] = transcribe(model, it["audio"], it["hint"] if mode == "hint" else "")
                if mode == "plain":
                    spent += time.time() - t
                    audio_s += len(it["audio"]) / SR
            out[it["id"]] = row
        # Two interviews at once: two long clips transcribed in parallel threads.
        pair = [i for i in items if i["set"] == "guide"][:2] or items[:2]
        t = time.time()
        for i in pair:
            transcribe(model, i["audio"], "")
        alone = time.time() - t
        threads = [threading.Thread(target=transcribe, args=(model, i["audio"], "")) for i in pair]
        t = time.time()
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        together = time.time() - t
        results[name] = {"text": out, "loadSeconds": round(load_s, 1), "memoryMb": round(mem),
                         "secondsPerAudioSecond": round(spent / audio_s, 3),
                         "twoAtOnceSlowdown": round(together / alone, 2) if alone else None}
        print(f"{name:>15}: load {load_s:5.1f}s  mem {mem:6.0f} MB  {spent / audio_s:.3f} s/s  2-at-once x{together / alone:.2f}", flush=True)
        del model

    # ── scoring ─────────────────────────────────────────────────────────────
    ref_answers = {it["id"]: results[REFERENCE]["text"][it["id"]]["hint"] for it in items if it["set"] == "answers"}
    summary: dict[str, dict] = {}
    for name in MODELS:
        s: dict[str, dict] = {}
        for mode in ("plain", "hint"):
            m: dict[str, float] = {}
            for subset in ("guide", "tech", "noisy", "answers"):
                e = n = 0
                for it in items:
                    if it["set"] != subset:
                        continue
                    ref = it["ref"] if it["ref"] is not None else ref_answers[it["id"]]
                    d, k = wer(words(ref), words(results[name]["text"][it["id"]][mode]))
                    e, n = e + d, n + k
                m[subset] = round(e / n, 3) if n else None
            for subset in ("tech", "noisy"):
                hits = total = 0
                for it in items:
                    if it["set"] == subset:
                        txt = results[name]["text"][it["id"]][mode]
                        hits += sum(term_found(t, txt) for t in it["terms"])
                        total += len(it["terms"])
                m[f"{subset}Terms"] = round(hits / total, 3)
            m["inventedWords"] = sum(len(words(results[name]["text"][it["id"]][mode])) for it in items if it["set"] == "silence")
            s[mode] = m
        summary[name] = {**s, **{k: results[name][k] for k in ("loadSeconds", "memoryMb", "secondsPerAudioSecond", "twoAtOnceSlowdown")}}
    out = ROOT / "evaluation" / "speech" / "whisper_study_results.json"
    out.write_text(json.dumps({"summary": summary, "models": {k: v["text"] for k, v in results.items()},
                               "items": [{k: v for k, v in it.items() if k != "audio"} for it in items]}, indent=1),
                   encoding="utf-8")
    print("\n" + json.dumps(summary, indent=1))
    print("saved", out)


if __name__ == "__main__":
    main()
