# Start Buddy's voice server (cloned voice) on 127.0.0.1:18095.
# Uses the GPU environment (voice\.venv-rocm: AMD ROCm PyTorch, R9700) when it exists,
# otherwise the CPU one (voice\.venv; about 3x slower than real time).
# The Chatterbox model (~3.2 GB) is in the Hugging Face cache after the first run.
# Options: $env:BUDDY_VOICE_DEVICE = "cuda:1" (9070 XT) or "cpu"; $env:BUDDY_VOICE_STEPS = 4..10.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:HF_HUB_OFFLINE = "1"
$py = if (Test-Path "$here\.venv-rocm\Scripts\python.exe") { "$here\.venv-rocm\Scripts\python.exe" } else { "$here\.venv\Scripts\python.exe" }
& $py "$here\server.py"
