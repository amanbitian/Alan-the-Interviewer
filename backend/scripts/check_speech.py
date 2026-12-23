"""Measure local speech recognition on this machine. No GPU, no LLM, no browser.

    cd backend
    ../.venv/bin/python -m scripts.check_speech                 # macOS: speaks a test clip with `say`
    ../.venv/bin/python -m scripts.check_speech answer.webm ...  # any audio file(s) a browser could record

Prints, per clip: its length, how long recognition took, and the text. Uses the
same service the interview uses (`SpeechToTextService`), so the Whisper model,
device and thread settings come from `.env` exactly as they do on a real turn.

To try the vocabulary hint (BUDDY_WHISPER_VOCABULARY) before switching it on,
give the names to expect, or a session whose interview plan supplies them. Each
clip is then recognised twice and both texts are printed:

    ../.venv/bin/python -m scripts.check_speech --vocabulary "Kafka, Kubernetes, PostgreSQL" answer.webm
    ../.venv/bin/python -m scripts.check_speech --session <session id> ../data/media/<session id>/utterances/*

The first run with a model that is not in the local cache downloads it.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SAMPLE_TEXT = (
    "In my last role I owned the settlement pipeline. We consumed payment events from Kafka, "
    "deduplicated them with an idempotency key stored in Postgres, and wrote the ledger entries "
    "inside one transaction."
)

_MIME_BY_SUFFIX = {
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".aiff": "audio/aiff",
}


def _say_clip(directory: Path) -> Path | None:
    """A spoken test clip from the macOS `say` command; None elsewhere."""
    if sys.platform != "darwin" or not shutil.which("say"):
        return None
    path = directory / "sample.wav"
    subprocess.run(["say", "-o", str(path), "--data-format=LEI16@16000", SAMPLE_TEXT], check=True)
    return path


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.check_speech",
        description="Measure local speech recognition, and optionally compare it with a vocabulary hint.",
    )
    parser.add_argument("clips", nargs="*", help="audio files; none = a spoken test clip (macOS only)")
    parser.add_argument("--vocabulary", metavar="NAMES", help='comma-separated names to expect, e.g. "Kafka, Kubernetes"')
    parser.add_argument("--session", metavar="ID", help="take the names from this session's interview plan")
    return parser.parse_args(argv)


def _vocabulary(args: argparse.Namespace) -> tuple[str | None, int]:
    """(hint or None, exit code — non-zero when the hint that was asked for cannot be had)."""
    parts: list[str] = []
    if args.session:
        from buddy.services.buddy.speech_vocabulary import session_plan_vocabulary

        try:
            from_plan = session_plan_vocabulary(args.session)
        except Exception as err:  # noqa: BLE001
            print(f"Could not read the interview plan of session {args.session!r}: {err}")
            return None, 2
        if not from_plan:
            print(f"Session {args.session!r} has no interview plan, or its plan names nothing to expect.")
            return None, 2
        parts.append(from_plan)
    if args.vocabulary and args.vocabulary.strip():
        parts.append(args.vocabulary.strip())
    return (", ".join(parts) or None), 0


def main(argv: list[str]) -> int:
    args = _parse(argv)
    # This script is about Whisper: use it even if `.env` pins the browser.
    if os.environ.get("BUDDY_STT_PROVIDER", "").strip().lower() in ("", "client"):
        os.environ["BUDDY_STT_PROVIDER"] = "auto"

    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    if not SpeechToTextService.is_whisper_installed():
        print('faster-whisper is not installed. Install it with: pip install -e ".[dev,whisper]"')
        return 2

    vocabulary, problem = _vocabulary(args)
    if problem:
        return problem

    with tempfile.TemporaryDirectory(prefix="buddy-speech-check-") as tmp:
        clips = [Path(a) for a in args.clips]
        if not clips:
            sample = _say_clip(Path(tmp))
            if sample is None:
                print("Pass one or more audio files (this platform has no `say` command to make a test clip).")
                return 2
            clips = [sample]
            print(f'Test clip says: "{SAMPLE_TEXT}"\n')

        stt = SpeechToTextService()
        t0 = time.time()
        stt.warm_up(background=False)
        status = stt.status()
        if status["modelError"]:
            print(f"Whisper model {status['model']!r} failed to load: {status['modelError']}")
            return 1
        print(
            f"model={status['model']} device={status['device']} "
            f"load={status['modelLoadMs']} ms (warm-up total {int((time.time() - t0) * 1000)} ms)"
        )
        if vocabulary:
            print(f"vocabulary hint: {vocabulary}")
        print()

        failed = 0
        for clip in clips:
            if not clip.is_file():
                print(f"{clip}: not a file")
                failed += 1
                continue
            mime = _MIME_BY_SUFFIX.get(clip.suffix.lower(), "audio/webm")
            audio = clip.read_bytes()
            out = stt.transcribe(audio, mime)
            if out is None:
                print(f"{clip.name}: recognition failed (see the [BuddyStt] log line above)")
                failed += 1
                continue
            length = out.get("audioSeconds")
            ratio = f"{length / (out['latencyMs'] / 1000):.0f}x real time" if length and out["latencyMs"] else "n/a"
            print(f"{clip.name}: {length} s of audio recognised in {out['latencyMs']} ms ({ratio})")
            if not vocabulary:
                print(f"  {out['text']}\n")
                continue
            hinted = stt.transcribe(audio, mime, hotwords=vocabulary)
            if hinted is None:
                print(f"  plain    : {out['text']}\n  with hint: recognition failed\n")
                failed += 1
                continue
            verdict = "same text" if hinted["text"] == out["text"] else "differs"
            print(f"  plain    : {out['text']}")
            print(f"  with hint: {hinted['text']}")
            print(f"  ({verdict}; with the hint it took {hinted['latencyMs']} ms)\n")
        return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
