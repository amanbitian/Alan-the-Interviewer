"""Unattended run of the whole eval dataset on the dual-GPU setup.

  python evaluation/dataset/run_all.py [--only AT-066,AT-070] [--skip-grader] [--keep-servers]

1. Makes sure the Dual GPU gateway (127.0.0.1:18090) is serving Qwen3-8B on the RX 9070 XT
   (live judge) and Qwen3.8-27B on the R9700 (plans, scoring); starts it if not.
2. Starts Buddy on its own database in data/eval-dataset-2026-11-30/ (port 18100).
3. Runs every scenario's full interview, three at a time, in the requested order:
   big-tech-level, quant, data science, then the rest. A finished interview is never
   re-run, so the script can be restarted at any time and carries on where it stopped.
   An interview that fails is retried (Buddy restarted first if it is not answering);
   nothing is cut short.
4. Grades all 1,215 workbook answers with the live judge (grade_answers.py --mode real).
5. Builds the results workbook, then stops Buddy and the GPU servers (unless --keep-servers).

Progress: data/eval-dataset-2026-11-30/progress.json and run.log.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = Path(os.environ.get("BUDDY_EVAL_WORK") or ROOT / "data" / "eval-dataset-2026-11-30")
OUT_XLSX = ROOT / "outputs" / "Buddy Tech Interview Eval" / os.environ.get("BUDDY_EVAL_XLSX", "Buddy_Eval_Results.xlsx")
GRADE_TAG = os.environ.get("BUDDY_EVAL_GRADE_TAG", "live-qwen3-8b")
GATEWAY = "http://127.0.0.1:18090"
BUDDY = "http://127.0.0.1:18100"
PY = ROOT / ".venv-win" / "Scripts" / "python.exe"
BACKEND = ROOT / os.environ.get("BUDDY_EVAL_BACKEND", "backend")  # run 2 runs backend_opt
MODELS = ("Qwen3-8B-Q4_K_M.gguf", "Qwen3.8-27B-Q4_K_M.gguf")
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "backend"))
from run_live import identity, prepare, run_one  # noqa: E402

WORK.mkdir(parents=True, exist_ok=True)
LOG = (WORK / "run.log").open("a", encoding="utf-8")
buddy_proc = None


def log(msg):
    line = f"{datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    LOG.write(line + "\n")
    LOG.flush()


def gateway_ready():
    try:
        st = httpx.get(GATEWAY + "/api/status", timeout=5, trust_env=False).json()
        models = {s.get("target"): s.get("model") for s in st.get("servers") or []}
        return st.get("state") == "ready" and models.get("9070xt", "").startswith("Qwen3-8B") \
            and models.get("r9700", "").startswith("Qwen3.8-27B")
    except Exception:  # noqa: BLE001
        return False


def ensure_gateway():
    if gateway_ready():
        return
    log("starting the dual-GPU gateway (Qwen3-8B on 9070 XT, Qwen3.8-27B on R9700)")
    try:  # a gateway with other models loaded is stopped first
        httpx.post(GATEWAY + "/api/service/stop", json={}, timeout=60, trust_env=False)
        time.sleep(15)
    except Exception:  # noqa: BLE001
        pass
    script = ROOT / "data" / "model-benchmark-2026-11-30" / "start_gateway.py"
    subprocess.Popen([sys.executable, str(script), *MODELS], cwd=script.parent,
                     stdout=open(WORK / "gateway.out", "a"), stderr=subprocess.STDOUT,
                     creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    for _ in range(180):
        if gateway_ready():
            log("gateway ready")
            return
        time.sleep(5)
    raise RuntimeError("gateway did not become ready in 15 minutes")


def buddy_ready():
    try:
        return httpx.get(BUDDY + "/api/local/health", timeout=5, trust_env=False).status_code == 200
    except Exception:  # noqa: BLE001
        return False


def kill_tree(pid):
    """The venv python.exe on Windows is a launcher that runs the real interpreter as a child, so
    terminate() would leave the server alive: kill the whole tree."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def port_owners(port):
    if os.name != "nt":
        return []
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3] == "LISTENING":
            pids.add(int(parts[4]))
    return sorted(pids)


def stop_buddy():
    """Stop every Buddy on the port. A second Buddy that cannot bind still runs its startup and
    job workers against the same database for a moment, claims queued plan jobs and dies,
    leaving them 'running' forever - so never start one while another is listening."""
    global buddy_proc
    if buddy_proc is not None and buddy_proc.poll() is None:
        kill_tree(buddy_proc.pid)
    buddy_proc = None
    for _ in range(15):
        owners = port_owners(18100)
        if not owners:
            return
        for pid in owners:
            log(f"stopping the Buddy process {pid} still listening on 18100")
            kill_tree(pid)
        time.sleep(2)
    raise RuntimeError("port 18100 is still in use")


