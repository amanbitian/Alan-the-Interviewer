"""One command for every check.

    python scripts/check.py quick          rule tests, question checks and the frontend types (no graphics card)
    python scripts/check.py quick -k plan  only the tests with "plan" in their name
    python scripts/check.py gpu            a short check with the model: test answers of a sample of questions
    python scripts/check.py full           quick, all questions with the model, and the simulated interviews

The tests run in several processes. How long each file took is remembered, so the parts are about equally long.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
TIMES = ROOT / "data" / "test-times.json"
WORKERS = max(2, min(8, (os.cpu_count() or 4) // 2))
# The three slowest files run as two processes each: the tests with these words in their name, and the others.
SPLIT = {
    "tests/test_bank_probes.py": "speculative or picked or pick_started",
    "tests/test_tech_e2e.py": "verbal_technical_screen",
    "tests/test_prep_plan.py": "5000_random_plans",
}


def _times() -> dict[str, float]:
    try:
        return json.loads(TIMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def parts(files: list[str], times: dict[str, float], count: int) -> list[list[str]]:
    """The longest file first, always to the part with the least work."""
    out: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(count)]
    for name in sorted(files, key=lambda f: -times.get(f, 5.0)):
        index = min(range(count), key=lambda i: out[i][0])
        out[index] = (out[index][0] + times.get(name, 5.0), [*out[index][1], name])
    return [names for _, names in out if names]


def run_tests(extra: list[str]) -> bool:
    files = sorted(f"tests/{p.name}" for p in (BACKEND / "tests").glob("test_*.py"))
    split = [] if extra else [name for name in SPLIT if name in files]
    times, started = _times(), time.time()
    with tempfile.TemporaryDirectory() as folder:
        jobs = []
        plan = parts([name for name in files if name not in split], times, WORKERS)
        plan += [[name, "-k", words] for name in split for words in (SPLIT[name], f"not ({SPLIT[name]})")]
        for number, names in enumerate(plan):
            log = open(Path(folder) / f"{number}.log", "w+", encoding="utf-8")  # noqa: SIM115 - closed below
            jobs.append((log, Path(folder) / f"{number}.xml", subprocess.Popen(
                [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "-W", "ignore",
                 f"--junitxml={Path(folder) / f'{number}.xml'}", *names, *extra],
                cwd=BACKEND, stdout=log, stderr=subprocess.STDOUT)))
        good, total, measured = True, 0, {}
        for log, report, job in jobs:
            code = job.wait()
            log.seek(0)
            text = log.read()
            log.close()
            if code not in (0, 5):  # 5 = nothing with this name in the part
                good = False
                print(text[-6000:])
            if report.exists():
                for case in ET.parse(report).getroot().iter("testcase"):
                    total += 1
                    name = f"tests/{case.get('classname', '').rsplit('tests.', 1)[-1].split('.')[0]}.py"
                    measured[name] = measured.get(name, 0.0) + float(case.get("time") or 0)
    if not extra:
        TIMES.parent.mkdir(exist_ok=True)
        TIMES.write_text(json.dumps({k: round(v, 1) for k, v in sorted(measured.items())}, indent=0), encoding="utf-8")
    print(f"Tests: {total} run in {time.time() - started:.0f} s, {'all fine' if good else 'SOME FAILED'}")
    return good


def run(title: str, command: list[str], cwd: Path) -> bool:
    started = time.time()
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", shell=command[0] == "npx")
    good = done.returncode == 0
    print(f"{title}: {'fine' if good else 'FAILED'} in {time.time() - started:.0f} s")
    if not good:
        print((done.stdout + done.stderr)[-4000:])
    return good


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("size", choices=("quick", "gpu", "full"))
    parser.add_argument("-k", default="", help="only tests with this in their name")
    args = parser.parse_args()
    python = [sys.executable, "-X", "utf8"]
    good = True
    if args.size in ("quick", "full"):
        good &= run_tests(["-k", args.k] if args.k else [])
        if not args.k:
            good &= run("Frontend types", ["npx", "tsc", "--noEmit"], ROOT / "frontend")
    if args.size in ("gpu", "full"):
        sample = [] if args.size == "full" else ["--sample", "12"]
        good &= run("Test answers", [*python, "-m", "buddy.services.buddy.questions.factory", *sample], BACKEND)
    if args.size == "full":
        good &= run("Simulated interviews", [*python, "scripts/blueprint_gpu_sim.py", "run", "--short", "--out", "../data/simulated-interviews/check"], BACKEND)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
