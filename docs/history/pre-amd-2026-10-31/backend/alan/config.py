"""Centralised config — Python equivalent of `server/services/properties.ts`
(the `externalServicesConfig.alan` block), adapted for a local-only setup.

Every value comes from the environment (a `.env` file in the project root is
loaded automatically). The hosted providers (Anthropic, OpenAI, Cartesia,
Dyte, GCS, Mixpanel) are replaced by local equivalents:

* LLM   -> any OpenAI-compatible server (Ollama by default)
* STT   -> faster-whisper (optional) or the browser's transcript
* TTS   -> browser speechSynthesis (optional: macOS `say`)
* Media -> local disk under ALAN_DATA_DIR
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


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


@dataclass(frozen=True)
class LlmConfig:
    # OpenAI-compatible endpoint. Ollama: http://localhost:11434/v1,
    # LM Studio: http://localhost:1234/v1, llama.cpp server: http://localhost:8080/v1
    base_url: str = field(default_factory=lambda: _env("ALAN_LLM_BASE_URL", "http://localhost:11434/v1"))
    api_key: str = field(default_factory=lambda: _env("ALAN_LLM_API_KEY", "ollama"))
    # Used when a prompt row has no model_id. Mirrors the per-tier defaults of
    # the hosted build: "smart" for M1/M5 (long, batch), "fast" for M4 (hot path).
    default_model: str = field(default_factory=lambda: _env("ALAN_LLM_MODEL", "qwen2.5:7b-instruct"))
    fast_model: str = field(default_factory=lambda: _env("ALAN_LLM_FAST_MODEL") or _env("ALAN_LLM_MODEL", "qwen2.5:7b-instruct"))
    # Ask the server for JSON output when the call expects JSON (Ollama/LM Studio support it).
    json_mode: bool = field(default_factory=lambda: _bool("ALAN_LLM_JSON_MODE", True))
    # Local models are slower than hosted ones; scale every call timeout.
    timeout_multiplier: float = field(default_factory=lambda: float(_env("ALAN_LLM_TIMEOUT_MULTIPLIER", "4")))
    max_concurrent: int = field(default_factory=lambda: _int("ALAN_LLM_MAX_CONCURRENT", 2))
    circuit_breaker_threshold: int = field(default_factory=lambda: _int("ALAN_LLM_CB_THRESHOLD", 5))
    circuit_breaker_window_ms: int = field(default_factory=lambda: _int("ALAN_LLM_CB_WINDOW_MS", 30000))
    num_ctx: int = field(default_factory=lambda: _int("ALAN_LLM_NUM_CTX", 16384))
    # Optional hosted providers (only used if a prompt is pinned to such a model).
    anthropic_api_key: str | None = field(default_factory=lambda: _env("ALAN_ANTHROPIC_API_KEY"))
    openai_api_key: str | None = field(default_factory=lambda: _env("OPENAI_ALAN_API_KEY"))
    fallback_enabled: bool = field(default_factory=lambda: _bool("ALAN_BRAIN_FALLBACK_ENABLED", False))

    # ── latency (conversation/reduce_latency.md, roadmap B2/B12) ──────────
    # Separate server for the live hot path (M4, follow-ups, m4_tech, tech_hint)
    # so background scoring can never evict its prompt cache (lever L1). Empty =
    # same server as ALAN_LLM_BASE_URL.
    fast_base_url: str | None = field(default_factory=lambda: _env("ALAN_LLM_FAST_BASE_URL"))
    # Context window for fast-tier calls (live prompts are ~4k tokens).
    num_ctx_fast: int = field(default_factory=lambda: _int("ALAN_LLM_NUM_CTX_FAST", 8192))
    # Call types that may "think" (Qwen 3.x / Gemma 4 `think` flag). Everything
    # else is sent think=false. Ollama ignores the flag for models without it.
    think_call_types: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            t.strip()
            for t in (
                _env(
                    "ALAN_LLM_THINK_CALL_TYPES",
                    "m1_plan,m1_domain,m5_scorer,m5_scorer_domain,m5_scorer_summary,m1_tech,m5_tech",
                )
                or ""
            ).split(",")
            if t.strip()
        )
    )
    # Ollama keep_alive for every call ("-1" = keep the model loaded forever).
    keep_alive: str = field(default_factory=lambda: _env("ALAN_LLM_KEEP_ALIVE", "-1"))
    # Priority gate: background calls wait while a live call ran within this
    # many seconds, up to the max wait (then proceed anyway).
    live_priority_window_s: int = field(default_factory=lambda: _int("ALAN_LLM_LIVE_PRIORITY_WINDOW_S", 60))
    background_max_wait_s: int = field(default_factory=lambda: _int("ALAN_LLM_BACKGROUND_MAX_WAIT_S", 900))
    # Prefill the live prompt prefix when an interview starts (lever L2/C4).
    warm_up: bool = field(default_factory=lambda: _bool("ALAN_LLM_WARM_UP", True))
    # Ollama `format` with a JSON schema instead of plain "json" when the caller
    # supplies one (lever L16).
    json_schema_mode: bool = field(default_factory=lambda: _bool("ALAN_LLM_JSON_SCHEMA", True))


@dataclass(frozen=True)
class SpeechConfig:
    # "whisper" (faster-whisper, local), "client" (trust the browser transcript)
    # or "auto" (whisper when faster-whisper is installed, else client — B11).
    stt_provider: str = field(default_factory=lambda: _env("ALAN_STT_PROVIDER", "auto"))
    whisper_model: str = field(default_factory=lambda: _env("ALAN_WHISPER_MODEL", "base.en"))
    # "browser" (client speechSynthesis) or "say" (macOS `say` -> wav)
    tts_provider: str = field(default_factory=lambda: _env("ALAN_TTS_PROVIDER", "browser"))
    tts_voice: str = field(default_factory=lambda: _env("ALAN_TTS_VOICE", "Samantha"))
    turn_profile: str = field(default_factory=lambda: _env("ALAN_TURN_PROFILE", "patient"))


@dataclass(frozen=True)
class Properties:
    feature_enabled: bool = field(default_factory=lambda: _bool("ALAN_FEATURE_ENABLED", True))
    database_url: str = field(default_factory=lambda: _env("ALAN_DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'data' / 'alan.db'}"))
    data_dir: Path = field(default_factory=lambda: Path(_env("ALAN_DATA_DIR", str(PROJECT_ROOT / "data"))))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", "alan-local-dev-secret"))
    jwt_token_life_hours: int = field(default_factory=lambda: _int("JWT_TOKEN_LIFE_HOURS", 24))
    # Local mode: when true, requests without a token act as user 1 / admin.
    auth_disabled: bool = field(default_factory=lambda: _bool("ALAN_AUTH_DISABLED", True))
    prompt_plan_cache_ttl_seconds: int = field(default_factory=lambda: _int("ALAN_PROMPT_PLAN_CACHE_TTL_SECONDS", 14400))
    job_workers: int = field(default_factory=lambda: _int("ALAN_JOB_WORKERS", 2))
    llm: LlmConfig = field(default_factory=LlmConfig)
    speech: SpeechConfig = field(default_factory=SpeechConfig)
    # docs/local-alan-roadmap.md §0. "production" reproduces the hosted build
    # exactly, bugs included (parity tests pin it); "improved" applies the
    # fidelity-gated fixes (B4, B5, B8–B10, B14–B18). Alan Tech defaults to improved.
    fidelity_mode: str = field(
        default_factory=lambda: "production" if _env("ALAN_FIDELITY_MODE", "improved") == "production" else "improved"
    )
    # B6: refuse non-localhost binds unless explicitly allowed, and never with auth off.
    allow_remote: bool = field(default_factory=lambda: _bool("ALAN_ALLOW_REMOTE", False))
    # B6: lifetime of HMAC-signed media URLs.
    media_url_ttl_seconds: int = field(default_factory=lambda: _int("ALAN_MEDIA_URL_TTL_SECONDS", 3600))
    # P5.2: nightly backups kept this many days (scripts/backup.py).
    backup_retention_days: int = field(default_factory=lambda: _int("ALAN_BACKUP_RETENTION_DAYS", 14))
    prompts_dir: Path = BACKEND_ROOT / "prompts" / "defaults"

    @property
    def improved(self) -> bool:
        return self.fidelity_mode == "improved"

    @property
    def media_dir(self) -> Path:
        path = self.data_dir / "media"
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache(maxsize=1)
def get_properties() -> Properties:
    props = Properties()
    props.data_dir.mkdir(parents=True, exist_ok=True)
    return props
