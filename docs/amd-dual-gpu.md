# Buddy on AMD with two GPUs

Buddy connects to the GPU service over HTTP. Dual GPU Studio handles ROCm and model placement.
Concurrent structured-output requests passed on an RX 9070 XT and an AI PRO R9700. Full interview
quality and latency depend on the models and workload and still need an acceptance run.

The linked [GPU repository](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM)
provides a lane-addressable OpenAI-compatible gateway. We checked its
[API contract](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM/blob/main/API_CONTRACT.md)
and current `app.py` implementation, including non-streaming responses and structured-output forwarding.
Use a version with those capabilities; an older dashboard-only version is insufficient.

## Enable the switch

After the GPU service has two models loaded:

```bash
./run.sh --amd-dual-gpu
```

Or add `BUDDY_LLM_RUNTIME=amd_dual_gpu` to Buddy's `.env` and use `./run.sh`.
Stop/restart Buddy when changing profiles. Return to existing settings with:

```bash
./run.sh --default
```

This profile overrides the previous Ollama URLs and model settings **in memory**. It does not rewrite
the database, existing prompt text, model rows, `.env`, or GPU service configuration.

## Prepare the AMD host

1. On the AMD Ubuntu/Linux host, complete the GPU repository's driver/runtime/model setup. Confirm
   its device discovery lists both intended GPUs and each model fits its lane with the needed context.
   Buddy itself needs no ROCm Python package: it is an HTTP client.
2. In that repository, edit its Ubuntu TOML for your paths/devices and start its service:

   ```bash
   python3 launch_service.py --start --config /path/to/dual_gpu.toml
   ```

3. Open the GPU dashboard, select **Coding-agent** workload and a **Two models** deployment, and load
   one model on each GPU. Keep them loaded for Buddy's full service lifetime, including background scoring.
   Choose an instruction-following model that reliably returns JSON; validate thinking/output behavior
   before interviews. Buddy's short live token budgets are not a guarantee for arbitrary reasoning models.
4. Inspect `GET /api/bootstrap` for configured lane keys and `GET /api/status` for the actual loaded
   targets/devices/context. The example defaults below match `9070xt` and `r9700`; they are names,
   not universal device IDs. Change them for your own configuration.
5. Install Buddy with a fresh Python virtual environment on the host; do not copy the Mac `.venv`.
   Install Node/npm for the UI. For coding rounds, install/start Docker and prepare the existing runners:

   ```bash
   docker pull python:3.12-alpine
   docker pull node:20-alpine
   ```

   These tags are the defaults in `tech/config.py`; respect any overridden image settings. The
   AMD profile defaults candidate execution to Docker because Linux's local subprocess runner lacks
   the macOS `sandbox-exec` boundary. It does not run candidate code on the GPUs.
6. Add the relevant settings from [`.env.amd.example`](../.env.amd.example) to Buddy's `.env`. Keep your
   existing authentication, database and other environment settings. Do not replace `.env` wholesale.
7. Check readiness, then start Buddy:

   ```bash
   ./run.sh --check-amd
   ./run.sh --amd-dual-gpu
   ```

