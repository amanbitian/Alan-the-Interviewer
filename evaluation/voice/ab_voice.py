"""A/B the cloned voice under different generation settings.

    voice/.venv-rocm/Scripts/python.exe evaluation/voice/ab_voice.py <voiceId> [out_dir]

Writes one WAV per (variant, sentence), a results.json with timings and simple
measurements, and listen.html (audio embedded) to compare by ear.
Measurements: real-time factor; pitch movement (std of F0 in semitones: low
values sound flat/robotic); share of energy above 4 kHz (low values sound muffled).
"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
from pathlib import Path

import httpx
import librosa
import numpy as np
import soundfile as sf

SERVER = "http://127.0.0.1:18095"
SENTENCES = [
    "Today is Monday.",
    "Hi, welcome to your interview. Let's start with your most recent project.",
    "Interesting. What would you do differently if you built it again?",
]
VARIANTS = {
    "A_current": {"steps": 6, "reference": "raw"},
    "B_steps10": {"steps": 10, "reference": "raw"},
    "C_steps10_clean": {"steps": 10, "reference": "clean"},
    "D_clean_natural": {"steps": 10, "reference": "clean", "cfgWeight": 0.3, "exaggeration": 0.6},
    "E_clean_calm": {"steps": 10, "reference": "clean", "temperature": 0.65},
}


def measure(samples: np.ndarray, rate: int) -> dict:
    f0, voiced, _ = librosa.pyin(samples, fmin=60, fmax=400, sr=rate, frame_length=1024)
    f0 = f0[voiced & ~np.isnan(f0)]
    semis = 12 * np.log2(f0 / np.median(f0)) if f0.size else np.zeros(1)
    spec = np.abs(np.fft.rfft(samples)) ** 2
    freqs = np.fft.rfftfreq(len(samples), 1 / rate)
    return {
        "pitchMovementSemitones": round(float(np.std(semis)), 2),
        "highBandShare": round(float(spec[freqs > 4000].sum() / max(spec.sum(), 1e-12)), 4),
    }


def main() -> None:
    voice_id = sys.argv[1]
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "data/voice-ab")
    out.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=SERVER, timeout=300) as c:
        for _ in range(120):
            try:
                if c.get("/health").json().get("ready"):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(2)
        else:
            sys.exit("voice server not ready")
        results = []
        for name, opts in VARIANTS.items():
            for i, text in enumerate(SENTENCES):
                t0 = time.time()
                r = c.post("/synthesize", json={"voiceId": voice_id, "text": text, **opts})
                r.raise_for_status()
                wall = time.time() - t0
                samples, rate = sf.read(io.BytesIO(r.content), dtype="float32")
                (out / f"{name}_{i}.wav").write_bytes(r.content)
                row = {"variant": name, "sentence": i, "audioS": round(len(samples) / rate, 2),
                       "synthS": round(wall, 2), **measure(samples, rate)}
                results.append(row)
                print(json.dumps(row), flush=True)
    (out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    write_page(out, results)


def write_page(out: Path, results: list[dict]) -> None:
    rows = []
    for name in VARIANTS:
        mine = [r for r in results if r["variant"] == name]
        pitch = np.mean([r["pitchMovementSemitones"] for r in mine])
        cells = "".join(
            f'<td><audio controls preload="none" src="data:audio/wav;base64,'
            f'{base64.b64encode((out / f"{name}_{r["sentence"]}.wav").read_bytes()).decode()}"></audio>'
            f'<div class="m">{r["audioS"]} s audio · made in {r["synthS"]} s</div></td>'
            for r in mine
        )
        rows.append(f"<tr><th>{name}<div class='m'>{json.dumps(VARIANTS[name])}<br>pitch movement {pitch:.2f} st</div></th>{cells}</tr>")
    heads = "".join(f"<th>{t}</th>" for t in SENTENCES)
    (out / "listen.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Voice A/B</title><style>"
        "body{font:14px system-ui;margin:16px;background:#fff;color:#222}table{border-collapse:collapse}"
        "td,th{border:1px solid #ddd;padding:8px;vertical-align:top;text-align:left}.m{color:#666;font-size:12px;font-weight:normal}"
        "audio{width:240px}</style><h2>Cloned voice: settings compared</h2>"
        f"<table><tr><th>Variant</th>{heads}</tr>{''.join(rows)}</table>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
