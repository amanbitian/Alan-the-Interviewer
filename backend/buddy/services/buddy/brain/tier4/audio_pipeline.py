"""Port of server/services/alan/brain/tier4/AudioPipeline.ts.

Tier 4 · audio pipeline (business name "Voice analysis") — AI-voice /
voice-clone detection through Reality Defender over the candidate's own
recorded answers. The brain team marks it REQUIRED for production; their
handoff documents the flow (`pipelines/audio/run.py` docstring: download
the per-turn clips, merge them into one file to cut the per-upload cost
3-5×, submit, poll) but ships the module as a stub, so this is the first
implementation of it.

  1. The candidate's utterances come from the session-media descriptor
     (`alanInterview.candidateAudio[]`, clip URLs, webm/m4a/…).
  2. ffmpeg decodes each clip to 16 kHz mono and concatenates them into
     one AAC/m4a file — a format Reality Defender accepts, small enough
     (~50 kbit/s) to stay under its 20 MB audio cap for a long interview.
  3. Presign → PUT → poll `overallStatus` (`RealityDefenderClient`).

Verdicts (confirmed by the brain team, Nov 12 2026): FAKE → AI_VOICE
(fraud: R13 escalates to FAKE); AUTHENTIC / REAL → REAL; SUSPICIOUS (RD's
45-55 band) → VOICE_SUSPICIOUS, recorded but never escalating (R13(b));
anything else or a timeout → INSUFFICIENT_DATA. Switched on by the API key
(`BUDDY_REALITY_DEFENDER_API_KEY`) and `BUDDY_REALITY_DEFENDER_ENABLED`;
without them the pipeline reports NOT_CHECKED, never an error.

Local port. The context is a dict with the TS keys: `{sessionId, media,
logger, config: {apiKey, enabled, baseUrl?}, client?, sleep?}` — `media` is
the run's `Tier4MediaSource` (anything with `load()` returning the
session-media dict), `sleep` takes milliseconds. Upstream every clip URL is a
signed GCS URL fetched over HTTP; locally `MediaService.signed()` hands out
`/api/buddy/media/<path>` URLs for files under `properties.media_dir`, so
those (and plain paths under the media root) are read straight from disk and
only real `http(s)://` URLs are fetched. ffmpeg runs through `subprocess`; a
missing binary is every clip's "decode failed" → `merge_failed`
(INSUFFICIENT_DATA), never an exception.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, TypedDict
from urllib.parse import unquote

import httpx

from buddy.services.buddy.brain.scoring.m5_aggregator import JS_UNDEFINED, js_slice, js_string, js_trim
from buddy.services.buddy.brain.tier4.reality_defender_client import (
    RD_TERMINAL_STATUSES,
    RealityDefenderClient,
    RealityDefenderMediaDetail,
)

logger = logging.getLogger("buddy.audio_pipeline")

TIER4_AUDIO_NOT_CONFIGURED_REASON = "Reality Defender API key not configured (BUDDY_REALITY_DEFENDER_API_KEY)."
TIER4_AUDIO_DISABLED_REASON = "Voice analysis switched off (BUDDY_REALITY_DEFENDER_ENABLED=false)."

# Reality Defender's documented audio upload cap.
RD_MAX_AUDIO_BYTES = 20 * 1024 * 1024
CLIP_DOWNLOAD_TIMEOUT_MS = 30_000
CLIP_MAX_BYTES = 25 * 1024 * 1024
FFMPEG_TIMEOUT_MS = 120_000
# Poll cadence + budget. The post-session job lock is 10 min; this must stay
# well inside it. Up to 30 polls per session: on a free-tier key (~10
# requests/min) some of them answer 429, which `_poll_for_result` rides out.
RD_POLL_INTERVAL_MS = 5_000
RD_POLL_TIMEOUT_MS = 150_000


class AudioPipelineConfig(TypedDict, total=False):
    apiKey: Optional[str]
    enabled: bool
    baseUrl: Optional[str]


class AudioPipelineContext(TypedDict, total=False):
    sessionId: str
    media: Any  # Tier4MediaSource
    logger: Any
    config: AudioPipelineConfig
    # Injectable for tests.
    client: RealityDefenderClient
    sleep: Callable[[float], None]


AudioVerdict = Literal["REAL", "AI_VOICE", "VOICE_SUSPICIOUS", "INSUFFICIENT_DATA"]


def _now_ms() -> int:
    return int(time.time() * 1000)


def map_reality_defender_status(overall_status: Optional[str]) -> AudioVerdict:
    """`overallStatus` → the pipeline verdict. Pure, so the mapping is testable."""
    status = (overall_status if overall_status is not None else "").upper()
    if status in ("FAKE", "MANIPULATED"):
        return "AI_VOICE"
    if status in ("AUTHENTIC", "REAL"):
        return "REAL"
    if status == "SUSPICIOUS":
        return "VOICE_SUSPICIOUS"
    return "INSUFFICIENT_DATA"


def _api_key(config: AudioPipelineConfig) -> str:
    """`(config.apiKey ?? '').trim()`."""
    api_key = config.get("apiKey")
    return js_trim(api_key if api_key is not None else "")


def audio_disabled_result(config: AudioPipelineConfig) -> Dict[str, Any]:
    return {
        "pipeline": "audio",
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": TIER4_AUDIO_NOT_CONFIGURED_REASON if not _api_key(config) else TIER4_AUDIO_DISABLED_REASON,
        "latencyMs": 0,
    }


def is_audio_pipeline_enabled(config: AudioPipelineConfig) -> bool:
    return bool(config.get("enabled")) and bool(_api_key(config))


def _error_message(err: BaseException) -> str:
    """`(err as Error)?.message`. axios words an HTTP failure
    `Request failed with status code N`; httpx's own message embeds the request
    URL — for the PUT, the signed upload URL — which must not land in the
    persisted result, so the axios wording is kept."""
    if isinstance(err, httpx.HTTPStatusError):
        return f"Request failed with status code {err.response.status_code}"
    return str(err)


def _local_clip_path(url: str) -> Optional[Path]:
    """LOCAL: the file behind a clip URL that is not a real `http(s)://` URL —
    a `/api/buddy/media/<path>` URL (`MediaService.signed()`), or a filesystem
    path / object key under `properties.media_dir`. None for http(s) URLs.
    Anything that resolves outside the media root is refused (ValueError)."""
    lowered = url.lower()
    if lowered.startswith(("http://", "https://")):
        return None
    from buddy.old_names import current_media_url  # noqa: PLC0415
    from buddy.services.buddy.media_service import MEDIA_URL_PREFIX, MediaService  # noqa: PLC0415

    media = MediaService()
    url = current_media_url(url)
    if url.startswith(MEDIA_URL_PREFIX):
        key = unquote(url[len(MEDIA_URL_PREFIX) :].split("?")[0].split("#")[0])
        return media.resolve_path(key)
    if url.startswith("file://"):
        url = unquote(url[len("file://") :])
        if len(url) > 2 and url[0] == "/" and url[2] == ":":
            url = url[1:]  # file:///C:/… → C:/… (a Windows drive path)
    root = media.root()
    target = Path(url)
    # On Windows "/etc/hosts" has no drive letter, so Path() does not call it
    # absolute; a rooted path is still a filesystem path, never an object key.
    if not target.is_absolute() and not url.startswith(("/", "\\")):
        return media.resolve_path(url)
    target = target.resolve()
    if root not in target.parents:
        raise ValueError(f"clip path is outside the media root: {url}")
    return target


def _fetch_clip(url: str) -> bytes:
    """One clip's bytes — upstream's
    `axios.get(url, {responseType: 'arraybuffer', timeout, maxContentLength})`."""
    local = _local_clip_path(url)
    if local is not None:
        if local.stat().st_size > CLIP_MAX_BYTES:
            raise ValueError(f"maxContentLength size of {CLIP_MAX_BYTES} exceeded")
        return local.read_bytes()
    chunks: List[bytes] = []
    total = 0
    with httpx.stream("GET", url, timeout=CLIP_DOWNLOAD_TIMEOUT_MS / 1000, follow_redirects=True) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > CLIP_MAX_BYTES:
                raise ValueError(f"maxContentLength size of {CLIP_MAX_BYTES} exceeded")
            chunks.append(chunk)
    return b"".join(chunks)


def run_audio_pipeline(ctx: AudioPipelineContext) -> Dict[str, Any]:
    """Returns a `Tier4AudioResult` dict."""
    started_at = _now_ms()
    config = ctx["config"]
    if not is_audio_pipeline_enabled(config):
        return audio_disabled_result(config)
    log = ctx.get("logger") or logger
    session_id = ctx["sessionId"]

    def done(partial: Dict[str, Any]) -> Dict[str, Any]:
        return {"pipeline": "audio", **partial, "latencyMs": _now_ms() - started_at}

    try:
        media = ctx["media"].load()
    except Exception as err:  # noqa: BLE001
        return done(
            {
                "status": "error",
                "finalVerdict": "INSUFFICIENT_DATA",
                "error": f"ve_media: {_error_message(err)}",
            }
        )
    # `(media?.alanInterview?.candidateAudio ?? []).filter((c) => Boolean(c.audioUrl))`
    candidate_audio = ((media or {}).get("alanInterview") or {}).get("candidateAudio")
    clips = [c for c in (candidate_audio if candidate_audio is not None else []) if c.get("audioUrl")]
    if len(clips) == 0:
        return done(
            {
                "status": "error",
                "finalVerdict": "INSUFFICIENT_DATA",
                "error": "no_candidate_audio",
                "clipsTotal": 0,
                "clipsMerged": 0,
            }
        )

    work_dir = tempfile.mkdtemp(prefix="buddy-tier4-audio-")
    try:
        # 1. Download the clips.
        downloaded: List[str] = []
        for clip in clips:
            sequence_num = js_string(clip.get("sequenceNum", JS_UNDEFINED))
            file = os.path.join(work_dir, f"clip_{sequence_num.rjust(4, '0')}.{clip.get('audioFormat') or 'bin'}")
            try:
                data = _fetch_clip(clip["audioUrl"])
                if len(data) == 0:
                    continue
                with open(file, "wb") as handle:
                    handle.write(data)
                downloaded.append(file)
            except Exception as err:  # noqa: BLE001
                log.warning(
                    "[tier4/audio] clip download failed %s",
                    {"sessionId": session_id, "sequenceNum": clip.get("sequenceNum"), "error": repr(err)},
                )
        if len(downloaded) == 0:
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": "no_clips_downloaded",
                    "clipsTotal": len(clips),
                    "clipsMerged": 0,
                }
            )

        # 2. Merge.
        merged = merge_clips(
            downloaded,
            work_dir,
            lambda msg, extra=None: log.warning(
                "[tier4/audio] %s %s", msg, {"sessionId": session_id, **(extra if extra is not None else {})}
            ),
        )
        if not merged:
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": "merge_failed",
                    "clipsTotal": len(clips),
                    "clipsMerged": len(downloaded),
                }
            )
        with open(merged, "rb") as handle:
            data = handle.read()
        if len(data) > RD_MAX_AUDIO_BYTES:
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": "audio_too_large",
                    "reason": f"merged audio {len(data)} bytes exceeds the 20 MB Reality Defender cap",
                    "clipsTotal": len(clips),
                    "clipsMerged": len(downloaded),
                }
            )

        # 3. Submit + poll.
        client = ctx.get("client")
        if client is None:
            client_args: Dict[str, Any] = {"apiKey": config.get("apiKey")}
            if config.get("baseUrl") is not None:
                client_args["baseUrl"] = config.get("baseUrl")
            client = RealityDefenderClient(client_args)
        request_id: Optional[str] = None
        try:
            presign = client.presign(f"buddy-{session_id}.m4a")
            request_id = presign["requestId"]
            client.upload(presign["signedUrl"], data)
        except Exception as err:  # noqa: BLE001
            log.warning(
                "[tier4/audio] Reality Defender upload failed %s",
                {"sessionId": session_id, "requestId": request_id, "error": repr(err)},
            )
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": f"rd_upload: {js_slice(_error_message(err), 0, 160)}",
                    "requestId": request_id,
                    "clipsTotal": len(clips),
                    "clipsMerged": len(downloaded),
                }
            )

        try:
            detail = _poll_for_result(
                client,
                request_id,
                lambda err: log.warning(
                    "[tier4/audio] Reality Defender poll failed transiently; retrying %s",
                    {"sessionId": session_id, "requestId": request_id, "error": repr(err)},
                ),
                ctx.get("sleep"),
            )
        except Exception as err:  # noqa: BLE001
            log.warning(
                "[tier4/audio] Reality Defender poll failed %s",
                {"sessionId": session_id, "requestId": request_id, "error": repr(err)},
            )
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": f"rd_poll: {js_slice(_error_message(err), 0, 160)}",
                    "requestId": request_id,
                    "clipsTotal": len(clips),
                    "clipsMerged": len(downloaded),
                }
            )
        if not detail:
            return done(
                {
                    "status": "error",
                    "finalVerdict": "INSUFFICIENT_DATA",
                    "error": "rd_timeout",
                    "reason": f"Reality Defender did not finish within {RD_POLL_TIMEOUT_MS // 1000}s",
                    "requestId": request_id,
                    "clipsTotal": len(clips),
                    "clipsMerged": len(downloaded),
                }
            )
        overall_status = detail.get("overallStatus")
        verdict = map_reality_defender_status(overall_status)
        result: Dict[str, Any] = {
            "status": "error" if verdict == "INSUFFICIENT_DATA" else "ok",
            "finalVerdict": verdict,
        }
        # `error` / `reason` are `undefined` (absent) unless they apply.
        if verdict == "INSUFFICIENT_DATA":
            result["error"] = f"rd_{(overall_status if overall_status is not None else 'unknown').lower()}"
        if detail.get("error") is not None:
            result["reason"] = detail.get("error")
        result.update(
            {
                "requestId": request_id,
                "rdStatus": overall_status,
                "rdScore": detail.get("finalScore"),
                "rdModels": detail.get("models"),
                "clipsTotal": len(clips),
                "clipsMerged": len(downloaded),
            }
        )
        return done(result)
    finally:
        try:
            shutil.rmtree(work_dir)
        except FileNotFoundError:
            pass  # `force: true`
        except Exception as err:  # noqa: BLE001
            log.warning(
                "[tier4/audio] scratch cleanup failed %s",
                {"sessionId": session_id, "workDir": work_dir, "error": repr(err)},
            )


def _run_ffmpeg(args: Sequence[str]) -> None:
    """`execFileAsync('ffmpeg', args, {timeout: FFMPEG_TIMEOUT_MS})`: raises when
    the binary is missing (FileNotFoundError), exits non-zero
    (CalledProcessError, with `.stderr`) or overruns the timeout."""
    subprocess.run(  # noqa: S603
        ["ffmpeg", *args],
        timeout=FFMPEG_TIMEOUT_MS / 1000,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    )


def _stderr_of(err: BaseException) -> str:
    """`(e?.stderr ?? '').slice(0, 300)`."""
    stderr = getattr(err, "stderr", None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    return js_slice(stderr if isinstance(stderr, str) else "", 0, 300)


def merge_clips(
    clips: Sequence[str],
    work_dir: str,
    log: Callable[..., None],
) -> Optional[str]:
    """Decode each clip to 16 kHz mono WAV (so the concat demuxer sees identical
    streams whatever the browser recorded), then concatenate and encode once
    as AAC/m4a. Returns the merged path, or None (logged) on any ffmpeg failure."""
    wavs: List[str] = []
    for clip in clips:
        wav = f"{clip}.wav"
        try:
            _run_ffmpeg(
                [
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    clip,
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-vn",
                    "-f",
                    "wav",
                    wav,
                ]
            )
            wavs.append(wav)
        except Exception as err:  # noqa: BLE001
            log(
                "clip decode failed; skipped",
                {
                    "clip": os.path.basename(clip),
                    "error": repr(err),
                    "stderr": _stderr_of(err),
                },
            )
    if len(wavs) == 0:
        return None
    list_file = os.path.join(work_dir, "clips.txt")
    with open(list_file, "w", encoding="utf-8") as handle:
        handle.write("\n".join("file '" + w.replace("'", "'\\''") + "'" for w in wavs))
    merged = os.path.join(work_dir, "merged.m4a")
    try:
        _run_ffmpeg(
            [
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                list_file,
                "-c:a",
                "aac",
                "-b:a",
                "48k",
                "-ac",
                "1",
                "-ar",
                "16000",
                merged,
            ]
        )
    except Exception as err:  # noqa: BLE001
        log(
            "clip concat failed",
            {
                "error": repr(err),
                "stderr": _stderr_of(err),
            },
        )
        return None
    return merged


def is_transient_poll_error(err: Any) -> bool:
    """True for a poll failure worth retrying within the budget: a rate limit
    (429), a server error, or no response at all. Anything else (401, 404, a
    malformed body) is final and propagates.

    httpx twin of `axios.isAxiosError(err)` + `err.response?.status`: an
    `HTTPStatusError` carries the response; any other `RequestError`
    (timeout, connection failure, …) means there was none."""
    if isinstance(err, httpx.HTTPStatusError):
        status = err.response.status_code
        return status == 429 or status >= 500
    return isinstance(err, httpx.RequestError)


def _poll_for_result(
    client: Any,
    request_id: str,
    on_transient_error: Callable[[Exception], None],
    sleep: Optional[Callable[[float], None]] = None,
) -> Optional[RealityDefenderMediaDetail]:
    """`sleep` takes milliseconds, like the TS."""
    if sleep is None:
        sleep = lambda ms: time.sleep(ms / 1000)  # noqa: E731
    deadline = _now_ms() + RD_POLL_TIMEOUT_MS
    while _now_ms() < deadline:
        try:
            detail = client.get_media_detail(request_id)
            status = detail.get("overallStatus")
            status = status if status is not None else ""
            models_settled = all(m.get("status") != "ANALYZING" for m in detail.get("models") or [])
            if status in RD_TERMINAL_STATUSES and models_settled:
                return detail
        except Exception as err:  # noqa: BLE001
            if not is_transient_poll_error(err):
                raise
            on_transient_error(err)
        sleep(RD_POLL_INTERVAL_MS)
    return None
