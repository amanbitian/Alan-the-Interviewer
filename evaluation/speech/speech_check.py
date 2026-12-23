"""Speech recognition check (PRD gap 5): how much do Buddy's transcripts change
with the Whisper model, and how fast is each on this CPU?

    .venv-win/Scripts/python.exe evaluation/speech/speech_check.py                 # stored interview answers
    .venv-win/Scripts/python.exe evaluation/speech/speech_check.py --folder DIR    # your own samples

--folder: audio files (wav, webm, mp3, m4a) with a same-named .txt holding what
was actually said — record people with different accents reading a short
technical answer to measure word error rate per accent. Without a .txt the
largest model's transcript is the reference (a disagreement rate, not a true
error rate). Everything runs offline from the local model cache.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "my-interview" / "alan.db"
MEDIA = ROOT / "data" / "my-interview" / "media" / "media"
MODELS = ["base.en", "small.en", "distil-small.en", "large-v3-turbo"]
AUDIO = (".wav", ".webm", ".mp3", ".m4a", ".ogg")


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()


def wer(ref: list[str], hyp: list[str]) -> float:
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / len(ref)


def samples(folder: str | None) -> list[tuple[str, Path, str | None]]:
    if folder:
        out = []
        for p in sorted(Path(folder).iterdir()):
            if p.suffix.lower() in AUDIO:
                ref = p.with_suffix(".txt")
                out.append((p.name, p, ref.read_text(encoding="utf-8").strip() if ref.exists() else None))
        return out
    con = sqlite3.connect(DB)
    rows = con.execute("select audio_gcs_path from alan_interview_turns where role='candidate' and audio_gcs_path is not null").fetchall()
    return [(Path(p).name[:24], MEDIA / p, None) for (p,) in rows if (MEDIA / p).exists()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder")
    ap.add_argument("--models", default=",".join(MODELS))
    args = ap.parse_args()
    from faster_whisper import WhisperModel

    sys.path.insert(0, str(ROOT / "backend"))
    from buddy.services.buddy.voice_clone import decode_to_mono   # Buddy's own decoder (16 kHz mono)

    items = samples(args.folder)
    audio = {label: decode_to_mono(path.read_bytes(), 16000) for label, path, _ in items}
    if not items:
        sys.exit("no audio found")
    models = args.models.split(",")
    results: dict[str, dict] = {}
    for name in models:
        model = WhisperModel(name, device="cpu", compute_type="int8")
        out, spent, audio_s = {}, 0.0, 0.0
        for label, path, _ in items:
            t0 = time.time()
            segs, info = model.transcribe(audio[label], language="en", beam_size=1, vad_filter=True)
            out[label] = " ".join(s.text.strip() for s in segs)
            spent += time.time() - t0
            audio_s += info.duration
        results[name] = {"text": out, "secondsPerAudioSecond": round(spent / max(audio_s, 0.1), 3), "audioSeconds": round(audio_s, 1)}
        print(f"{name:>16}: {results[name]['secondsPerAudioSecond']} s per second of audio", flush=True)
    reference_model = models[-1]
    print(f"\nword error vs {'your .txt' if any(r for *_, r in items) else reference_model}:")
    summary = {}
    for name in models:
        errs = []
        for label, _, ref_text in items:
            ref = words(ref_text) if ref_text else words(results[reference_model]["text"][label])
            errs.append(wer(ref, words(results[name]["text"][label])))
        summary[name] = round(sum(errs) / len(errs), 3)
        print(f"{name:>16}: {summary[name] * 100:.1f}%  ({len(errs)} samples)")
    report = ROOT / "evaluation" / "speech" / "speech_check_results.json"
    report.write_text(json.dumps({"summary": summary, "models": results}, indent=1), encoding="utf-8")
    print("\nsaved", report)


if __name__ == "__main__":
    main()