def start_buddy():
    global buddy_proc
    stop_buddy()
    env = {**os.environ, "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": GATEWAY,
           "BUDDY_AMD_PROJECT": "buddy-eval-dataset", "BUDDY_AUTH_DISABLED": "true",
           "BUDDY_DATABASE_URL": f"sqlite:///{(WORK / 'alan.db').as_posix()}", "BUDDY_DATA_DIR": str(WORK / "buddy-media"),
           "BUDDY_DISABLE_SWEEPER": "true", "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning",
           "BUDDY_AMD_SUPPRESS_THINKING": "true", "BUDDY_REALITY_DEFENDER_API_KEY": "", "HF_HUB_OFFLINE": "1",
           "BUDDY_BIND_HOST": "127.0.0.1", "BUDDY_FIDELITY_MODE": "improved", "PYTHONUTF8": "1"}
    buddy_proc = subprocess.Popen([str(PY), "-m", "uvicorn", "buddy.main:app", "--host", "127.0.0.1", "--port", "18100",
                                  "--no-access-log"], cwd=BACKEND, env={**env, "PYTHONPATH": str(BACKEND)},
                                 stdout=open(WORK / "buddy.log", "a", encoding="utf-8"), stderr=subprocess.STDOUT)
    for _ in range(120):
        if buddy_ready():
            log("Buddy ready")
            return
        time.sleep(2)
    raise RuntimeError("Buddy did not start; see buddy.log")


def finished(cid):
    p = WORK / f"{cid}-results.json"
    if not p.exists():
        return False
    r = json.loads(p.read_text(encoding="utf-8"))
    return r.get("finalStatus") == "completed" and not r.get("errors") and bool(r.get("report"))


def run_cases(cases, attempt):
    tag = f"a{attempt}-{datetime.now():%H%M%S}"
    with httpx.Client(base_url=BUDDY, trust_env=False, timeout=60) as c:
        admin = identity(c, userId=1, admin=True)
        prepared = {}
        for case in cases:
            prepared[case["id"]] = prepare(c, admin, case, tag)

    def one(case):
        t = time.time()
        res = run_one(BUDDY, WORK, case, prepared[case["id"]], False)
        log(f"{case['id']} ({case['roleKey']}) {res.get('finalStatus')} {res.get('recommendedAction')} "
            f"in {round(time.time() - t)} s errors={res.get('errors')}")
        write_progress()
        return res

    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(one, cases))


def write_progress():
    scen = [json.loads(line) for line in (HERE / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if line]
    done = [s["id"] for s in scen if finished(s["id"])]
    (WORK / "progress.json").write_text(json.dumps({"updated": datetime.now().isoformat(timespec="seconds"),
                                                    "finished": len(done), "total": len(scen), "done": done}, indent=1),
                                        encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--skip-grader", action="store_true")
    ap.add_argument("--keep-servers", action="store_true")
    args = ap.parse_args()
    scen = [json.loads(line) for line in (HERE / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if line]
    if args.only:
        wanted = set(args.only.split(","))
        scen = [s for s in scen if s["id"] in wanted]
    scen.sort(key=lambda s: (s["group"], s["id"]))
    ensure_gateway()
    start_buddy()
    for group in sorted({s["group"] for s in scen}):
        for attempt in (1, 2, 3):
            todo = [s for s in scen if s["group"] == group and not finished(s["id"])]
            if not todo:
                break
            log(f"group {group}: {len(todo)} interviews, attempt {attempt}")
            if not gateway_ready():
                ensure_gateway()
            if not buddy_ready() or attempt > 1:
                start_buddy()
            try:
                run_cases(todo, attempt)
            except Exception as err:  # noqa: BLE001
                log(f"group {group} attempt {attempt} stopped: {err!r}")
        left = [s["id"] for s in scen if s["group"] == group and not finished(s["id"])]
        if left:
            log(f"group {group}: still not finished after 3 attempts: {left}")
    write_progress()
    if not args.skip_grader:
        log("grading all workbook answers with the live judge")
        if not gateway_ready():
            ensure_gateway()
        env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{(WORK / 'grader.db').as_posix()}",
               "BUDDY_DATA_DIR": str(WORK / "grader-media"), "PYTHONUTF8": "1", "BUDDY_FIDELITY_MODE": "improved"}
        subprocess.run([str(PY), str(HERE / "grade_answers.py"), "--tag", GRADE_TAG, "--mode", "real"],
                       cwd=BACKEND, env=env, stdout=open(WORK / "grader.log", "a", encoding="utf-8"),
                       stderr=subprocess.STDOUT)
        log("grader finished")
    grader = HERE / "results" / f"grade-{GRADE_TAG}-answers.jsonl"
    for target in (WORK / "Buddy_Eval_Results.xlsx", OUT_XLSX):
        subprocess.run([sys.executable, str(HERE / "build_excel.py"), "--run", str(WORK), "--db", str(WORK / "alan.db"),
                        *(["--grader", str(grader)] if grader.exists() else []), "--out", str(target)],
                       cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"})
    log(f"workbook written: {OUT_XLSX}")
    if not args.keep_servers:
        stop_buddy()
        try:
            httpx.post(GATEWAY + "/api/service/stop", json={}, timeout=60, trust_env=False)
            log("GPU servers stopped")
        except Exception:  # noqa: BLE001
            pass
    log("all done")


if __name__ == "__main__":
    main()
