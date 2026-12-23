"""Centralised config — Python equivalent of `server/services/properties.ts`
(the `externalServicesConfig.buddy` block), adapted for a local-only setup.

Every value comes from the environment (a `.env` file in the project root is
loaded automatically). The hosted providers (Anthropic, OpenAI, Cartesia,
Dyte, GCS, Mixpanel) are replaced by local equivalents:

* LLM   -> any OpenAI-compatible server (Ollama by default)
* STT   -> faster-whisper (optional) or the browser's transcript
* TTS   -> browser speechSynthesis (optional: macOS `say`)
* Media -> local disk under BUDDY_DATA_DIR
* Tier 4 face models (GCS bucket upstream) -> a local directory
  (`BUDDY_FACE_MODELS_DIR`, default `<BUDDY_DATA_DIR>/models/face`)

Reality Defender (Tier 4 voice analysis) stays the hosted API it is upstream;
it is off until `BUDDY_REALITY_DEFENDER_API_KEY` is set.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from buddy.old_names import adopt_old_env

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    # Within the file the LAST assignment of a name wins (so settings appended
    # to an existing .env take effect, and run.sh reads the file the same way);
    # a variable already set in the real environment still wins over the file.
    values: dict[str, str] = {}
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    adopt_old_env(values)   # a .env written before the rename
    for key, value in values.items():
        os.environ.setdefault(key, value)


_load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))  # type: ignore[arg-type]
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    value = _env(name)
    if value is None:
        return default
    return value.lower() in ("1", "true", "yes", "on")


DEV_JWT_SECRET = "alan-local-dev-secret"  # local default; refused when auth is on


@dataclass(frozen=True)
class LlmConfig:
    runtime: str = field(default_factory=lambda: _env("BUDDY_LLM_RUNTIME", "default"))
    amd_gateway_url: str = field(default_factory=lambda: _env("BUDDY_AMD_GATEWAY_URL", "http://127.0.0.1:8090"))
    amd_fast_lane: str = field(default_factory=lambda: _env("BUDDY_AMD_FAST_LANE", "9070xt"))
    amd_background_lane: str = field(default_factory=lambda: _env("BUDDY_AMD_BACKGROUND_LANE", "r9700"))
    # AMD profile: the gateway serves models in coding-agent mode, where a
    # reasoning model thinks by default. Calls outside BUDDY_LLM_THINK_CALL_TYPES
    # (the live evaluator above all: 384-512 output tokens) ask it not to, so
    # the answer is not spent on hidden reasoning. False = send nothing and
    # leave the loaded model's own default.
    amd_suppress_thinking: bool = field(default_factory=lambda: _bool("BUDDY_AMD_SUPPRESS_THINKING", True))
    # Local models only: temperature 0 and a fixed seed on every call, so the
    # same interview gets the same live judgements, plan wording and verdict
    # each time. On by default in improved fidelity mode.
    repeatable: bool = field(
        default_factory=lambda: _bool(
            "BUDDY_LLM_REPEATABLE", (_env("BUDDY_FIDELITY_MODE", "improved") or "improved") != "production"
        )
    )
    seed: int = field(default_factory=lambda: _int("BUDDY_LLM_SEED", 42))
    # OpenAI-compatible endpoint. Ollama: http://localhost:11434/v1,
    # LM Studio: http://localhost:1234/v1, llama.cpp server: http://localhost:8080/v1
    base_url: str = field(default_factory=lambda: _env("BUDDY_LLM_BASE_URL", "http://localhost:11434/v1"))
    api_key: str = field(default_factory=lambda: _env("BUDDY_LLM_API_KEY", "ollama"))
    # Used when a prompt row has no model_id. Mirrors the per-tier defaults of
    # the hosted build: "smart" for M1/M5 (long, batch), "fast" for M4 (hot path).
    default_model: str = field(default_factory=lambda: _env("BUDDY_LLM_MODEL", "qwen2.5:7b-instruct"))
    fast_model: str = field(default_factory=lambda: _env("BUDDY_LLM_FAST_MODEL") or _env("BUDDY_LLM_MODEL", "qwen2.5:7b-instruct"))
    # A vision-capable model on the same server, for the M5 v4 Tier 4 image
    # checks (face verification, background analysis, screen recording
    # analysis). None → those three prompt rows are seeded inactive: a
    # text-only model cannot read images, and an active row IS the switch.
    vision_model: str | None = field(default_factory=lambda: (_env("BUDDY_LLM_VISION_MODEL") or "").strip() or None)
    # Ask the server for JSON output when the call expects JSON (Ollama/LM Studio support it).
    json_mode: bool = field(default_factory=lambda: _bool("BUDDY_LLM_JSON_MODE", True))
    # Local models are slower than hosted ones; scale every call timeout.
    timeout_multiplier: float = field(default_factory=lambda: float(_env("BUDDY_LLM_TIMEOUT_MULTIPLIER", "4")))
    max_concurrent: int = field(default_factory=lambda: _int("BUDDY_LLM_MAX_CONCURRENT", 2))
    circuit_breaker_threshold: int = field(default_factory=lambda: _int("BUDDY_LLM_CB_THRESHOLD", 5))
    circuit_breaker_window_ms: int = field(default_factory=lambda: _int("BUDDY_LLM_CB_WINDOW_MS", 30000))
    num_ctx: int = field(default_factory=lambda: _int("BUDDY_LLM_NUM_CTX", 16384))
    # Optional hosted providers (only used if a prompt is pinned to such a model).
    anthropic_api_key: str | None = field(default_factory=lambda: _env("BUDDY_ANTHROPIC_API_KEY"))
    openai_api_key: str | None = field(default_factory=lambda: _env("OPENAI_BUDDY_API_KEY"))
    fallback_enabled: bool = field(default_factory=lambda: _bool("BUDDY_BRAIN_FALLBACK_ENABLED", False))

    # ── latency (conversation/reduce_latency.md, roadmap B2/B12) ──────────
    # Separate server for the live hot path (M4, follow-ups, m4_tech, tech_hint)
    # so background scoring can never evict its prompt cache (lever L1). Empty =
    # same server as BUDDY_LLM_BASE_URL.
    fast_base_url: str | None = field(default_factory=lambda: _env("BUDDY_LLM_FAST_BASE_URL"))
    # Context window for fast-tier calls (live prompts are ~4k tokens).
    num_ctx_fast: int = field(default_factory=lambda: _int("BUDDY_LLM_NUM_CTX_FAST", 8192))
    # Largest window a single call may be given when its prompt would not fit
    # its normal one (Ollama only; see `BrainLlmClient._num_ctx_for_request`).
    # Set it equal to BUDDY_LLM_NUM_CTX to switch the automatic bump off.
    num_ctx_max: int = field(default_factory=lambda: _int("BUDDY_LLM_NUM_CTX_MAX", 32768))
    # Call types that may "think" (Qwen 3.x / Gemma 4 `think` flag). Everything
    # else is sent think=false. Ollama ignores the flag for models without it.
    think_call_types: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            t.strip()
            for t in (
                _env(
                    "BUDDY_LLM_THINK_CALL_TYPES",
                    "m1_plan,m1_domain,m5_scorer,m5_scorer_domain,m1_tech",
                )
                or ""
            ).split(",")
            if t.strip()
        )
    )
    # Ollama keep_alive for every call ("-1" = keep the model loaded forever).
    keep_alive: str = field(default_factory=lambda: _env("BUDDY_LLM_KEEP_ALIVE", "-1"))
    # Priority gate: background calls wait while a live call ran within this
    # many seconds, up to the max wait (then proceed anyway).
    live_priority_window_s: int = field(default_factory=lambda: _int("BUDDY_LLM_LIVE_PRIORITY_WINDOW_S", 60))
    background_max_wait_s: int = field(default_factory=lambda: _int("BUDDY_LLM_BACKGROUND_MAX_WAIT_S", 900))
    # Prefill the live prompt prefix when an interview starts (lever L2/C4).
    warm_up: bool = field(default_factory=lambda: _bool("BUDDY_LLM_WARM_UP", True))
    # Ollama `format` with a JSON schema instead of plain "json" when the caller
    # supplies one (lever L16).
    json_schema_mode: bool = field(default_factory=lambda: _bool("BUDDY_LLM_JSON_SCHEMA", True))
    # One time budget per live call that covers the wait for a free slot, every
    # attempt and the back-off between them (the call type's timeout, scaled for
    # a local model). Off = each attempt gets the full timeout again and the wait
    # for a slot has no limit (the old behaviour).
    live_deadline: bool = field(default_factory=lambda: _bool("BUDDY_LLM_LIVE_DEADLINE", True))
    # Run the prepared-follow-up pick at the same time as the live judge instead
    # of after it (see brain_orchestrator). Off by default: it spends a model call
    # on turns that turn out not to need a follow-up, so measure it first.
    speculative_probe_pick: bool = field(default_factory=lambda: _bool("BUDDY_LLM_SPECULATIVE_PROBE_PICK", False))
    # Run the live judge while the candidate is still pausing, on the answer so
    # far (see brain/speculative_judge.py). Used only when the real turn would send
    # the model exactly the same input; otherwise the turn judges as usual. A run
    # that is not used costs one model call, so it is off until measured.
    speculative_judge: bool = field(default_factory=lambda: _bool("BUDDY_LLM_SPECULATIVE_JUDGE", False))
    # The live second opinion on a damning verdict (m4_correctness_review) runs
    # inside the candidate's turn, so it gets this many seconds in total (slot
    # wait, attempts, back-off) and does not wait out the live-priority window
    # that holds back other background work. Past it the fast verdict stands.
    # 0 = off (the old behaviour: background queueing, no limit but the timeout).
    correctness_review_budget_s: float = field(default_factory=lambda: _int("BUDDY_LLM_CORRECTNESS_REVIEW_BUDGET_S", 8))

    def __post_init__(self) -> None:
        if self.runtime not in ("default", "amd_dual_gpu"):
            raise ValueError("BUDDY_LLM_RUNTIME must be default or amd_dual_gpu")
        if self.runtime != "amd_dual_gpu":
            return
        root = self.amd_gateway_url.rstrip("/")
        url = urlsplit(root)
        if (url.scheme not in ("http", "https") or not url.hostname or url.path
                or url.query or url.fragment or url.username or url.password):
            raise ValueError("BUDDY_AMD_GATEWAY_URL must be an http(s) origin, e.g. http://127.0.0.1:8090")
        lanes = (self.amd_fast_lane, self.amd_background_lane)
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", lane) for lane in lanes) or lanes[0] == lanes[1]:
            raise ValueError("AMD fast/background lanes must be distinct lane keys from /api/bootstrap")
        # A profile is authoritative, including over old Ollama settings in .env.
        # Lane aliases use preloaded models; Buddy does not load/evict GPU assets.
        for name, value in {
            "amd_gateway_url": root,
            "base_url": f"{root}/v1/{self.amd_background_lane}/scorer",
            "fast_base_url": f"{root}/v1/{self.amd_fast_lane}/interviewer",
            "default_model": f"dgpu:{self.amd_background_lane}",
            "fast_model": f"dgpu:{self.amd_fast_lane}",
            "api_key": _env("BUDDY_AMD_PROJECT", "alan-tech"),
            "fallback_enabled": False,
        }.items():
            object.__setattr__(self, name, value)


@dataclass(frozen=True)
class SpeechConfig:
    # "whisper" (faster-whisper, local), "client" (trust the browser transcript)
    # or "auto" (whisper when faster-whisper is installed, else client — B11).
    stt_provider: str = field(default_factory=lambda: _env("BUDDY_STT_PROVIDER", "auto"))
    # Improved mode listens with small.en: half the word errors of base.en on the
    # recorded answers, and early transcription hides its extra time.
    whisper_model: str = field(
        default_factory=lambda: _env(
            "BUDDY_WHISPER_MODEL",
            "base.en" if (_env("BUDDY_FIDELITY_MODE", "improved") or "improved") == "production" else "small.en",
        )
    )
    # Where the model runs: "auto" (CUDA if present, else CPU), "cpu", "cuda".
    whisper_device: str = field(default_factory=lambda: _env("BUDDY_WHISPER_DEVICE", "auto"))
    # CTranslate2 compute type ("int8" is the fast CPU default).
    whisper_compute_type: str = field(default_factory=lambda: _env("BUDDY_WHISPER_COMPUTE_TYPE", "int8"))
    # CPU threads for transcription; 0 = the library default.
    whisper_cpu_threads: int = field(default_factory=lambda: _int("BUDDY_WHISPER_CPU_THREADS", 0))
    # Load the Whisper model at server start instead of on the first answer.
    whisper_preload: bool = field(default_factory=lambda: _bool("BUDDY_WHISPER_PRELOAD", True))
    # Tell Whisper which names to expect (tools, technical terms), taken from
    # the session's interview plan. On by default in improved fidelity mode
    # since the 30 Nov 2026 check on 15 recorded answers (it fixed "PowerBuy" →
    # "Power BI" and invented nothing); off in production mode.
    whisper_vocabulary: bool = field(
        default_factory=lambda: _bool(
            "BUDDY_WHISPER_VOCABULARY", (_env("BUDDY_FIDELITY_MODE", "improved") or "improved") != "production"
        )
    )
    # "browser" (client speechSynthesis) or "say" (macOS `say` -> wav)
    tts_provider: str = field(default_factory=lambda: _env("BUDDY_TTS_PROVIDER", "browser"))
    tts_voice: str = field(default_factory=lambda: _env("BUDDY_TTS_VOICE", "Samantha"))
    turn_profile: str = field(default_factory=lambda: _env("BUDDY_TURN_PROFILE", "patient"))


@dataclass(frozen=True)
class RealityDefenderConfig:
    """`externalServicesConfig.buddy.realityDefender` — Reality Defender, the
    Tier 4 voice-analysis (AI-voice / voice-clone) provider of the M5 v4 fraud
    stack (`brain/tier4/audio_pipeline.py`). Without a key the pipeline reports
    NOT_CHECKED, never an error."""

    api_key: str | None = field(default_factory=lambda: _env("BUDDY_REALITY_DEFENDER_API_KEY"))
    # Kill switch independent of the key (the brain's BUDDY_RD_ENABLED). As
    # upstream (`!== 'false'`): only the literal `false` switches it off.
    enabled: bool = field(default_factory=lambda: os.environ.get("BUDDY_REALITY_DEFENDER_ENABLED") != "false")
    base_url: str = field(
        default_factory=lambda: _env("BUDDY_REALITY_DEFENDER_BASE_URL", "https://api.prd.realitydefender.xyz")
    )

    def as_dict(self) -> dict:
        """The upstream object / `AudioPipelineConfig` dict (`apiKey`, `enabled`, `baseUrl`)."""
        return {"apiKey": self.api_key, "enabled": self.enabled, "baseUrl": self.base_url}


@dataclass(frozen=True)
class FaceVerifySettings:
    """`externalServicesConfig.buddy.faceVerify` — Tier 4 face verification
    (`brain/tier4/face`). Hosted: a GCS bucket + prefix holding det_10g.onnx
    and adaface_ir_101.onnx. Local: a DIRECTORY holding the same two files
    (sha256-pinned in `face_verify_config.py`), read into memory on first use;
    directory or files absent -> the face check runs its GPT-only leg."""

    models_dir: Path
    # Channel order the AdaFace export expects: bgr (the public export, default) or rgb.
    recognition_input: str = "bgr"

    def as_dict(self) -> dict:
        """The `FaceVerifyConfig` dict with the upstream keys: `bucket` is the
        models directory, `prefix` (a sub-path inside it) is empty locally."""
        return {"bucket": str(self.models_dir), "prefix": "", "recognitionInput": self.recognition_input}


@dataclass(frozen=True)
class Properties:
    feature_enabled: bool = field(default_factory=lambda: _bool("BUDDY_FEATURE_ENABLED", True))
    database_url: str = field(default_factory=lambda: _env("BUDDY_DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'data' / 'alan.db'}"))
    data_dir: Path = field(default_factory=lambda: Path(_env("BUDDY_DATA_DIR", str(PROJECT_ROOT / "data"))))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", DEV_JWT_SECRET))
    # Local fix: media URLs are signed with their own key (BUDDY_MEDIA_SECRET);
    # when unset, a key derived from the JWT secret, never the JWT secret itself.
    media_secret: str = field(default_factory=lambda: _env("BUDDY_MEDIA_SECRET", ""))
    jwt_token_life_hours: int = field(default_factory=lambda: _int("JWT_TOKEN_LIFE_HOURS", 24))
    # Local mode: when true, requests without a token act as user 1 / admin.
    auth_disabled: bool = field(default_factory=lambda: _bool("BUDDY_AUTH_DISABLED", True))
    prompt_plan_cache_ttl_seconds: int = field(default_factory=lambda: _int("BUDDY_PROMPT_PLAN_CACHE_TTL_SECONDS", 14400))
    job_workers: int = field(default_factory=lambda: _int("BUDDY_JOB_WORKERS", 2))
    resume_enabled: bool = field(default_factory=lambda: _bool("BUDDY_RESUME_SCORER", True))
    llm: LlmConfig = field(default_factory=LlmConfig)
    speech: SpeechConfig = field(default_factory=SpeechConfig)
    # docs/local-buddy-roadmap.md §0. "production" reproduces the hosted build
    # exactly, bugs included (parity tests pin it); "improved" applies the
    # fidelity-gated fixes (B4, B5, B8–B10, B14–B18). Buddy Tech defaults to improved.
    fidelity_mode: str = field(
        default_factory=lambda: "production" if _env("BUDDY_FIDELITY_MODE", "improved") == "production" else "improved"
    )
    # B6: refuse non-localhost binds unless explicitly allowed, and never with auth off.
    allow_remote: bool = field(default_factory=lambda: _bool("BUDDY_ALLOW_REMOTE", False))
    # B6: lifetime of HMAC-signed media URLs.
    media_url_ttl_seconds: int = field(default_factory=lambda: _int("BUDDY_MEDIA_URL_TTL_SECONDS", 3600))
    # P5.2: nightly backups kept this many days (scripts/backup.py).
    backup_retention_days: int = field(default_factory=lambda: _int("BUDDY_BACKUP_RETENTION_DAYS", 14))
    reality_defender: RealityDefenderConfig = field(default_factory=RealityDefenderConfig)
    # Overrides the default `<data_dir>/models/face` (see `face_verify`).
    face_models_dir_override: str | None = field(default_factory=lambda: _env("BUDDY_FACE_MODELS_DIR"))
    face_recognition_input: str = field(
        default_factory=lambda: "rgb" if os.environ.get("BUDDY_FACE_RECOGNITION_INPUT") == "rgb" else "bgr"
    )
    prompts_dir: Path = BACKEND_ROOT / "prompts" / "defaults"

    @property
    def improved(self) -> bool:
        return self.fidelity_mode == "improved"

    @property
    def media_dir(self) -> Path:
        path = self.data_dir / "media"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def face_verify(self) -> FaceVerifySettings:
        # The directory is NOT created here: its absence is what "not
        # configured" means (`is_face_verify_configured`).
        models_dir = (
            Path(self.face_models_dir_override).expanduser()
            if self.face_models_dir_override
            else self.data_dir / "models" / "face"
        )
        return FaceVerifySettings(models_dir=models_dir, recognition_input=self.face_recognition_input)


@lru_cache(maxsize=1)
def get_properties() -> Properties:
    props = Properties()
    props.data_dir.mkdir(parents=True, exist_ok=True)
    return props