On native Windows, use the PowerShell commands in [the setup guide](../how_to_run.md#windows-powershell).
The Windows virtual environment can coexist with a Unix `.venv` in a shared checkout.

## Settings and routing

| Setting | Default in AMD profile | Meaning |
|---|---|---|
| `BUDDY_LLM_RUNTIME` | switch to `amd_dual_gpu` | `default` retains previous behavior |
| `BUDDY_AMD_GATEWAY_URL` | `http://127.0.0.1:8090` | Service origin, without `/v1`, query or credentials |
| `BUDDY_AMD_FAST_LANE` | `9070xt` | Independently loaded live lane |
| `BUDDY_AMD_BACKGROUND_LANE` | `r9700` | Independently loaded preparation/scoring lane |
| `BUDDY_AMD_PROJECT` | `buddy-tech` | Gateway attribution label; not authentication |
| `BUDDY_LLM_NUM_CTX_FAST` | existing setting, code default 8192 | Minimum allocated live context |
| `BUDDY_LLM_NUM_CTX` | existing setting, code default 16384 | Minimum allocated background context |
| `BUDDY_AMD_SANDBOX` | `docker` | Candidate-code executor for this profile |
| `BUDDY_AMD_SUPPRESS_THINKING` | `true` | Calls outside `BUDDY_LLM_THINK_CALL_TYPES` send `reasoning_effort: "none"` and `enable_thinking: false`, which the gateway honours in coding-agent mode. Without it a reasoning model can spend the live evaluator's 384-512 output tokens on hidden reasoning |

Added 27 Nov 2026 after re-reading the gateway source (`dual_gpu_setup/reasoning.py`): the thinking
opt-out above; the recommendation to load the background lane with a 32,768-token context (the
gateway rejects an over-long request rather than truncating it); and a note that the image checks of
the fraud stack need a model loaded with its vision projector, which the service skips by default
(`no_mmproj = true`). See [how_to_run.md](../how_to_run.md) for model choices.

The new switch uses the existing fast-tier call registry:

- Live calls, including M4, dynamic follow-ups and technical hints, use
  `/v1/<fast-lane>/interviewer` with `model=dgpu:<fast-lane>`.
- Other calls, including preparation, scoring and the optional code observer, use
  `/v1/<background-lane>/scorer` with `model=dgpu:<background-lane>`.

Old per-prompt model pins are deliberately overridden in AMD mode. Otherwise a stored hosted model
or stale Ollama tag could bypass the chosen hardware. Text, schemas, evaluation rules and stored
prompt configuration remain unchanged; switching back restores the original model-selection behavior.
The LLM logs identify the lane alias; gateway telemetry identifies the actual loaded model. If you
change a lane's loaded model, keep an operational record of that change for reproducibility.

Buddy sends normal non-streaming chat-completion requests with its existing JSON schema/object format.
It skips Ollama's `/api/version` probe and `/api/chat` path. It labels gateway usage as interview work,
requests content-capture/history opt-out, and retains its own existing audit/log behavior. Use an
up-to-date GPU service that honors these headers; older versions may have different history behavior.

The service's Bearer field is attribution rather than a security boundary. Keep it on loopback or
use a protected tunnel. For Buddy on a Mac and the GPU service on another host, an example is:

```bash
ssh -N -L 8090:127.0.0.1:8090 user@your-amd-host
./run.sh --amd-dual-gpu
```

The browser still talks to Buddy, and only Buddy talks to the model gateway. Running the candidate
browser against a remote Buddy host needs a suitable secure origin for microphone access; localhost
usage avoids changing this deployment concern.

## Readiness and failure behavior

Startup fails before jobs/seed work if the configured GPU deployment is not ready. The readiness
check verifies two dedicated, alive, distinct devices, loaded models, sufficient allocated contexts,
gateway-compatible reasoning settings and that both `/models` routes advertise the expected lane.
It makes GET requests. Verify generated answers separately during acceptance testing.

Once dependencies exist, direct diagnostic commands are:

```bash
BUDDY_LLM_RUNTIME=amd_dual_gpu PYTHONPATH=backend .venv/bin/python -m buddy.amd_runtime --config-only
BUDDY_LLM_RUNTIME=amd_dual_gpu PYTHONPATH=backend .venv/bin/python -m buddy.amd_runtime
```

`--config-only` requires no server and prints no API key. `/api/local/health` also reports both lanes,
resolved routes and readiness errors. `reachable` means the gateway answered; `ready` means the
validated deployment can serve the selected topology.

The startup check is a point-in-time check, not a lease. Operators must not unload/reassign those
lanes during active work. A later lane failure follows Buddy's normal error/fallback handling; there
is no silent hosted-model failover. Circuit breakers are separated by lane, so background failures
do not trip the live lane. Background calls no longer wait on the shared-GPU priority window.
Each tier still has its existing concurrency limit and request timeouts.

This switch implements **two independent models, one per GPU**. A single model split across both
GPUs is rejected because it cannot provide independent live/background capacity. GPU count does not
guarantee twice the speed: measure the selected models, context budgets and workload on your hardware.

Buddy borrows operator-loaded models using lane aliases. It never auto-loads, evicts, or unloads them.
The operator releases them in the GPU dashboard after Buddy and all scoring jobs stop. This preserves
the ownership of shared GPU resources and avoids unloading another application's deployment.

## Acceptance checks on the actual AMD host

- `--check-amd` succeeds and shows distinct devices with the intended models and context budgets.
- Complete a technical interview using the intended live model; verify JSON parsing, follow-ups and
  speech behavior. For offline speech, use `BUDDY_STT_PROVIDER=auto` with local Whisper installed,
  `BUDDY_WHISPER_DEVICE=cpu`, and `BUDDY_TTS_PROVIDER=browser` with an installed voice.
- Run both Python and JavaScript visible/hidden tests through Docker and confirm grading works.
- Trigger preparation/scoring while a live interview is active. Gateway telemetry should show live
  and background work on different lanes; measure reply and scoring latency rather than GPU count.
- Stop one model in a controlled test and verify the failure is visible without disabling the other
  lane. Restore it and restart Buddy before new candidate sessions.

## Previous behavior and validation record

Previously Buddy could be manually pointed at compatible servers, but had no named AMD profile,
preflight, prompt-model override or two-lane health check. The global local-provider breaker could
couple failures, and background work could wait on live activity even with dedicated GPU capacity.

New code: runtime profile, launcher flags, read-only preflight/health, forced lane model routing,
Ollama-probe bypass, gateway metadata headers, independent circuit breakers and background admission,
and Docker default for candidate execution. No schema migration is required.

Original edited files are preserved in
[the pre-AMD manifest](history/pre-amd-2026-10-31/manifest.json), after the earlier optimization work.
Restore matching files and remove the new AMD settings to roll back; do not restore the earlier
pre-optimization snapshot unless you also intend to remove those optimizations.

Tests in `backend/tests/test_amd_runtime.py` cover config/default compatibility, both HTTP paths,
JSON schemas, stale hosted-model pins, concurrent live/background work, failure isolation,
read-only health, invalid deployments, launcher arguments and Docker defaults.

The original 31 October validation recorded **891 passed, 284 skipped** in the full backend suite
and **68 passed** in the combined AMD and LLM-client contract tests. Shell syntax, offline configuration,
archived checksums and documentation links passed. See the [validation record](amd-validation.json).
