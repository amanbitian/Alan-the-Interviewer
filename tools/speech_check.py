"""Does Buddy understand its own voice? 30 sentences with names, numbers and abbreviations.

    python tools/speech_check.py                      # Buddy's active voice -> Buddy's speech recognition
    python tools/speech_check.py --names              # recognition is told which names to expect
    python tools/speech_check.py --only 1-5,12        # some of the sentences
    python tools/speech_check.py --recordings folder  # your own voice: 01.wav, 02.m4a ... instead of Buddy's
    python tools/speech_check.py --save folder        # keep the audio, to listen to it
    python tools/speech_check.py --list               # only print the sentences (for recording them)

Buddy's voice must be active on the Voice page, and its server running. Speech recognition uses the settings in `.env`,
as in an interview. Both use the graphics card, so do not run this during an interview. Nothing is written to the
database. It ends with code 1 when more than 10% of the words are wrong, and 2 when it could not run.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SENTENCES = [
    # names
    "We store the vectors in FAISS and the documents in PostgreSQL.",
    "The service runs on Kubernetes behind nginx.",
    "I used kubectl to restart the pods in the test cluster.",
    "We trained the adapter with LoRA and later with QLoRA.",
    "The model is written in PyTorch and served with vLLM.",
    "Events go through Kafka, and Redis keeps the sessions.",
    "Every pull request on GitHub starts the tests.",
    "I compared LangChain with a small program of our own.",
    "The dashboards are in Grafana, and Prometheus collects the numbers.",
    "Ravi and Aisha reviewed the design with me in Bangalore.",
    # numbers
    "The p95 latency went from 800 to 300 milliseconds.",
    "We handle 4 million payments a day with 12 servers.",
    "Recall at 5 was 92 percent on 250 questions.",
    "The first version cost 40 dollars a day, the second one 15.",
    "I split the text into parts of 500 tokens with 50 tokens of overlap.",
    "In 2023 the team grew from 3 to 11 people.",
    "The error rate fell from 2.5 percent to 0.4 percent.",
    "A batch of 32 did not fit into 24 gigabytes of memory.",
    "It failed 3 times out of 1000, always after 30 seconds.",
    "The index has 1536 dimensions for each document.",
    # abbreviations
    "The API returns JSON, and the settings are in YAML.",
    "We use OAuth for the login and a JWT for every request.",
    "RAG was cheaper than training the LLM again.",
    "The CI/CD pipeline builds the image and runs the SQL checks.",
    "The GPU was idle because the CPU could not prepare the data.",
    "CUDA ran out of memory, so I used smaller batches.",
    # ordinary answers
    "I would first ask what the customer sees when it fails.",
    "The second event has the same key, so we ignore it.",
    "I disagreed, showed the numbers, and we changed the plan together.",
    "Looking back, I would write the tests before moving the data.",
]
LIMIT = 0.10
FILE_TYPES = {".wav": "audio/wav", ".webm": "audio/webm", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg", ".ogg": "audio/ogg"}


# ── counting mistakes (no model) ─────────────────────────────────────────────
_ONES = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
    "nineteen".split())}
_TENS = {word: 10 * n for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"hundred": 100, "thousand": 1000}


def _is_number(rest: str) -> bool:
    return re.match(r"[a-z]+", rest)[0] in {**_ONES, **_TENS}


def _numbers(words: list[str]) -> list[str]:
    """Number words as digits: "ninety", "two" -> "92", and "four", "hundred" -> "400"."""
    out: list[str] = []
    i = 0
    while i < len(words):
        total, part, last, used = 0, 0, 0, 0
        while i + used < len(words):
            word = words[i + used]
            if word in _TENS and part % 100 == 0:
                part, last = part + _TENS[word], 10
            elif word in _ONES and (part == 0 or part % 100 == 0 or (last == 10 and 0 < _ONES[word] < 10)):
                part, last = part + _ONES[word], 1
            elif word in _BIG and part:
                if word == "hundred":
                    part *= 100
                else:
                    total, part = total + part * 1000, 0
                last = 100
            else:
                break
            used += 1
        if used:
            out.append(str(total + part))
        else:
            out.append(words[i])
        i += used or 1
    return out


def compare_words(text: str) -> list[str]:
    """The words that count: no capitals or punctuation, "%" and "percent" alike, numbers as digits, letters said one by
    one joined ("S Q L" -> "sql")."""
    text = text.lower().replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    for written, said in (("%", " percent "), ("$", " dollars "), ("ci/cd", "cicd"), ("ci cd", "cicd")):
        text = text.replace(written, said)
    text = re.sub(r"\b(hundred|thousand) and (?=[a-z]+)", lambda m: f"{m[1]} " if _is_number(text[m.end():]) else m[0], text)
    text = re.sub(r"\bms\b", "milliseconds", text)
    text = re.sub(r"\bgb\b", "gigabytes", text)
    words = _numbers(re.findall(r"\d+(?:\.\d+)+|[a-z0-9]+(?:'[a-z]+)?", text))
    out: list[str] = []
    run: list[str] = []
    for word in [*words, ""]:
        if len(word) == 1 and word.isalpha() and (word not in ("a", "i") or run):
            run.append(word)
            continue
        if run:
            out += ["".join(run)] if len(run) > 1 else run
            run = []
        if word:
            out.append(word)
    return out


def mistakes(expected: str, heard: str) -> tuple[int, int, list[str]]:
    """(wrong, missing and extra words; words expected; what went wrong)."""
    want, got = compare_words(expected), compare_words(heard)
    rows = [[0] * (len(got) + 1) for _ in range(len(want) + 1)]
    for i in range(len(want) + 1):
        for j in range(len(got) + 1):
            if not i or not j:
                rows[i][j] = i + j
            else:
                rows[i][j] = min(rows[i - 1][j - 1] + (want[i - 1] != got[j - 1]), rows[i - 1][j] + 1, rows[i][j - 1] + 1)
    i, j, wrong = len(want), len(got), []
    while i or j:
        if i and j and rows[i][j] == rows[i - 1][j - 1] + (want[i - 1] != got[j - 1]):
            if want[i - 1] != got[j - 1]:
                wrong.append(f"{want[i - 1]} -> {got[j - 1]}")
            i, j = i - 1, j - 1
        elif i and rows[i][j] == rows[i - 1][j] + 1:
            wrong.append(f"{want[i - 1]} -> (nothing)")
            i -= 1
        else:
            wrong.append(f"(nothing) -> {got[j - 1]}")
            j -= 1
    return rows[-1][-1], len(want), wrong[::-1]


def chosen(only: str | None, count: int = len(SENTENCES)) -> list[int]:
    """"1-5,12" -> [1, 2, 3, 4, 5, 12]; nothing given: all of them."""
    if not only:
        return list(range(1, count + 1))
    out: set[int] = set()
    for part in only.split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        if not match:
            raise ValueError(f"I don't understand {part!r}. Write for example 1-5,12.")
        out |= set(range(int(match[1]), int(match[2] or match[1]) + 1))
    if not out or min(out) < 1 or max(out) > count:
        raise ValueError(f"There are sentences 1 to {count}.")
    return sorted(out)


# ── running it ───────────────────────────────────────────────────────────────
def _recording(folder: Path, number: int) -> tuple[bytes, str] | None:
    for path in sorted(folder.glob("*")):
        if path.suffix.lower() in FILE_TYPES and re.fullmatch(rf"0*{number}", path.stem):
            return path.read_bytes(), FILE_TYPES[path.suffix.lower()]
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python tools/speech_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", metavar="1-5,12", help="only these sentences")
    parser.add_argument("--names", action="store_true", help="tell recognition which names to expect (BUDDY_WHISPER_VOCABULARY)")
    parser.add_argument("--recordings", type=Path, metavar="FOLDER", help="use your own recordings: 01.wav, 02.m4a ...")
    parser.add_argument("--save", type=Path, metavar="FOLDER", help="keep the audio here")
    parser.add_argument("--list", action="store_true", help="print the sentences and stop")
    args = parser.parse_args(argv)
    try:
        numbers = chosen(args.only)
    except ValueError as err:
        parser.error(str(err))
    if args.list:
        for number in numbers:
            print(f"{number:02d}  {SENTENCES[number - 1]}")
        return 0

    sys.path.insert(0, str(ROOT / "backend"))
    from buddy.container import Container
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService
    from buddy.services.buddy.speech_vocabulary import vocabulary_hint
    from buddy.services.buddy.tts.text_to_speech_service import resolve_text_to_speech_service

    stt = Container.get(SpeechToTextService)
    if not stt.is_enabled():
        print("Buddy's own speech recognition is off (BUDDY_STT_PROVIDER, or Whisper is not installed).")
        return 2
    voice = None
    if args.recordings is None:
        voice = resolve_text_to_speech_service()
        if not voice.generates_audio:
            print("Buddy has no voice of its own right now: choose one on the Voice page and start the voice server, "
                  "or use --recordings.")
            return 2
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)

    wrong_all = words_all = done = 0
    started = time.time()
    for number in numbers:
        sentence = SENTENCES[number - 1]
        if voice is not None:
            try:
                audio, kind = voice.synthesize(sentence), "audio/wav"
            except Exception as err:  # noqa: BLE001
                print(f"{number:02d}  no audio: {err}")
                continue
            if args.save:
                (args.save / f"{number:02d}.wav").write_bytes(audio)
        else:
            found = _recording(args.recordings, number)
            if found is None:
                continue
            audio, kind = found
        hint = vocabulary_hint({"stages": [{"primaryQuestion": sentence}]}) if args.names else None
        result = stt.transcribe(audio, kind, hotwords=hint)
        if result is None:
            print(f"{number:02d}  recognition failed")
            continue
        wrong, count, what = mistakes(sentence, result["text"])
        wrong_all, words_all, done = wrong_all + wrong, words_all + count, done + 1
        print(f"{number:02d}  {'ok' if not wrong else f'{wrong} of {count} wrong: ' + ', '.join(what)}")
        if wrong:
            print(f"      said:  {sentence}\n      heard: {result['text']}")
    if not done:
        print("Nothing could be checked.")
        return 2
    rate = wrong_all / words_all
    print(f"\n{done} of {len(numbers)} sentences, {wrong_all} of {words_all} words wrong ({rate:.1%}), {time.time() - started:.0f} s.")
    if done < len(numbers):
        return 2
    return 0 if rate <= LIMIT else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
