"""Does draft-free n-gram speculative decoding speed up the live judge?

Starts a standalone llama-server with the 8B on the 9070 XT for each setting,
replays stored live judge requests, and compares generation speed and output.
  python evaluation/dataset/spec_bench.py --db data/eval-bank-run2/alan.db [--n 15]
"""
import argparse
import json
import sqlite3
import statistics as st
import subprocess
import time
from pathlib import Path

import httpx

SERVER = Path(r"F:\llama.cpp\b11699-rocm\llama-server.exe")
MODEL = Path(r"G:\LLM models\lmstudio-community\Qwen3-8B-GGUF\Qwen3-8B-Q4_K_M.gguf")
PORT = 18120


def start(spec, model=MODEL, device="ROCm1"):
    args = [str(SERVER), "-m", str(model), "--port", str(PORT), "--host", "127.0.0.1", "-c", "8192", "-ngl", "99",
            "--device", device, "--parallel", "1", "--jinja", "-fa", "on"]
    if spec != "none":
        args += ["--spec-type", spec]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=2, trust_env=False).status_code == 200:
                return proc
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    proc.kill()
    raise RuntimeError(f"llama-server did not start with {spec}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--specs", default="none,ngram-mod")
    ap.add_argument("--model", default=str(MODEL))
    ap.add_argument("--device", default="ROCm1")
    ap.add_argument("--call-type", default="m4_domain")
    args = ap.parse_args()
    db = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True)
    reqs = [json.loads(r[0]) for r in db.execute(
        "select request from alan_llm_calls where call_type=? and is_error=0 order by created_at limit ?", (args.call_type, args.n))]
    outputs = {}
    for spec in args.specs.split(","):
        proc = start(spec, Path(args.model), args.device)
        try:
            speeds, wall, outs = [], [], []
            for i, req in enumerate(reqs):
                body = {k: v for k, v in req.items() if k != "model"}
                body.update(temperature=0, seed=42, chat_template_kwargs={"enable_thinking": False})
                t = time.perf_counter()
                r = httpx.post(f"http://127.0.0.1:{PORT}/v1/chat/completions", json=body, timeout=300, trust_env=False).json()
                if i > 0:  # the first call warms the prompt cache
                    wall.append((time.perf_counter() - t) * 1000)
                    speeds.append(r["timings"]["predicted_per_second"])
                outs.append(r["choices"][0]["message"]["content"])
            outputs[spec] = outs
            same = sum(a == b for a, b in zip(outs, outputs["none"])) if "none" in outputs else None
            if "none" in outputs and spec != "none":
                import re as _re

                def _dims(t):
                    m = _re.search(r"\{.*\}", t, _re.S)
                    try:
                        d = json.loads(m.group(0)) if m else {}
                    except ValueError:
                        return None
                    return (d.get("classification"), json.dumps(d.get("dims"), sort_keys=True))
                same_dims = sum(_dims(a) == _dims(b) for a, b in zip(outs, outputs["none"]))
                print(f"   {spec}: same classification and dims {same_dims}/{len(outs)}", flush=True)
            print(f"{spec:14s} gen tok/s p50 {round(st.median(speeds), 1)}  wall ms p50 {round(st.median(wall))}"
                  + (f"  identical output {same}/{len(outs)}" if same is not None else ""), flush=True)
        finally:
            proc.kill()
            proc.wait(20)
            time.sleep(3)


if __name__ == "__main__":
    main()
