"""Run the whole of Buddy with one command.

    python main.py              start everything, open the browser; Ctrl+C stops it all
    python main.py --check      only check that everything needed is in place
    python main.py --status     show what is running now
    python main.py --stop       stop a stack left running (e.g. after a closed window)

What it starts, in this order (each part is reused if it is already running,
and then left running on exit, since this launcher did not start it):

  1. Dual GPU gateway   127.0.0.1:18090  one llama.cpp server per GPU:
                        fast lane (RX 9070 XT) for live judging, background lane
                        (R9700) for planning and scoring
  2. Voice server       127.0.0.1:18095  Buddy's cloned voice (Chatterbox)
  3. Docker Desktop                      runs candidates' code in coding rounds
  4. Buddy               127.0.0.1:18120  API + interface (frontend/dist, rebuilt
                                         when the source is newer)

Everything stays on this computer: Buddy runs in strict offline mode and
listens on 127.0.0.1 only. Logs go to data/logs/. Only the standard library
is used here, so any Python 3.11+ can run this file.

Settings come from the command line (python main.py --help), or from these
environment variables: BUDDY_GATEWAY_APP, BUDDY_GATEWAY_CONFIG,
BUDDY_GATEWAY_DATA, BUDDY_FAST_MODEL, BUDDY_BACKGROUND_MODEL, BUDDY_HOME_DIR.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_WINDOWS = os.name == "nt"
LOG_DIR = ROOT / "data" / "logs"

# Defaults for this machine; each can be changed with a flag or environment variable.
# Settings from before the rename: ALAN_X counts as BUDDY_X.
for _name, _value in list(os.environ.items()):
    if _name.startswith("ALAN_"):
        os.environ.setdefault("BUDDY_" + _name[5:], _value)

DEFAULTS = {
    "gateway_app": os.environ.get("BUDDY_GATEWAY_APP", r"F:\Projects\Dual_gpu_setup\app.py"),
    "gateway_config": os.environ.get("BUDDY_GATEWAY_CONFIG", str(ROOT / "data" / "model-benchmark-2026-11-30" / "gateway.toml")),
    "gateway_data": os.environ.get("BUDDY_GATEWAY_DATA", str(ROOT / "data" / "model-benchmark-2026-11-30" / "gateway-data")),
    "fast_model": os.environ.get("BUDDY_FAST_MODEL", "Qwen3-8B-Q4_K_M.gguf"),
    "background_model": os.environ.get("BUDDY_BACKGROUND_MODEL", "Qwen3.8-27B-Q4_K_M.gguf"),
    "home": os.environ.get("BUDDY_HOME_DIR", str(ROOT / "data" / "my-interview")),
}
DOCKER_DESKTOP = next((p for p in (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop" / "Docker Desktop.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe",
) if p.is_file()), None)
# Gateway lanes: (lane key in gateway.toml, context window, which model).
FAST_LANE, FAST_CTX = "9070xt", 8192
BACKGROUND_LANE, BACKGROUND_CTX = "r9700", 32768


# ── small helpers ────────────────────────────────────────────────────────────
def say(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def http(method: str, url: str, body: dict | None = None, timeout: float = 3.0):
    """JSON over HTTP to 127.0.0.1 (no proxy). Returns the decoded body, or raises."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def get_json(url: str, timeout: float = 3.0):
    try:
        return http("GET", url, timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def kill_tree(pid: int) -> None:
    """Stop a process and everything it started. On Windows a venv's python.exe is a
    small launcher that starts the real interpreter as a child, so the tree matters."""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


class _ChildJob:
    """Windows: the parts this launcher starts go into a job object that closes with
    the launcher, so if its window is closed or the launcher is killed, Buddy, the
    voice server, the gateway and its llama.cpp servers all stop too (nothing is
    left holding a GPU or a port). Ctrl+C still stops them in order first."""

    def __init__(self) -> None:
        self.handle = None
        if not IS_WINDOWS:
            return
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class BasicLimits(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        self._k32 = k32
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return
        info = ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.handle = job

    def add(self, pid: int) -> None:
        if not self.handle:
            return
        from ctypes import wintypes

        proc = self._k32.OpenProcess(0x0101, False, pid)          # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if proc:
            self._k32.AssignProcessToJobObject(wintypes.HANDLE(self.handle), wintypes.HANDLE(proc))
            self._k32.CloseHandle(wintypes.HANDLE(proc))


CHILD_JOB: _ChildJob | None = None


def listening_pid(port: int) -> int | None:
    """PID listening on 127.0.0.1:<port>, if any (used by --stop)."""
    try:
        if IS_WINDOWS:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
                    return int(parts[4])
        else:
            out = subprocess.run(["lsof", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
            return int(out.split()[0]) if out.split() else None
    except (OSError, ValueError):
        return None
    return None


@dataclass
class Service:
    name: str
    port: int
    health_path: str
    log_name: str
    process: subprocess.Popen | None = None
    log_file: object = None
    owned: bool = False                     # started by this launcher (so stopped by it)
    extra: dict = field(default_factory=dict)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def health(self, timeout: float = 2.0):
        return get_json(self.url + self.health_path, timeout)

    def launch(self, cmd: list[str], cwd: Path, env: dict | None = None) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOG_DIR / self.log_name
        self.log_file = log_path.open("a", encoding="utf-8")
        self.log_file.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} started by main.py =====\n")
        self.log_file.flush()
        # Own process group: Ctrl+C reaches only this launcher, which then stops
        # the parts in the right order (Buddy first, the gateway last).
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WINDOWS else {"start_new_session": True}
        self.process = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=self.log_file, stderr=subprocess.STDOUT, **flags)
        if CHILD_JOB:
            CHILD_JOB.add(self.process.pid)   # its own children (llama.cpp, the real interpreter) join too
        self.owned = True

    def exited(self) -> bool:
        return self.process is not None and self.process.poll() is not None

    def log_tail(self, lines: int = 15) -> str:
        try:
            return "\n".join((LOG_DIR / self.log_name).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
        except OSError:
            return ""

    def wait_until(self, ready, timeout: float, what: str) -> None:
        deadline = time.time() + timeout
        last_note = 0.0
        while time.time() < deadline:
            if self.exited():
                raise RuntimeError(f"{self.name} stopped while starting (exit code {self.process.returncode}).\n"
                                   f"Last lines of data/logs/{self.log_name}:\n{self.log_tail()}")
            if ready():
                return
            if time.time() - last_note > 30:
                say(f"  … waiting for {what}")
                last_note = time.time()
            time.sleep(1)
        raise RuntimeError(f"{self.name}: {what} did not happen within {int(timeout)} s. See data/logs/{self.log_name}.")

    def stop(self) -> None:
        if not self.owned or self.process is None:
            return
        if self.process.poll() is None:
            kill_tree(self.process.pid)
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
        if self.log_file:
            self.log_file.close()
        self.owned = False


# ── the parts ────────────────────────────────────────────────────────────────
class Stack:
    def __init__(self, args: argparse.Namespace):
        self.a = args
        self.home = Path(args.home).resolve()
        self.gateway = Service("Dual GPU gateway", args.gateway_port, "/api/health", "gateway.log")
        self.voice = Service("Voice server", args.voice_port, "/health", "voice.log")
        self.buddy = Service("Buddy", args.port, "/api/local/health", "buddy.log")
        self.buddy_python = venv_python(ROOT / ".venv-win") if IS_WINDOWS else venv_python(ROOT / ".venv")
        rocm, cpu = venv_python(ROOT / "voice" / ".venv-rocm"), venv_python(ROOT / "voice" / ".venv")
        self.voice_python = rocm if rocm.exists() else cpu

    # -- checks ---------------------------------------------------------------
    def preflight(self) -> list[tuple[str, bool, str]]:
        a, rows = self.a, []
        rows.append(("Buddy Python environment", self.buddy_python.exists(), str(self.buddy_python.relative_to(ROOT))))
        dist = ROOT / "frontend" / "dist" / "index.html"
        rows.append(("Interface build", dist.exists() or bool(shutil.which("npm")),
                     "frontend/dist" + ("" if dist.exists() else " missing: will build with npm")))
        rows.append(("Interview database", True, str(self.home / "alan.db") + ("" if (self.home / "alan.db").exists() else " (will be created)")))
        if not a.no_gateway:
            rows.append(("Gateway program", Path(a.gateway_app).exists(), a.gateway_app))
            rows.append(("Gateway config", Path(a.gateway_config).exists(), a.gateway_config))
            rows.append(("Models", True, f"fast {a.fast_model} · background {a.background_model}"))
        if not a.no_voice:
            rows.append(("Voice environment", self.voice_python.exists(), str(self.voice_python.relative_to(ROOT))))
        if not a.no_docker:
            rows.append(("Docker", bool(shutil.which("docker")) or DOCKER_DESKTOP is not None,
                         "running" if self.docker_running() else "not running: will start Docker Desktop"))
        return rows

    @staticmethod
    def docker_running() -> bool:
        if not shutil.which("docker"):
            return False
        try:
            return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    # -- 1. gateway -----------------------------------------------------------
    def lanes_ready(self) -> bool:
        status = get_json(self.gateway.url + "/api/status", 5) or {}
        want = {FAST_LANE: Path(self.a.fast_model).stem, BACKGROUND_LANE: Path(self.a.background_model).stem}
        have = {s.get("target"): s.get("model") for s in status.get("servers", []) if s.get("alive")}
        return all(have.get(lane) == model for lane, model in want.items())

    def start_gateway(self) -> None:
        g, a = self.gateway, self.a
        if g.health():
            if self.lanes_ready():
                say(f"Gateway already running on {g.url} with both models: reusing it.")
                return
            say(f"Gateway already running on {g.url}; loading the models into it.")
        else:
            say(f"Starting the Dual GPU gateway on {g.url} …")
            Path(a.gateway_data).mkdir(parents=True, exist_ok=True)
            g.launch([sys.executable, "-u", a.gateway_app, "--config", a.gateway_config, "--data-dir", a.gateway_data,
                      "--host", "127.0.0.1", "--port", str(g.port), "--no-browser"],
                     cwd=Path(a.gateway_config).parent)
            g.wait_until(lambda: get_json(g.url + "/api/bootstrap", 3) is not None, 90, "the gateway to answer")
        if self.lanes_ready():
            return
        catalog = (get_json(g.url + "/api/bootstrap", 10) or {}).get("catalog", {}).get("models", [])
        models = []
        for lane, ctx, file in ((FAST_LANE, FAST_CTX, a.fast_model), (BACKGROUND_LANE, BACKGROUND_CTX, a.background_model)):
            found = [m for m in catalog if m.get("exists") and Path(m.get("path", "")).name == file]
            if not found:
                raise RuntimeError(f"Model file {file} is not in the gateway catalog ({a.gateway_config}).")
            # Prefer the gateway.toml entry (it carries the speculative-decoding settings)
            # over the same file found in the LM Studio folder.
            match = next((m for m in found if not str(m["id"]).startswith("lmstudio:")), found[0])
            models.append({"lane": lane, "context_window": ctx, "model": match["id"]})
        say(f"Loading models: {a.fast_model} on the RX 9070 XT, {a.background_model} on the R9700 (about a minute) …")
        try:
            http("POST", g.url + "/api/deploy", {"mode": "parallel_models", "workload_kind": "coding_agent", "models": models},
                 timeout=900)
        except urllib.error.HTTPError as err:
            raise RuntimeError(f"The gateway refused to load the models: {err.read().decode(errors='replace')[:500]}") from err
        g.wait_until(self.lanes_ready, 300, "both models to be ready")
        say("Both models are loaded.")

    def stop_gateway(self) -> None:
        if not self.gateway.owned:
            return
        try:   # unloads the llama.cpp servers cleanly before the gateway goes
            http("POST", self.gateway.url + "/api/service/stop", {}, timeout=30)
        except (urllib.error.URLError, OSError):
            pass
        if self.gateway.process:
            try:
                self.gateway.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        self.gateway.stop()

    # -- 2. voice ---------------------------------------------------------------
    def start_voice(self) -> None:
        v = self.voice
        h = v.health()
        if h:
            say(f"Voice server already running on {v.url}: reusing it.")
            return
        say(f"Starting the voice server on {v.url} …")
        env = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1", "BUDDY_VOICE_PORT": str(v.port)}
        v.launch([str(self.voice_python), "-u", str(ROOT / "voice" / "server.py")], cwd=ROOT, env=env)
        v.wait_until(lambda: v.health() is not None, 120, "the voice server to answer")

    def voice_ready_note(self) -> None:
        if self.a.no_voice:
            return
        h = self.voice.health() or {}
        if h.get("ready"):
            say(f"Cloned voice ready on {h.get('device')}.")
        elif h.get("error"):
            say(f"⚠ The voice model failed to load ({h['error']}); Buddy will use the browser voice. See data/logs/voice.log.")
        else:
            say("The voice model is still loading in the background; the cloned voice will be ready in a minute.")

    # -- 3. docker ------------------------------------------------------------
    def start_docker(self) -> None:
        if self.docker_running():
            say("Docker is running (coding rounds can run code).")
            return
        exe = DOCKER_DESKTOP
        if exe is None:
            say("⚠ Docker is not running and Docker Desktop was not found: coding rounds cannot run code.")
            return
        say("Starting Docker Desktop for coding rounds …")
        subprocess.Popen([str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         **({"creationflags": subprocess.DETACHED_PROCESS} if IS_WINDOWS else {}))
        deadline = time.time() + 120
        while time.time() < deadline:
            if self.docker_running():
                say("Docker is running.")
                return
            time.sleep(3)
        say("⚠ Docker did not become ready within 2 minutes; coding rounds will fail until it is.")

    # -- 4. buddy --------------------------------------------------------------
    def build_ui(self) -> None:
        ui = ROOT / "frontend"
        index = ui / "dist" / "index.html"
        stale = not index.exists() or self.a.rebuild_ui
        if not stale:
            built = index.stat().st_mtime
            stale = any(p.stat().st_mtime > built for p in (ui / "src").rglob("*") if p.is_file())
        if not stale:
            return
        npm = shutil.which("npm")
        if not npm:
            if index.exists():
                say("⚠ The interface source changed but npm is not installed; using the existing build.")
                return
            raise RuntimeError("frontend/dist is missing and npm is not installed to build it.")
        say("Building the interface (the source changed) …")
        if not (ui / "node_modules").exists():
            subprocess.run([npm, "install", "--silent"], cwd=ui, check=True)
        result = subprocess.run([npm, "run", "build"], cwd=ui, capture_output=True, text=True)
        if result.returncode != 0:
            tail = "\n".join((result.stdout + result.stderr).splitlines()[-20:])
            if index.exists():
                say(f"⚠ Interface build failed; using the previous build.\n{tail}")
                return
            raise RuntimeError(f"Interface build failed:\n{tail}")
        say("Interface built.")

    def buddy_env(self) -> dict:
        a, home = self.a, self.home
        env = dict(os.environ)
        env.update({
            "BUDDY_BIND_HOST": "127.0.0.1",
            "BUDDY_AUTH_DISABLED": "true",                 # loopback only, so no login on this computer
            "BUDDY_DATABASE_URL": f"sqlite:///{(home / 'alan.db').as_posix()}",
            "BUDDY_DATA_DIR": (home / "media").as_posix(),
            "BUDDY_FIDELITY_MODE": "improved",
            "BUDDY_OFFLINE_STRICT": "false" if a.allow_internet else "true",
            "HF_HUB_OFFLINE": "1",
            "BUDDY_REALITY_DEFENDER_API_KEY": "",          # cloud deepfake check off: nothing leaves this computer
            "BUDDY_VOICE_SERVER_URL": self.voice.url,
            "BUDDY_TECH_SANDBOX": "docker" if IS_WINDOWS else env.get("BUDDY_TECH_SANDBOX", "local"),
            "PYTHONUTF8": "1",
            "PYTHONPATH": str(ROOT / "backend"),
        })
        # VoiceStudio (optional second voice engine, Docker container "voicestudio" on
        # 127.0.0.1:3900; it restarts with Docker Desktop). Its key file sits next to its
        # start script; settings already in the environment win.
        studio_key = ROOT.parent / "voicestudio-local" / "api_key.txt"
        env.setdefault("BUDDY_VOICESTUDIO_URL", "http://127.0.0.1:3900")
        env.setdefault("BUDDY_VOICESTUDIO_MODEL", "voxcpm2")
        if studio_key.is_file():
            env.setdefault("BUDDY_VOICESTUDIO_KEY_FILE", str(studio_key))
        if a.no_gateway and a.llm_url:
            env.update({"BUDDY_LLM_RUNTIME": "default", "BUDDY_LLM_BASE_URL": a.llm_url})
        else:
            env.update({
                "BUDDY_LLM_RUNTIME": "amd_dual_gpu",
                "BUDDY_AMD_GATEWAY_URL": self.gateway.url,
                "BUDDY_AMD_PROJECT": "alan-my-interview",   # the name in the gateway's token-usage view
                "BUDDY_LLM_THINK_CALL_TYPES": "qa_no_reasoning",
                "BUDDY_AMD_SUPPRESS_THINKING": "true",
            })
        return env

    def start_buddy(self) -> None:
        al = self.buddy
        if al.health():
            say(f"Buddy is already running on {al.url}: reusing it.")
            return
        if listening_pid(al.port):
            raise RuntimeError(f"Port {al.port} is taken by another program. Use --port to choose another.")
        self.build_ui()
        env = self.buddy_env()
        backend = ROOT / "backend"
        if not (self.home / "alan.db").exists():
            say(f"Creating a new interview database in {self.home} …")
            (self.home / "media").mkdir(parents=True, exist_ok=True)
            subprocess.run([str(self.buddy_python), "-c", "from buddy.db import init_db; init_db(); from scripts.seed import seed; seed()"],
                           cwd=backend, env=env, check=True)
        say(f"Starting Buddy on {al.url} …")
        al.launch([str(self.buddy_python), "-m", "uvicorn", "buddy.main:app", "--host", "127.0.0.1", "--port", str(al.port),
                   "--no-access-log"], cwd=backend, env=env)
        al.wait_until(lambda: al.health() is not None, 180, "Buddy to answer")

    # -- run / stop ---------------------------------------------------------
    def owned(self) -> list[Service]:
        return [s for s in (self.buddy, self.voice, self.gateway) if s.owned]

    def shutdown(self) -> None:
        if not self.owned():
            return
        say("Stopping …")
        if self.buddy.owned:
            self.buddy.stop()
            say("  Buddy stopped.")
        if self.voice.owned:
            self.voice.stop()
            say("  Voice server stopped.")
        if self.gateway.owned:
            self.stop_gateway()
            say("  Gateway stopped; both GPUs are free.")

    def run(self) -> int:
        a = self.a
        failed = [(n, d) for n, ok, d in self.preflight() if not ok]
        if failed:
            for name, detail in failed:
                say(f"✗ {name}: {detail}")
            return 1
        try:
            if not a.no_gateway:
                self.start_gateway()
            if not a.no_voice:
                self.start_voice()
            if not a.no_docker:
                self.start_docker()
            self.start_buddy()
            self.voice_ready_note()
        except (RuntimeError, subprocess.CalledProcessError) as err:
            say(f"✗ {err}")
            self.shutdown()
            return 1
        except KeyboardInterrupt:
            self.shutdown()
            return 1
        say("")
        say(f"Buddy is ready:  {self.buddy.url}")
        if not a.no_gateway:
            say(f"GPU dashboard:  {self.gateway.url}")
        say(f"Logs:           {LOG_DIR}")
        say("Press Ctrl+C to stop everything this launcher started.")
        if not a.no_browser:
            webbrowser.open(self.buddy.url)
        try:
            while True:
                time.sleep(2)
                for s in self.owned():
                    if s.exited():
                        say(f"✗ {s.name} stopped unexpectedly (exit code {s.process.returncode}). "
                            f"Last lines of data/logs/{s.log_name}:\n{s.log_tail()}")
                        s.owned = False
                        self.shutdown()
                        return 1
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def status(self) -> int:
        rows = [
            ("Buddy", self.buddy, lambda h: "running"),
            ("Voice server", self.voice, lambda h: "ready on " + str(h.get("device")) if h.get("ready") else ("loading" if h.get("loading") else f"error: {h.get('error')}")),
            ("Dual GPU gateway", self.gateway, lambda h: "running, both models loaded" if self.lanes_ready() else "running, models not loaded"),
        ]
        for name, svc, describe in rows:
            h = svc.health()
            say(f"{name:<17} {svc.url:<24} {describe(h) if h is not None else 'not running'}")
        say(f"{'Docker':<17} {'':<24} {'running' if self.docker_running() else 'not running'}")
        return 0

    def stop_running(self) -> int:
        """Stop a stack started earlier (by this launcher or by hand), found by its ports."""
        stopped = False
        for svc in (self.buddy, self.voice):
            pid = listening_pid(svc.port)
            if pid:
                kill_tree(pid)
                say(f"{svc.name} stopped (port {svc.port}).")
                stopped = True
        if self.gateway.health():
            try:
                http("POST", self.gateway.url + "/api/service/stop", {}, timeout=30)
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(2)
            pid = listening_pid(self.gateway.port)
            if pid:
                kill_tree(pid)
            say(f"Gateway stopped (port {self.gateway.port}); models unloaded.")
            stopped = True
        if not stopped:
            say("Nothing was running.")
        return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run Buddy with its model gateway, voice server and code runner.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check that everything needed is in place, then exit")
    mode.add_argument("--status", action="store_true", help="show which parts are running")
    mode.add_argument("--stop", action="store_true", help="stop a stack that is already running")
    p.add_argument("--port", type=int, default=18120, help="Buddy's port (default 18120)")
    p.add_argument("--gateway-port", type=int, default=18090, help="gateway port (default 18090)")
    p.add_argument("--voice-port", type=int, default=18095, help="voice server port (default 18095)")
    p.add_argument("--home", default=DEFAULTS["home"], help="folder holding alan.db and media (default data/my-interview)")
    p.add_argument("--fast-model", default=DEFAULTS["fast_model"], help="GGUF file for live judging on the RX 9070 XT")
    p.add_argument("--background-model", default=DEFAULTS["background_model"], help="GGUF file for planning and scoring on the R9700")
    p.add_argument("--gateway-app", default=DEFAULTS["gateway_app"], help="Dual GPU Studio app.py")
    p.add_argument("--gateway-config", default=DEFAULTS["gateway_config"], help="gateway.toml")
    p.add_argument("--gateway-data", default=DEFAULTS["gateway_data"], help="gateway data folder (token usage history)")
    p.add_argument("--no-gateway", action="store_true", help="do not start the gateway (use one already running, or --llm-url)")
    p.add_argument("--llm-url", help="with --no-gateway: an OpenAI-compatible server instead (e.g. http://127.0.0.1:11434/v1)")
    p.add_argument("--no-voice", action="store_true", help="no cloned voice (Buddy uses the browser voice)")
    p.add_argument("--no-docker", action="store_true", help="do not start Docker (coding rounds cannot run code)")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")
    p.add_argument("--rebuild-ui", action="store_true", help="rebuild the interface even if it looks current")
    p.add_argument("--allow-internet", action="store_true", help="turn off strict offline mode for Buddy")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    stack = Stack(args)
    if args.check:
        rows = stack.preflight()
        for name, ok, detail in rows:
            say(f"{'✓' if ok else '✗'} {name:<24} {detail}")
        return 0 if all(ok for _, ok, _ in rows) else 1
    if args.status:
        return stack.status()
    if args.stop:
        return stack.stop_running()
    global CHILD_JOB
    CHILD_JOB = _ChildJob()

    def _interrupt(*_):
        raise KeyboardInterrupt
    # Ctrl+Break and closing the console window arrive as SIGBREAK on Windows, and a
    # plain `kill` as SIGTERM elsewhere: treat both like Ctrl+C (orderly stop).
    for name in ("SIGBREAK", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _interrupt)
    return stack.run()


if __name__ == "__main__":
    sys.exit(main())
