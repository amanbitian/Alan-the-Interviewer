"""A few live interviews on a second Buddy (port 18101) without touching a running eval.

  python evaluation/dataset/smoke_opt.py AT-067[,AT-071] [--backend backend]
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
from run_live import identity, prepare, run_one  # noqa: E402

ids = sys.argv[1].split(",")
backend = sys.argv[sys.argv.index("--backend") + 1] if "--backend" in sys.argv else "backend"
WORK = ROOT / "data" / "eval-opt-smoke"
WORK.mkdir(parents=True, exist_ok=True)
PORT = 18101
URL = f"http://127.0.0.1:{PORT}"
env = {**os.environ, "BUDDY_LLM_RUNTIME": "amd_dual_gpu", "BUDDY_AMD_GATEWAY_URL": "http://127.0.0.1:18090",
       "BUDDY_AMD_PROJECT": "buddy-eval-smoke", "BUDDY_AUTH_DISABLED": "true",
       "BUDDY_DATABASE_URL": f"sqlite:///{(WORK / 'alan.db').as_posix()}", "BUDDY_DATA_DIR": str(WORK / "buddy-media"),
       "BUDDY_DISABLE_SWEEPER": "true", "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning", "BUDDY_AMD_SUPPRESS_THINKING": "true",
       "BUDDY_REALITY_DEFENDER_API_KEY": "", "HF_HUB_OFFLINE": "1", "BUDDY_BIND_HOST": "127.0.0.1",
       "BUDDY_FIDELITY_MODE": "improved", "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / backend)}
proc = subprocess.Popen([str(ROOT / ".venv-win" / "Scripts" / "python.exe"), "-m", "uvicorn", "buddy.main:app", "--host",
                         "127.0.0.1", "--port", str(PORT), "--no-access-log"], cwd=ROOT / backend, env=env,
                        stdout=open(WORK / "buddy.log", "a", encoding="utf-8"), stderr=subprocess.STDOUT)
try:
    for _ in range(120):
        try:
            if httpx.get(URL + "/api/local/health", timeout=5, trust_env=False).status_code == 200:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    scen = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "data" / "scenarios.jsonl").read_text(encoding="utf-8").splitlines() if l}
    with httpx.Client(base_url=URL, trust_env=False, timeout=60) as c:
        admin = identity(c, userId=1, admin=True)
        auto = set((sys.argv[sys.argv.index("--auto") + 1] if "--auto" in sys.argv else "").split(","))
        for cid in ids:
            case = scen[cid]
            if cid in auto:
                # Auto question bank: Buddy writes the questions from the job description.
                case = {**case, "config": {**case["config"], "question_bank": "auto", "question_bank_count": 10}}
            prepared = prepare(c, admin, case, f"opt-{int(time.time())}")
            t = time.time()
            res = run_one(URL, WORK, case, prepared, False)
            rep = res.get("report") or {}
            print(cid, res.get("finalStatus"), res.get("recommendedAction"), rep.get("finalVerdict"),
                  (rep.get("questionBank") or {}).get("score"), (rep.get("questionBank") or {}).get("scoredBy"),
                  f"{round(time.time() - t)} s", res.get("errors"), flush=True)
finally:
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
