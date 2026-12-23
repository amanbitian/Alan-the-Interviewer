"""Tier 4 deep-media checks (vision core): pipelines, runner, media source.

Python ports of
  * test/server/unit/services/alan/Tier4Log.test.ts (all cases), and
  * the Tier 4 cases of test/server/unit/services/alan/M5FraudStack.test.ts
    that do not need the face models: VisionVerdict parsers, Tier4Compact,
    screen-snapshot offsets, IdentityPipeline with a fake AdaFace verifier,
    curtain frame sampling;
plus local pipeline / runner tests with a fake brain client over temp media
files and a temp SQLite DB: identity GPT-only path, curtain sampling +
majority rules, video frame naming + fail-closed rules, runner combine
FRAUD / SUSPICIOUS / REAL, a pipeline that raises, gates off, and
`buddy_session_media.get_buddy_session_media`.

Nothing here rebinds the process-wide DB engine at import time: the `env`
fixture swaps `buddy.db.SessionLocal` and the `MediaService` singleton for the
duration of one test and puts both back.
"""
from __future__ import annotations

import logging
import sys
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import buddy.db as buddy_db  # noqa: E402
import buddy.models  # noqa: E402,F401  (registers every mapper on Base.metadata)
from buddy import metrics  # noqa: E402
from buddy.container import Container  # noqa: E402
from buddy.models.buddy import (  # noqa: E402
    BuddyBrainPrompt,
    BuddyInterviewSession,
    BuddyInterviewTurn,
    BuddyMediaArtifact,
    BuddyProfileSnapshot,
)
from buddy.models.platform import VideoRecording  # noqa: E402
from buddy.services.buddy import buddy_session_media as asm  # noqa: E402
from buddy.services.buddy.brain.brain_errors import BrainAttemptFailure, BrainUnavailableError  # noqa: E402
from buddy.services.buddy.brain.prompt_store import PromptStore, SystemPromptConfig  # noqa: E402
from buddy.services.buddy.brain.tier4 import media_source as media_source_module  # noqa: E402
from buddy.services.buddy.brain.tier4 import tier4_runner as runner_module  # noqa: E402
from buddy.services.buddy.brain.tier4.curtain_pipeline import (  # noqa: E402
    CURTAIN_SAMPLE_SIZE,
    CURTAIN_SYSTEM_MESSAGE,
    run_curtain_pipeline,
    sample_evenly,
)
from buddy.services.buddy.brain.tier4.identity_pipeline import ADAFACE_NOT_AVAILABLE, run_identity_pipeline  # noqa: E402
from buddy.services.buddy.brain.tier4.media_source import DownloadedImage, Tier4MediaSource  # noqa: E402
from buddy.services.buddy.brain.tier4.tier4_compact import (  # noqa: E402
    combine_tier4,
    compact_tier4_for_m5,
)
from buddy.services.buddy.brain.tier4.tier4_context import (  # noqa: E402
    VISION_SYSTEM_MESSAGE,
    classify_with_vision,
    map_with_concurrency,
)
from buddy.services.buddy.brain.tier4.tier4_log import TIER4_CHECK_NAMES, tier4_pipeline_log_entry  # noqa: E402
from buddy.services.buddy.brain.tier4.tier4_runner import (  # noqa: E402
    TIER4_PROMPT_KEYS,
    Tier4Runner,
    any_tier4_gate,
)
from buddy.services.buddy.brain.tier4.video_pipeline import run_video_pipeline, screen_frame_name  # noqa: E402
from buddy.services.buddy.brain.tier4.vision_verdict import (  # noqa: E402
    combine_identity_verdict,
    decide_curtain_verdict,
    decide_frame_set_verdict,
    parse_curtain_verdict,
    parse_identity_verdict,
    parse_video_verdict,
)
from buddy.services.buddy.media_service import MediaService  # noqa: E402

LOGGER = logging.getLogger("buddy.tests.tier4")

TIER4_AUDIO_NOT_CONFIGURED_REASON = "Reality Defender API key not configured (BUDDY_REALITY_DEFENDER_API_KEY)."

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-bytes" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"png-bytes" * 20


def matches(actual, expected) -> bool:
    """jest `toMatchObject`: every expected key is present with a matching value."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and matches(actual[k], v) for k, v in expected.items())
    return actual == expected


def assert_matches(actual, expected):
    assert matches(actual, expected), f"{actual!r} does not match {expected!r}"


# ════════════════════════════════════════════════════════════════════════════
# Port of Tier4Log.test.ts — "Tier 4 per-pipeline log lines"
# ════════════════════════════════════════════════════════════════════════════


def test_log_names_every_pipeline():
    assert sorted(TIER4_CHECK_NAMES.keys()) == ["audio", "curtain", "identity", "video"]


def test_log_switched_off_check_is_an_info_skipped_line_carrying_the_reason():
    result = {
        "pipeline": "audio",
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": TIER4_AUDIO_NOT_CONFIGURED_REASON,
        "latencyMs": 0,
    }
    assert tier4_pipeline_log_entry(result) == {
        "level": "info",
        "msg": "[tier4/audio] voice analysis skipped",
        "fields": {
            "pipeline": "audio",
            "check": "voice analysis",
            "status": "disabled",
            "verdict": "NOT_CHECKED",
            "reason": TIER4_AUDIO_NOT_CONFIGURED_REASON,
            "latencyMs": 0,
        },
    }


def test_log_check_that_could_not_run_is_a_warn_insufficient_data_line_with_tag_and_counts():
    result = {
        "pipeline": "video",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "no_screen_snapshots",
        "reason": "No screen snapshots were captured for this session.",
        "framesTotal": 0,
        "framesFlagged": 0,
        "framesUnknown": 0,
        "framesErrored": 0,
        "perFrame": [],
        "latencyMs": 12,
    }
    entry = tier4_pipeline_log_entry(result)
    assert entry["level"] == "warn"
    assert entry["msg"] == "[tier4/video] screen recording analysis insufficient data"
    assert_matches(
        entry["fields"],
        {
            "pipeline": "video",
            "status": "error",
            "verdict": "INSUFFICIENT_DATA",
            "error": "no_screen_snapshots",
            "reason": "No screen snapshots were captured for this session.",
            "framesTotal": 0,
            "framesErrored": 0,
        },
    )
    # Unset optionals are dropped rather than logged as null/undefined,
    # and the per-frame detail stays on the report, not in the log.
    assert "framesAvailable" not in entry["fields"]
    assert "perFrame" not in entry["fields"]


def test_log_completed_face_verification_is_an_info_complete_line_with_both_engines_verdicts():
    result = {
        "pipeline": "identity",
        "status": "ok",
        "finalVerdict": "REAL",
        "adaface": {"similarity": 0.62, "verdict": "STRONG_MATCH"},
        "gpt": {"verdict": "NOT_RUN", "reasoning": "AdaFace sim >= 0.30; GPT skipped"},
        "referenceSource": "profile_pic_live",
        "latencyMs": 420,
    }
    assert tier4_pipeline_log_entry(result) == {
        "level": "info",
        "msg": "[tier4/identity] face verification complete",
        "fields": {
            "pipeline": "identity",
            "check": "face verification",
            "status": "ok",
            "verdict": "REAL",
            "latencyMs": 420,
            "adafaceSimilarity": 0.62,
            "adafaceVerdict": "STRONG_MATCH",
            "gptVerdict": "NOT_RUN",
            "referenceSource": "profile_pic_live",
        },
    }


def test_log_voice_check_that_ran_carries_the_reality_defender_handle_and_score():
    result = {
        "pipeline": "audio",
        "status": "ok",
        "finalVerdict": "AI_VOICE",
        "requestId": "rd-123",
        "rdStatus": "FAKE",
        "rdScore": 91,
        "clipsTotal": 14,
        "clipsMerged": 14,
        "latencyMs": 61_000,
    }
    entry = tier4_pipeline_log_entry(result)
    assert entry["level"] == "info"
    assert entry["msg"] == "[tier4/audio] voice analysis complete"
    assert_matches(
        entry["fields"],
        {
            "verdict": "AI_VOICE",
            "requestId": "rd-123",
            "rdStatus": "FAKE",
            "rdScore": 91,
            "clipsTotal": 14,
            "clipsMerged": 14,
        },
    )


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "Tier4 VisionVerdict parsers"
# ════════════════════════════════════════════════════════════════════════════


def test_parses_the_face_check_reply_with_the_reference_token_table():
    assert parse_identity_verdict("REASONING: eyes differ\nVERDICT: DIFFERENT_PERSON") == {
        "verdict": "DIFFERENT_PERSON",
        "reasoning": "eyes differ",
    }
    assert parse_identity_verdict("VERDICT: SAME_PERSON")["verdict"] == "SAME"
    assert parse_identity_verdict("VERDICT: AI_IMAGE")["verdict"] == "AI_IMAGE"
    assert parse_identity_verdict("nothing useful")["verdict"] == "UNKNOWN"


def test_parses_both_curtain_vocabularies_and_keeps_the_new_non_fraud_labels_apart():
    assert parse_curtain_verdict("REASONING: folds\nVERDICT: FAKE") == {"verdict": "FABRIC_CURTAIN", "reasoning": "folds"}
    assert parse_curtain_verdict("VERDICT: FABRIC_CURTAIN")["verdict"] == "FABRIC_CURTAIN"
    assert parse_curtain_verdict("VERDICT: HEAVILY_DARK")["verdict"] == "HEAVILY_DARK"
    assert parse_curtain_verdict("VERDICT: HEAVILY_BLURRED")["verdict"] == "HEAVILY_BLURRED"
    assert parse_curtain_verdict("VERDICT: REAL")["verdict"] == "REAL"
    assert parse_curtain_verdict("")["verdict"] == "UNKNOWN"


def test_parses_the_three_line_video_reply():
    assert parse_video_verdict('CONTENT: ChatGPT tab: "what to say"\nREASONING: active chat\nVERDICT: FAKE') == {
        "verdict": "FAKE",
        "reasoning": "active chat",
        "content": 'ChatGPT tab: "what to say"',
    }
    assert parse_video_verdict("VERDICT: REAL")["verdict"] == "REAL"


def test_combines_identity_verdicts_per_the_reference_table_including_the_no_adaface_branch():
    table = [
        ((None, "SAME", False), "NO_REFERENCE"),
        ((None, "DIFFERENT_PERSON", True), "FRAUD_IMPERSONATION"),
        ((None, "SAME", True), "REAL"),
        ((None, "UNCERTAIN", True), "NEEDS_REVIEW_UNCERTAIN"),
        ((None, "AI_IMAGE", True), "AI_PROFILE"),
        ((None, "NO_FACE", True), "NO_FACE"),
        ((None, "DARK", True), "NEEDS_REVIEW_DARK"),
        ((0.5, "DIFFERENT_PERSON", True), "REAL"),
        ((0.05, "UNCERTAIN", True), "FRAUD_IMPERSONATION"),
        ((0.05, "SAME", True), "NEEDS_REVIEW_CONFLICT"),
        ((0.15, "SAME", True), "NEEDS_REVIEW_CONFLICT"),
        ((0.15, "UNCERTAIN", True), "FRAUD_IMPERSONATION"),
        ((0.25, "DIFFERENT_PERSON", True), "FRAUD_IMPERSONATION"),
        ((0.25, "SAME", True), "REAL"),
        ((0.25, "UNCERTAIN", True), "NEEDS_REVIEW_UNCERTAIN"),
    ]
    for (similarity, verdict, has_reference), expected in table:
        assert combine_identity_verdict({"similarity": similarity}, {"verdict": verdict}, has_reference) == expected


def _f(verdict: str) -> dict:
    return {"frame": "x", "verdict": verdict, "reasoning": ""}


def test_decides_a_frame_set_fail_closed_flagged_errored_unparseable_majority_real():
    assert decide_frame_set_verdict([_f("REAL"), _f("FAKE"), _f("ERROR")], "AI_TOOL_USAGE")["finalVerdict"] == "AI_TOOL_USAGE"
    assert decide_frame_set_verdict([_f("REAL"), _f("ERROR")], "AI_TOOL_USAGE")["finalVerdict"] == "INSUFFICIENT_DATA"
    assert decide_frame_set_verdict([_f("REAL"), _f("UNKNOWN"), _f("REAL")], "AI_TOOL_USAGE")["finalVerdict"] == "REAL"
    assert (
        decide_frame_set_verdict([_f("REAL"), _f("UNKNOWN"), _f("UNKNOWN")], "AI_TOOL_USAGE")["finalVerdict"]
        == "INSUFFICIENT_DATA"
    )
    assert decide_frame_set_verdict([_f("REAL"), _f("REAL")], "AI_TOOL_USAGE")["finalVerdict"] == "REAL"


def test_rolls_curtain_frames_up_per_curtain_v2_one_curtain_frame_flags_dark_blurred_need_a_majority():
    assert_matches(
        decide_curtain_verdict([_f("REAL"), _f("FABRIC_CURTAIN"), _f("ERROR")]),
        {"finalVerdict": "CURTAIN_BACKGROUND", "flagged": 1, "errored": 1},
    )
    assert decide_curtain_verdict([_f("HEAVILY_DARK"), _f("HEAVILY_DARK"), _f("REAL")])["finalVerdict"] == "HEAVILY_DARK"
    assert decide_curtain_verdict([_f("HEAVILY_DARK"), _f("REAL"), _f("REAL"), _f("REAL")])["finalVerdict"] == "REAL"
    assert (
        decide_curtain_verdict([_f("HEAVILY_BLURRED"), _f("HEAVILY_BLURRED"), _f("HEAVILY_BLURRED"), _f("HEAVILY_DARK")])[
            "finalVerdict"
        ]
        == "HEAVILY_BLURRED"
    )
    assert decide_curtain_verdict([_f("ERROR"), _f("ERROR")])["finalVerdict"] == "INSUFFICIENT_DATA"
    assert decide_curtain_verdict([_f("UNKNOWN"), _f("UNKNOWN"), _f("REAL")])["finalVerdict"] == "INSUFFICIENT_DATA"
    assert_matches(decide_curtain_verdict([_f("REAL"), _f("ERROR"), _f("REAL")]), {"finalVerdict": "REAL", "flagged": 0})
    assert screen_frame_name(0) == "t000.jpg"
    assert screen_frame_name(110) == "t110.jpg"


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "Tier4Compact"
# ════════════════════════════════════════════════════════════════════════════


def pipeline(name: str, over: dict | None = None) -> dict:
    return {"pipeline": name, "status": "ok", "finalVerdict": "REAL", "latencyMs": 1, **(over or {})}


def audio_disabled() -> dict:
    """`audioDisabledResult({apiKey: null, enabled: true})` — the audio module's own shape."""
    return {
        "pipeline": "audio",
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": TIER4_AUDIO_NOT_CONFIGURED_REASON,
        "latencyMs": 0,
    }


def tier4_outcome(over: dict | None = None) -> dict:
    pipelines = {
        "identity": pipeline(
            "identity",
            {
                "adaface": {"similarity": None, "verdict": "NOT_AVAILABLE"},
                "gpt": {"verdict": "SAME", "reasoning": "same jawline"},
                "referenceSource": "profile_pic_live",
            },
        ),
        "curtain": pipeline(
            "curtain", {"framesTotal": 5, "framesFlagged": 0, "framesUnknown": 0, "framesErrored": 0, "perFrame": []}
        ),
        "video": pipeline(
            "video", {"framesTotal": 10, "framesFlagged": 0, "framesUnknown": 0, "framesErrored": 0, "perFrame": []}
        ),
        "audio": audio_disabled(),
        **(over or {}),
    }
    return {**combine_tier4(pipelines), "pipelines": pipelines, "latencyMs": 5}


def fraud_video_block() -> dict:
    return compact_tier4_for_m5(
        tier4_outcome(
            {
                "video": pipeline(
                    "video",
                    {
                        "finalVerdict": "AI_TOOL_USAGE",
                        "framesTotal": 10,
                        "framesFlagged": 3,
                        "framesUnknown": 0,
                        "framesErrored": 0,
                        "perFrame": [
                            {"frame": "t006.jpg", "verdict": "FAKE", "reasoning": "ChatGPT reply visible", "content": "ChatGPT window"},
                            {"frame": "t012.jpg", "verdict": "FAKE", "reasoning": "typing prompt", "content": "ChatGPT window"},
                            {"frame": "t018.jpg", "verdict": "REAL", "reasoning": "Buddy UI only", "content": "Buddy"},
                            {"frame": "t024.jpg", "verdict": "FAKE", "reasoning": "answer pasted", "content": "ChatGPT window"},
                        ],
                    },
                )
            }
        )
    )


def test_combines_with_the_binary_rule_fraud_beats_error_beats_real_disabled_is_neither():
    assert_matches(tier4_outcome(), {"overallVerdict": "REAL", "overallReason": "all pipelines passed"})
    assert_matches(
        tier4_outcome({"video": pipeline("video", {"status": "error", "finalVerdict": "INSUFFICIENT_DATA"})}),
        {"overallVerdict": "SUSPICIOUS", "overallReason": "errors: video"},
    )
    assert_matches(
        tier4_outcome(
            {
                "identity": pipeline("identity", {"finalVerdict": "FRAUD_IMPERSONATION"}),
                "video": pipeline("video", {"status": "error", "finalVerdict": "INSUFFICIENT_DATA"}),
            }
        ),
        {"overallVerdict": "FRAUD", "overallReason": "flagged by: identity"},
    )
    assert (
        tier4_outcome(
            {"identity": pipeline("identity", {"status": "disabled", "finalVerdict": "NOT_CHECKED", "reason": "off"})}
        )["overallVerdict"]
        == "REAL"
    )


def test_compacts_to_the_m5_camelcase_block_with_the_top_3_flagged_frames_and_not_checked_stubs():
    block = fraud_video_block()
    assert block["overallVerdict"] == "FRAUD"
    assert_matches(
        block["pipelines"]["video"],
        {"verdict": "AI_TOOL_USAGE", "framesFlagged": 3, "framesTotal": 10, "evidence": "3/10 frames flagged"},
    )
    assert len(block["pipelines"]["video"]["topFlaggedFrames"]) == 3
    assert block["pipelines"]["video"]["topFlaggedFrames"][0] == {
        "frame": "t006.jpg",
        "content": "ChatGPT window",
        "reasoning": "ChatGPT reply visible",
    }
    assert_matches(
        block["pipelines"]["identity"],
        {
            "verdict": "REAL",
            "adaFaceSim": None,
            "adaFaceVerdict": "NOT_AVAILABLE",
            "gptVerdict": "SAME",
            "gptReasoning": "same jawline",
            "referenceSource": "profile_pic_live",
        },
    )
    assert block["pipelines"]["audio"] == {"verdict": "NOT_CHECKED", "evidence": TIER4_AUDIO_NOT_CONFIGURED_REASON}
    assert block["pipelines"]["curtain"]["topFlaggedFrames"] == []


def test_quotes_curtain_v2_labels_as_evidence_frames_in_the_compact_block():
    outcome = tier4_outcome(
        {
            "curtain": pipeline(
                "curtain",
                {
                    "finalVerdict": "HEAVILY_DARK",
                    "framesTotal": 3,
                    "framesFlagged": 2,
                    "framesUnknown": 0,
                    "framesErrored": 0,
                    "perFrame": [
                        {"frame": "snap_00.jpg", "verdict": "HEAVILY_DARK", "reasoning": "face in deep shadow"},
                        {"frame": "snap_01.jpg", "verdict": "REAL", "reasoning": "room visible"},
                        {"frame": "snap_02.jpg", "verdict": "HEAVILY_DARK", "reasoning": "silhouetted"},
                    ],
                },
            )
        }
    )
    # HEAVILY_DARK is a non-escalating "could not verify" label: Tier 4 stays REAL.
    assert outcome["overallVerdict"] == "REAL"
    block = compact_tier4_for_m5(outcome)
    assert [f["frame"] for f in block["pipelines"]["curtain"]["topFlaggedFrames"]] == ["snap_00.jpg", "snap_02.jpg"]
    # (The upstream case then feeds the block to `applyFraudStackVerdictRules`,
    # which is FraudStackRules' own test surface.)


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "screen snapshot offsets"
# ════════════════════════════════════════════════════════════════════════════


def test_reads_the_offset_from_the_capture_epoch_in_the_key_else_the_client_sequence_number():
    t0 = 1_762_855_200_000
    assert asm.screen_snapshot_offsets_sec(
        [
            {"gcsPath": f"buddy/s/screen_snapshots/{t0}-a.jpg", "sequenceNum": 1},
            {"gcsPath": f"buddy/s/screen_snapshots/{t0 + 10_400}-b.jpg", "sequenceNum": 2},
            {"gcsPath": f"buddy/s/screen_snapshots/{t0 + 110_000}-c.jpg", "sequenceNum": 12},
        ]
    ) == [0, 10, 110]
    assert asm.screen_snapshot_offsets_sec(
        [{"gcsPath": "legacy.jpg", "sequenceNum": 3}, {"gcsPath": "legacy2.jpg", "sequenceNum": None}]
    ) == [20, 10]


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "IdentityPipeline with the AdaFace verifier"
# ════════════════════════════════════════════════════════════════════════════


class FakeBrain:
    """Stands in for `BrainLlmClient`: records every `BrainCallArgs`, answers
    from `reply` (a string, an exception, or a function of the args)."""

    def __init__(self, reply="VERDICT: SAME_PERSON", calls: list | None = None):
        self.reply = reply
        self.args: list = []
        self.calls = calls
        self._lock = threading.Lock()

    def call(self, args):
        with self._lock:
            self.args.append(args)
            if self.calls is not None:
                self.calls.append("gpt")
        reply = self.reply(args) if callable(self.reply) else self.reply
        if isinstance(reply, BaseException):
            raise reply
        return SimpleNamespace(text=reply)


class FakeMedia:
    """The upstream test's inline `media` double: one face snapshot, a profile
    picture unless told otherwise, and downloads that echo the URL as bytes."""

    def __init__(self, descriptor: dict | None):
        self.descriptor = descriptor

    def load(self):
        return self.descriptor

    def download_image(self, url, _label):
        return DownloadedImage(bytes=url.encode(), mediaType="image/jpeg") if url else None


PROMPT = SystemPromptConfig(content="PROMPT", modelName="gpt-5.4", promptId="row", version="v1")


def identity_ctx(
    similarity=None,
    ada_verdict=None,
    ada_throws=False,
    gpt_raw=None,
    gpt_throws=False,
    no_face_verify=False,
    no_profile_pic=False,
):
    calls: list[str] = []

    class Verifier:
        def compare(self, reference, target, context=None):
            calls.append("adaface")
            if ada_throws:
                raise ConnectionRefusedError("ECONNREFUSED")
            return {"similarity": similarity, "verdict": ada_verdict or "LIKELY_MATCH"}

    brain = FakeBrain(RuntimeError("boom") if gpt_throws else (gpt_raw or "VERDICT: SAME_PERSON"), calls)
    ctx = {
        "sessionId": "sid",
        "media": FakeMedia(
            {
                "profilePicUrl": None if no_profile_pic else "https://x/profile.jpg",
                "alanInterview": {"faceSnapshots": [{"imageUrl": "https://x/a.jpg"}]},
            }
        ),
        "prompt": PROMPT,
        "brain": brain,
        "logger": LOGGER,
        "faceVerify": None if no_face_verify else Verifier(),
    }
    return ctx, calls


def test_identity_a_confident_adaface_match_is_real_without_calling_gpt():
    ctx, calls = identity_ctx(similarity=0.62, ada_verdict="STRONG_MATCH")
    out = run_identity_pipeline(ctx)
    assert_matches(
        out,
        {
            "status": "ok",
            "finalVerdict": "REAL",
            "adaface": {"similarity": 0.62, "verdict": "STRONG_MATCH"},
            "gpt": {"verdict": "NOT_RUN"},
            "referenceSource": "profile_pic_live",
        },
    )
    assert calls == ["adaface"]


def test_identity_in_the_ambiguous_zone_gpt_breaks_the_tie_below_020_a_gpt_error_does_not_block_fraud():
    ctx, calls = identity_ctx(similarity=0.25, ada_verdict="AMBIGUOUS")
    assert run_identity_pipeline(ctx)["finalVerdict"] == "REAL"
    assert calls == ["adaface", "gpt"]

    ctx, _ = identity_ctx(similarity=0.25, gpt_raw="VERDICT: DIFFERENT_PERSON")
    assert run_identity_pipeline(ctx)["finalVerdict"] == "FRAUD_IMPERSONATION"

    ctx, _ = identity_ctx(similarity=0.15, ada_verdict="LIKELY_DIFFERENT", gpt_throws=True)
    assert_matches(
        run_identity_pipeline(ctx),
        {"status": "ok", "finalVerdict": "FRAUD_IMPERSONATION", "gpt": {"verdict": "ERROR"}},
    )

    ctx, _ = identity_ctx(similarity=0.25, gpt_throws=True)
    assert run_identity_pipeline(ctx)["finalVerdict"] == "NEEDS_REVIEW_UNCERTAIN"


def test_identity_a_verifier_failure_is_recorded_like_an_adaface_error_and_gpt_decides_alone():
    ctx, calls = identity_ctx(ada_throws=True)
    out = run_identity_pipeline(ctx)
    assert_matches(
        out,
        {
            "status": "ok",
            "finalVerdict": "REAL",
            # `ERROR:<error type name>` — upstream's `new Error(...)` reads `ERROR:Error`.
            "adaface": {"similarity": None, "verdict": "ERROR:ConnectionRefusedError"},
            "gpt": {"verdict": "SAME"},
        },
    )
    assert calls == ["adaface", "gpt"]

    ctx, _ = identity_ctx(similarity=None, ada_verdict="NO_FACE_IN_TARGET", gpt_raw="VERDICT: DIFFERENT_PERSON")
    assert run_identity_pipeline(ctx)["finalVerdict"] == "FRAUD_IMPERSONATION"


def test_identity_without_the_verifier_the_gpt_only_leg_runs_and_a_gpt_failure_is_insufficient_data():
    ctx, calls = identity_ctx(no_face_verify=True)
    assert_matches(run_identity_pipeline(ctx), {"status": "ok", "finalVerdict": "REAL", "adaface": ADAFACE_NOT_AVAILABLE})
    assert calls == ["gpt"]

    ctx, _ = identity_ctx(no_face_verify=True, gpt_throws=True)
    assert_matches(
        run_identity_pipeline(ctx),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "gpt: boom"},
    )


def test_identity_no_profile_picture_is_no_reference_before_any_engine_runs():
    ctx, calls = identity_ctx(no_profile_pic=True, similarity=0.9)
    assert_matches(
        run_identity_pipeline(ctx), {"status": "ok", "finalVerdict": "NO_REFERENCE", "referenceSource": "none"}
    )
    assert calls == []


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "curtain frame sampling"
# ════════════════════════════════════════════════════════════════════════════


def _snaps(n: int) -> list[str]:
    return [f"s{i}" for i in range(n)]


def test_classifies_every_snapshot_when_there_are_no_more_than_the_sample_size():
    assert sample_evenly(_snaps(3), CURTAIN_SAMPLE_SIZE) == [
        {"index": 0, "item": "s0"},
        {"index": 1, "item": "s1"},
        {"index": 2, "item": "s2"},
    ]
    assert [s["index"] for s in sample_evenly(_snaps(5), CURTAIN_SAMPLE_SIZE)] == [0, 1, 2, 3, 4]
    assert sample_evenly([], CURTAIN_SAMPLE_SIZE) == []


def test_spreads_a_fixed_sample_evenly_across_a_longer_session_first_and_last_included():
    assert [s["index"] for s in sample_evenly(_snaps(30), CURTAIN_SAMPLE_SIZE)] == [0, 7, 15, 22, 29]
    assert [s["index"] for s in sample_evenly(_snaps(12), CURTAIN_SAMPLE_SIZE)] == [0, 3, 6, 8, 11]
    assert sample_evenly(_snaps(6), 1) == [{"index": 0, "item": "s0"}]
    assert sample_evenly(_snaps(6), 0) == []


# ════════════════════════════════════════════════════════════════════════════
# Local: temp DB + temp media files
# ════════════════════════════════════════════════════════════════════════════

T0 = 1_762_855_200_000  # capture epoch (ms) of the first frame


class Env:
    """One test's world: a temp SQLite DB behind `buddy.db.db_session()` and a
    `MediaService` whose media root is a temp directory."""

    def __init__(self, tmp_path: Path):
        self.media_root = tmp_path / "media"
        self.media_root.mkdir()
        self.media = MediaService()
        self.media.properties = SimpleNamespace(media_dir=self.media_root)
        self._clock = datetime(2026, 11, 11, 10, 0, 0)

    def _tick(self) -> datetime:
        self._clock += timedelta(seconds=1)
        return self._clock

    def write(self, key: str, data: bytes = JPEG) -> str:
        target = self.media_root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def session(self, user_id: int = 41, track_challenge_id: int = 3) -> str:
        sid = str(uuid.uuid4())
        with buddy_db.db_session() as s:
            snap = BuddyProfileSnapshot(user_id=user_id, source_types=[], raw_profile={}, checksum=sid)
            s.add(snap)
            s.flush()
            s.add(
                BuddyInterviewSession(
                    id=sid, user_id=user_id, profile_snapshot_id=snap.id, submit_id=7,
                    track_challenge_id=track_challenge_id, status="processing",
                )
            )
        return sid

    def artifact(
        self, sid: str, kind: str, key: str, data: bytes | None = JPEG, sequence_num: int | None = None,
        mime: str = "image/jpeg",
    ) -> str:
        if data is not None:
            self.write(key, data)
        with buddy_db.db_session() as s:
            s.add(
                BuddyMediaArtifact(
                    session_id=sid, type=kind, gcs_bucket="local", gcs_path=key, mime_type=mime,
                    size_bytes=len(data or b""), sequence_num=sequence_num, created_at=self._tick(),
                )
            )
        return key

    def face_snapshots(self, sid: str, n: int, start_ms: int = T0, missing: tuple[int, ...] = ()) -> list[str]:
        return [
            self.artifact(
                sid, "snapshot", f"{sid}/face_snapshots/{start_ms + i * 60_000}-{i:02d}.jpg",
                None if i in missing else JPEG + bytes([i]), sequence_num=i + 1,
            )
            for i in range(n)
        ]

    def screen_snapshots(self, sid: str, offsets_ms: list[int], missing: tuple[int, ...] = ()) -> list[str]:
        return [
            self.artifact(
                sid, "screen_snapshot", f"{sid}/screen_snapshots/{T0 + off}-{i:02d}.png",
                None if i in missing else PNG + bytes([i]), sequence_num=i + 1, mime="image/png",
            )
            for i, off in enumerate(offsets_ms)
        ]

    def turn(self, sid: str, sequence_num: int, role: str, audio_key: str | None) -> None:
        if audio_key:
            self.write(audio_key, b"webm-bytes")
        with buddy_db.db_session() as s:
            s.add(BuddyInterviewTurn(session_id=sid, sequence_num=sequence_num, role=role, audio_gcs_path=audio_key))

    def prompt(self, key: str, content: str = "PROMPT BODY", challenge_id: int | None = None, active: int = 1) -> None:
        with buddy_db.db_session() as s:
            s.add(
                BuddyBrainPrompt(
                    prompt_key=key, category="system_prompt", version="v1", content=content,
                    challenge_id=challenge_id, is_active=active,
                )
            )


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'alan.db'}", future=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    buddy_db.Base.metadata.create_all(engine)
    monkeypatch.setattr(
        buddy_db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)
    )
    world = Env(tmp_path)
    previous = Container._instances.get(MediaService)
    Container.set(MediaService, world.media)
    try:
        yield world
    finally:
        if previous is None:
            Container._instances.pop(MediaService, None)
        else:
            Container.set(MediaService, previous)
        engine.dispose()


def make_ctx(env: Env, sid: str, brain: FakeBrain, face_verify=None, prompt: SystemPromptConfig = PROMPT) -> dict:
    return {
        "sessionId": sid,
        "media": Tier4MediaSource(sid),
        "prompt": prompt,
        "brain": brain,
        "logger": LOGGER,
        "faceVerify": face_verify,
    }


def image_bytes(args) -> list[bytes]:
    import base64

    return [base64.b64decode(p["data"]) for p in args.user if p["type"] == "image"]


# ── buddy_session_media ───────────────────────────────────────────────────────


# Buddy Tech signs every local media URL (`?exp=&sig=`, roadmap B6). These tests
# are about WHICH object each URL points at, so they compare the unsigned form —
# after checking the signature is really there.
def _unsigned(value):
    if isinstance(value, str) and value.startswith("/api/buddy/media/"):
        path, _, query = value.partition("?")
        assert "exp=" in query and "sig=" in query, value
        return path
    if isinstance(value, dict):
        return {k: _unsigned(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unsigned(v) for v in value]
    return value


def get_media_unsigned(session_id):
    return _unsigned(asm.get_buddy_session_media(session_id))


def test_buddy_session_media_resolves_the_session_descriptor_from_the_local_db(env):
    sid = env.session(user_id=41)
    other = env.session(user_id=42)
    faces = env.face_snapshots(sid, 3)
    env.face_snapshots(other, 2, start_ms=T0 + 999_000)  # another session's frames never leak in
    legacy = env.artifact(sid, "snapshot", f"{sid}/face_snapshots/legacy-frame.jpg", JPEG)
    screens = env.screen_snapshots(sid, [0, 10_400, 110_000])
    env.artifact(sid, "audio_chunk", f"{sid}/tts/1.mp3", b"mp3", mime="audio/mpeg")
    env.turn(sid, 1, "interviewer", None)
    env.turn(sid, 2, "candidate", f"{sid}/utterances/{T0}-a.webm")
    env.turn(sid, 3, "interviewer", f"{sid}/tts/x.mp3")  # an interviewer turn with audio is not candidate audio
    env.turn(sid, 4, "candidate", None)  # no stored recording → not listed
    env.turn(sid, 6, "candidate", f"{sid}/utterances/{T0 + 5}-b.M4A")

    media = get_media_unsigned(sid)
    assert list(media.keys()) == ["sessionId", "developerId", "profilePicUrl", "videoRecordingUrl", "alanInterview"]
    assert media["sessionId"] == sid and media["developerId"] == 41
    # The local developer model has no avatar column → no profile picture.
    assert media["profilePicUrl"] is None
    assert media["videoRecordingUrl"] is None

    interview = media["alanInterview"]
    assert list(interview.keys()) == ["sessionId", "faceSnapshots", "candidateAudio", "screenSnapshots"]
    assert interview["sessionId"] == sid
    assert interview["faceSnapshots"] == [
        {"imageUrl": f"/api/buddy/media/{faces[0]}", "capturedAt": "2025-11-11T10:00:00.000Z"},
        {"imageUrl": f"/api/buddy/media/{faces[1]}", "capturedAt": "2025-11-11T10:01:00.000Z"},
        {"imageUrl": f"/api/buddy/media/{faces[2]}", "capturedAt": "2025-11-11T10:02:00.000Z"},
        {"imageUrl": f"/api/buddy/media/{legacy}", "capturedAt": None},
    ]
    assert interview["candidateAudio"] == [
        {"sequenceNum": 2, "audioUrl": f"/api/buddy/media/{sid}/utterances/{T0}-a.webm", "audioFormat": "webm"},
        {"sequenceNum": 6, "audioUrl": f"/api/buddy/media/{sid}/utterances/{T0 + 5}-b.M4A", "audioFormat": "m4a"},
    ]
    assert interview["screenSnapshots"] == [
        {"imageUrl": f"/api/buddy/media/{screens[0]}", "capturedAt": "2025-11-11T10:00:00.000Z", "timestampSec": 0},
        {"imageUrl": f"/api/buddy/media/{screens[1]}", "capturedAt": "2025-11-11T10:00:10.400Z", "timestampSec": 10},
        {"imageUrl": f"/api/buddy/media/{screens[2]}", "capturedAt": "2025-11-11T10:01:50.000Z", "timestampSec": 110},
    ]

    assert get_media_unsigned(str(uuid.uuid4())) is None


def test_buddy_session_media_orders_by_ingest_time_and_nulls_urls_of_missing_files(env):
    sid = env.session()
    # Ingested out of capture order: the repository order (created_at) wins, as upstream.
    late = env.artifact(sid, "screen_snapshot", f"{sid}/screen_snapshots/{T0 + 20_000}-b.png", PNG, sequence_num=3)
    first = env.artifact(sid, "screen_snapshot", f"{sid}/screen_snapshots/{T0}-a.png", None, sequence_num=1)
    legacy = env.artifact(sid, "screen_snapshot", f"{sid}/screen_snapshots/legacy.png", PNG, sequence_num=5)
    shots = get_media_unsigned(sid)["alanInterview"]["screenSnapshots"]
    assert shots == [
        # Offsets are measured from the FIRST LISTED frame that has an epoch.
        {"imageUrl": f"/api/buddy/media/{late}", "capturedAt": "2025-11-11T10:00:20.000Z", "timestampSec": 0},
        # The file is not on disk → the local twin of "signing failed" → null URL.
        {"imageUrl": None, "capturedAt": "2025-11-11T10:00:00.000Z", "timestampSec": 0},
        # No epoch in the key → the client's sequence number (5 → 40 s).
        {"imageUrl": f"/api/buddy/media/{legacy}", "capturedAt": None, "timestampSec": 40},
    ]
    assert first.endswith("-a.png")


def test_buddy_session_media_recording_and_profile_picture_resolution(env, monkeypatch):
    sid = env.session(track_challenge_id=77)
    # No recording row and no upload yet.
    assert get_media_unsigned(sid)["videoRecordingUrl"] is None
    # The browser MediaRecorder upload under <sid>/recording/ (newest non-empty file).
    env.media.upload_recording(sid, b"", "video/webm", filename="0-empty.webm")
    env.media.upload_recording(sid, b"webm-recording", "video/webm", filename="1-full.webm")
    assert get_media_unsigned(sid)["videoRecordingUrl"] == f"/api/buddy/media/{sid}/recording/1-full.webm"
    # A `vetting_video_recording` row for ANOTHER track challenge is not this session's.
    with buddy_db.db_session() as s:
        s.add(VideoRecording(meeting_id="m", recording_url="https://cdn.example/other.mp4", status="UPLOADED",
                             type="ALAN_INTERVIEW", reference=78))
        s.add(VideoRecording(meeting_id="m", recording_url="https://cdn.example/acc.mp4", status="UPLOADED",
                             type="ACC", reference=77))
    assert get_media_unsigned(sid)["videoRecordingUrl"] == f"/api/buddy/media/{sid}/recording/1-full.webm"
    # The row keyed like the reviewer page keys it (ALAN_INTERVIEW + the session's
    # own track challenge) wins: a bare media key goes through the media route…
    env.write("recordings/final.mp4", b"mp4")
    with buddy_db.db_session() as s:
        s.add(VideoRecording(meeting_id="m", recording_url="recordings/final.mp4", status="UPLOADED",
                             type="ALAN_INTERVIEW", reference=77))
    assert get_media_unsigned(sid)["videoRecordingUrl"] == "/api/buddy/media/recordings/final.mp4"
    # …and an absolute URL is passed through unchanged.
    remote = env.session(track_challenge_id=90)
    with buddy_db.db_session() as s:
        s.add(VideoRecording(meeting_id="m", recording_url="https://cdn.example/rec.mp4", status="UPLOADED",
                             type="ALAN_INTERVIEW", reference=90))
    assert get_media_unsigned(remote)["videoRecordingUrl"] == "https://cdn.example/rec.mp4"

    # Profile picture: bare file name → avatar/<file>; a path is kept; URLs pass through.
    env.write("avatar/me.png", PNG)
    env.write("pics/me.jpg", JPEG)
    sign = asm._sign_profile_pic_url
    assert sign(env.media, None) is None and sign(env.media, "  ") is None
    assert _unsigned(sign(env.media, "me.png")) == "/api/buddy/media/avatar/me.png"
    assert _unsigned(sign(env.media, "pics/me.jpg")) == "/api/buddy/media/pics/me.jpg"
    assert sign(env.media, "missing.png") is None
    assert _unsigned(sign(env.media, "https://lh3.googleusercontent.com/a/x")) == "https://lh3.googleusercontent.com/a/x"
    assert _unsigned(sign(env.media, "/api/buddy/media/avatar/me.png")) == "/api/buddy/media/avatar/me.png"


def test_video_recording_type_value_matches_the_platform_enum():
    from buddy.models.platform import VideoRecordingType

    assert VideoRecordingType.BUDDY_INTERVIEW.value == "ALAN_INTERVIEW"


# ── media source ─────────────────────────────────────────────────────────────


def test_media_source_reads_local_urls_keys_and_paths_and_never_throws(env, monkeypatch):
    sid = env.session()
    env.write(f"{sid}/face_snapshots/1-a.jpg", JPEG)
    env.write(f"{sid}/screen_snapshots/1-a.PNG", PNG)
    env.write(f"{sid}/face_snapshots/1-b.webp", b"RIFFwebp")
    env.write(f"{sid}/face_snapshots/empty.jpg", b"")
    env.write(f"{sid}/face_snapshots/noext", JPEG)
    (env.media_root.parent / "outside.jpg").write_bytes(JPEG)
    source = Tier4MediaSource(sid)

    image = source.download_image(f"/api/buddy/media/{sid}/face_snapshots/1-a.jpg", "a")
    assert image == {"bytes": JPEG, "mediaType": "image/jpeg"}
    assert image.bytes == JPEG and image.mediaType == "image/jpeg"  # attribute access works too
    assert source.download_image(f"/api/buddy/media/{sid}/screen_snapshots/1-a.PNG?sig=1#x", "b")["mediaType"] == "image/png"
    assert source.download_image(f"{sid}/face_snapshots/1-b.webp", "bare key")["mediaType"] == "image/webp"
    absolute = str(env.media_root / sid / "face_snapshots" / "1-a.jpg")
    assert source.download_image(absolute, "absolute path inside the media root")["bytes"] == JPEG
    # Unknown extension → JPEG, the webcam default.
    assert source.download_image(f"{sid}/face_snapshots/noext", "noext")["mediaType"] == "image/jpeg"

    assert source.download_image(None, "none") is None
    assert source.download_image("", "empty url") is None
    assert source.download_image(f"/api/buddy/media/{sid}/face_snapshots/missing.jpg", "missing") is None
    assert source.download_image(f"/api/buddy/media/{sid}/face_snapshots/empty.jpg", "empty file") is None
    assert source.download_image("/api/buddy/media/../outside.jpg", "traversal") is None
    assert source.download_image(str(env.media_root.parent / "outside.jpg"), "absolute outside") is None

    # Size cap, as axios `maxContentLength`.
    monkeypatch.setattr(media_source_module, "MAX_IMAGE_BYTES", 10)
    assert source.download_image(f"/api/buddy/media/{sid}/face_snapshots/1-a.jpg", "too large") is None


def test_media_source_fetches_real_http_urls_with_httpx(env, monkeypatch):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        path = request.url.path
        if path == "/typed":
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png; charset=binary"})
        if path == "/a.webp":
            return httpx.Response(200, content=b"RIFF", headers={"content-type": "application/octet-stream"})
        if path == "/redirect":
            return httpx.Response(302, headers={"location": "https://cdn.example/typed"})
        if path == "/empty":
            return httpx.Response(200, content=b"")
        if path == "/big":
            return httpx.Response(200, content=b"x" * 64, headers={"content-type": "image/jpeg"})
        return httpx.Response(404, content=b"nope")

    real_client = httpx.Client
    monkeypatch.setattr(
        media_source_module.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    )
    source = Tier4MediaSource("sid")
    assert source.download_image("https://cdn.example/typed", "typed") == {"bytes": PNG, "mediaType": "image/png"}
    # No image content type → the URL's extension decides.
    assert source.download_image("https://cdn.example/a.webp?x=1", "ext")["mediaType"] == "image/webp"
    assert source.download_image("https://cdn.example/redirect", "redirect")["bytes"] == PNG
    assert source.download_image("https://cdn.example/empty", "empty") is None
    assert source.download_image("https://cdn.example/gone", "404") is None
    monkeypatch.setattr(media_source_module, "MAX_IMAGE_BYTES", 16)
    assert source.download_image("https://cdn.example/big", "big") is None
    assert "https://cdn.example/typed" in seen


def test_media_source_load_is_fetched_once_and_a_failure_is_shared(env, monkeypatch):
    sid = env.session()
    calls: list[str] = []
    real = asm.get_buddy_session_media

    def counting(session_id):
        calls.append(session_id)
        return real(session_id)

    monkeypatch.setattr(asm, "get_buddy_session_media", counting)
    source = Tier4MediaSource(sid)
    results = map_with_concurrency(list(range(8)), 4, lambda _item, _i: source.load())
    assert calls == [sid] and all(r is results[0] for r in results)
    assert Tier4MediaSource(str(uuid.uuid4())).load() is None  # unknown session → null descriptor

    def exploding(_session_id):
        calls.append("boom")
        raise RuntimeError("db down")

    monkeypatch.setattr(asm, "get_buddy_session_media", exploding)
    failing = Tier4MediaSource(sid)
    for _ in range(3):
        with pytest.raises(RuntimeError, match="db down"):
            failing.load()
    assert calls.count("boom") == 1


# ── shared vision call ───────────────────────────────────────────────────────


def test_classify_with_vision_never_throws_and_map_with_concurrency_keeps_order():
    brain = FakeBrain("REASONING: ok\nVERDICT: REAL")
    ctx = {"sessionId": "sid", "prompt": PROMPT, "brain": brain}
    parts = [{"type": "text", "text": "t"}]
    reply = classify_with_vision(ctx, {"callType": "m5_tier4_video", "system": "S", "parts": parts, "maxTokens": 250})
    assert reply == {"raw": "REASONING: ok\nVERDICT: REAL"}
    args = brain.args[0]
    assert (args.model, args.system, args.user, args.maxTokens, args.sessionId, args.callType, args.promptId) == (
        "gpt-5.4", "S", parts, 250, "sid", "m5_tier4_video", "row",
    )
    brain.reply = None  # `result.text ?? ''`
    assert classify_with_vision(ctx, {"callType": "m5_tier4_video", "system": "S", "parts": parts, "maxTokens": 1}) == {"raw": ""}
    brain.reply = RuntimeError("x" * 500)
    failed = classify_with_vision(ctx, {"callType": "m5_tier4_video", "system": "S", "parts": parts, "maxTokens": 1})
    assert failed == {"error": "x" * 200}

    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def work(item, index):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        threading.Event().wait(0.01)
        with lock:
            active["now"] -= 1
        return (item, index)

    assert map_with_concurrency(list("abcdefgh"), 3, work) == [(c, i) for i, c in enumerate("abcdefgh")]
    assert 1 <= active["max"] <= 3
    assert map_with_concurrency([], 3, work) == []
    with pytest.raises(ZeroDivisionError):
        map_with_concurrency([1, 0, 2], 3, lambda item, _i: 1 / item)


# ── identity pipeline over real files (GPT-only path) ────────────────────────


def test_identity_gpt_only_path_over_local_media(env, monkeypatch):
    sid = env.session()
    faces = env.face_snapshots(sid, 3)
    env.write("avatar/me.png", PNG)
    # The local developer model has no avatar column; give this session a profile picture.
    real = asm.get_buddy_session_media
    monkeypatch.setattr(
        asm, "get_buddy_session_media", lambda s: {**real(s), "profilePicUrl": "/api/buddy/media/avatar/me.png"}
    )

    brain = FakeBrain("REASONING: same jawline and brow\nVERDICT: SAME_PERSON")
    out = run_identity_pipeline(make_ctx(env, sid, brain))
    assert_matches(
        out,
        {
            "pipeline": "identity",
            "status": "ok",
            "finalVerdict": "REAL",
            "adaface": {"similarity": None, "verdict": "NOT_AVAILABLE"},
            "gpt": {"verdict": "SAME", "reasoning": "same jawline and brow"},
            "referenceSource": "profile_pic_live",
        },
    )
    assert isinstance(out["latencyMs"], int) and "error" not in out

    # One call: prompt text, then the labelled interview frame and profile picture.
    (args,) = brain.args
    assert args.callType == "m5_tier4_face" and args.system == VISION_SYSTEM_MESSAGE
    assert args.maxTokens == 300 and args.model == "gpt-5.4" and args.promptId == "row" and args.sessionId == sid
    assert [p["type"] for p in args.user] == ["text", "text", "image", "text", "image"]
    assert [p["text"] for p in args.user if p["type"] == "text"] == [
        "PROMPT", "Photo A (Buddy interview):", "Photo B (Turing profile pic):",
    ]
    # Photo A is the FIRST snapshot (the consent-screen identity frame); B the profile picture.
    assert image_bytes(args) == [(env.media_root / faces[0]).read_bytes(), PNG]
    assert [p["mediaType"] for p in args.user if p["type"] == "image"] == ["image/jpeg", "image/png"]

    brain = FakeBrain("REASONING: different nose\nVERDICT: DIFFERENT_PERSON")
    assert run_identity_pipeline(make_ctx(env, sid, brain))["finalVerdict"] == "FRAUD_IMPERSONATION"
    brain = FakeBrain("VERDICT: UNCERTAIN")
    assert run_identity_pipeline(make_ctx(env, sid, brain))["finalVerdict"] == "NEEDS_REVIEW_UNCERTAIN"
    brain = FakeBrain("no verdict line at all")
    assert_matches(
        run_identity_pipeline(make_ctx(env, sid, brain)),
        {"status": "ok", "finalVerdict": "NEEDS_REVIEW_UNCERTAIN", "gpt": {"verdict": "UNKNOWN"}},
    )


def test_identity_degrades_on_missing_media_and_on_a_model_without_vision(env, monkeypatch):
    brain = FakeBrain()
    # Unknown session → null descriptor → no snapshots.
    assert_matches(
        run_identity_pipeline(make_ctx(env, str(uuid.uuid4()), brain)),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_buddy_face_snapshots",
         "adaface": {"verdict": "NOT_AVAILABLE"}, "gpt": {"verdict": "NOT_RUN"}, "referenceSource": "none"},
    )
    # First snapshot not on disk.
    sid = env.session()
    env.face_snapshots(sid, 2, missing=(0,))
    assert_matches(
        run_identity_pipeline(make_ctx(env, sid, brain)),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "buddy_download_failed"},
    )
    # No profile picture (the local default) → NO_REFERENCE, a review verdict, before any engine runs.
    sid = env.session()
    env.face_snapshots(sid, 1)
    assert_matches(
        run_identity_pipeline(make_ctx(env, sid, brain)),
        {"status": "ok", "finalVerdict": "NO_REFERENCE", "referenceSource": "none"},
    )
    assert brain.args == []

    # The media lookup itself failing.
    def exploding(_sid):
        raise RuntimeError("db down")

    real = asm.get_buddy_session_media
    monkeypatch.setattr(asm, "get_buddy_session_media", exploding)
    assert_matches(
        run_identity_pipeline(make_ctx(env, sid, brain)),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "ve_media: db down"},
    )

    # A local model without vision support: the client refuses the image parts
    # and the pipeline records INSUFFICIENT_DATA — never a crash.
    env.write("avatar/me.png", PNG)
    monkeypatch.setattr(
        asm, "get_buddy_session_media", lambda s: {**real(s), "profilePicUrl": "/api/buddy/media/avatar/me.png"}
    )
    unavailable = BrainUnavailableError(
        "m5_tier4_face",
        [BrainAttemptFailure(model="qwen2.5:7b-instruct", provider="local", status=400, errorName="_HttpStatusError",
                             message="HTTP 400: model has no vision capability")],
    )
    out = run_identity_pipeline(make_ctx(env, sid, FakeBrain(unavailable)))
    assert_matches(out, {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "gpt": {"verdict": "ERROR"}})
    assert out["error"].startswith("gpt: [BrainLlmClient] m5_tier4_face unavailable after qwen2.5:7b-instruct")


# ── curtain pipeline ─────────────────────────────────────────────────────────


def by_image(env: Env, keys: list[str], replies: dict[int, object], default="REASONING: plain wall\nVERDICT: REAL"):
    """A brain reply function keyed by which snapshot (index into `keys`) the call carries."""
    index_of = {(env.media_root / key).read_bytes(): i for i, key in enumerate(keys) if (env.media_root / key).is_file()}

    def reply(args):
        (data,) = image_bytes(args)
        return replies.get(index_of[data], default)

    return reply


def test_curtain_samples_five_frames_evenly_and_one_curtain_frame_flags(env):
    sid = env.session()
    faces = env.face_snapshots(sid, 12)
    brain = FakeBrain(by_image(env, faces, {6: "REASONING: draped cloth, pole visible\nVERDICT: FABRIC_CURTAIN"}))
    out = run_curtain_pipeline(make_ctx(env, sid, brain))

    assert_matches(
        out,
        {
            "pipeline": "curtain", "status": "ok", "finalVerdict": "CURTAIN_BACKGROUND",
            "framesAvailable": 12, "framesTotal": 5, "framesFlagged": 1, "framesUnknown": 0, "framesErrored": 0,
        },
    )
    assert "error" not in out
    # 12 snapshots → positions 0, 3, 6, 8, 11; a frame keeps its position in the full list.
    assert [f["frame"] for f in out["perFrame"]] == ["snap_00.jpg", "snap_03.jpg", "snap_06.jpg", "snap_08.jpg", "snap_11.jpg"]
    assert out["perFrame"][2] == {"frame": "snap_06.jpg", "verdict": "FABRIC_CURTAIN", "reasoning": "draped cloth, pole visible"}
    assert all(f["verdict"] == "REAL" for i, f in enumerate(out["perFrame"]) if i != 2)

    assert len(brain.args) == 5
    sent = sorted(image_bytes(a)[0] for a in brain.args)
    assert sent == sorted((env.media_root / faces[i]).read_bytes() for i in (0, 3, 6, 8, 11))
    for args in brain.args:
        assert args.callType == "m5_tier4_curtain" and args.system == CURTAIN_SYSTEM_MESSAGE and args.maxTokens == 2000
        assert [p["type"] for p in args.user] == ["text", "image"] and args.user[0]["text"] == "PROMPT"


def test_curtain_dark_and_blurred_need_a_majority_and_never_error(env):
    sid = env.session()
    faces = env.face_snapshots(sid, 5)
    dark = "REASONING: face in deep shadow\nVERDICT: HEAVILY_DARK"
    blurred = "REASONING: smeared\nVERDICT: HEAVILY_BLURRED"

    # 3 of 5 dark → HEAVILY_DARK (status ok: a soft, non-escalating label).
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, faces, {0: dark, 2: dark, 4: dark}))))
    assert_matches(out, {"status": "ok", "finalVerdict": "HEAVILY_DARK", "framesFlagged": 3, "framesTotal": 5})
    assert combine_tier4({"curtain": out})["overallVerdict"] == "REAL"
    # 2 of 5 dark is not a majority → REAL, but the two frames still count as flagged evidence.
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, faces, {0: dark, 2: dark}))))
    assert_matches(out, {"status": "ok", "finalVerdict": "REAL", "framesFlagged": 2})
    # Blurred majority; v1 `FAKE` reads as a curtain and beats any majority.
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, faces, {1: blurred, 2: blurred, 3: blurred}))))
    assert out["finalVerdict"] == "HEAVILY_BLURRED"
    out = run_curtain_pipeline(
        make_ctx(env, sid, FakeBrain(by_image(env, faces, {1: blurred, 2: blurred, 3: blurred, 4: "VERDICT: FAKE"})))
    )
    assert_matches(out, {"finalVerdict": "CURTAIN_BACKGROUND", "framesFlagged": 4})

    # Errored frames are excluded from the majority: 2 dark of 3 readable.
    boom = RuntimeError("provider 500")
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, faces, {0: dark, 1: dark, 3: boom, 4: boom}))))
    assert_matches(out, {"status": "ok", "finalVerdict": "HEAVILY_DARK", "framesErrored": 2, "framesFlagged": 2})
    assert {f["verdict"] for f in out["perFrame"]} == {"HEAVILY_DARK", "REAL", "ERROR"}
    assert [f["reasoning"] for f in out["perFrame"] if f["verdict"] == "ERROR"] == ["provider 500", "provider 500"]


def test_curtain_insufficient_data_paths(env):
    brain = FakeBrain()
    assert_matches(
        run_curtain_pipeline(make_ctx(env, str(uuid.uuid4()), brain)),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_snapshots", "framesTotal": 0, "perFrame": []},
    )
    sid = env.session()
    env.face_snapshots(sid, 3, missing=(0, 1, 2))
    out = run_curtain_pipeline(make_ctx(env, sid, brain))
    assert_matches(
        out, {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_snapshots_downloaded", "framesAvailable": 3}
    )
    assert brain.args == []

    sid = env.session()
    faces = env.face_snapshots(sid, 4, missing=(1,))
    # Every call fails (e.g. a local model without vision support).
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(RuntimeError("no vision"))))
    assert_matches(
        out,
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "frame_classification_errors",
         "framesAvailable": 4, "framesTotal": 3, "framesErrored": 3, "framesFlagged": 0},
    )
    # The missing snapshot is skipped; names keep the original positions.
    assert [f["frame"] for f in out["perFrame"]] == ["snap_00.jpg", "snap_02.jpg", "snap_03.jpg"]
    # A majority of unparseable replies is "could not verify", not a clean pass.
    out = run_curtain_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, faces, {0: "looks fine", 2: "I think it is ok"}))))
    assert_matches(
        out,
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "frame_verdicts_unparseable", "framesUnknown": 2},
    )
    # Some errored + the rest unparseable → still the unparseable tag (not every frame errored).
    out = run_curtain_pipeline(
        make_ctx(env, sid, FakeBrain(by_image(env, faces, {0: RuntimeError("x"), 2: "??", 3: "??"})))
    )
    assert_matches(out, {"finalVerdict": "INSUFFICIENT_DATA", "error": "frame_verdicts_unparseable", "framesErrored": 1})


# ── video pipeline ───────────────────────────────────────────────────────────


def test_video_names_frames_from_their_offset_and_any_flagged_frame_is_ai_tool_usage(env):
    sid = env.session()
    screens = env.screen_snapshots(sid, [0, 10_400, 19_600, 110_000])
    fake = 'CONTENT: ChatGPT tab: "what to say"\nREASONING: active chat\nVERDICT: FAKE'
    brain = FakeBrain(by_image(env, screens, {2: fake}, default="CONTENT: Buddy UI\nREASONING: interview only\nVERDICT: REAL"))
    out = run_video_pipeline(make_ctx(env, sid, brain))

    assert_matches(
        out,
        {"pipeline": "video", "status": "ok", "finalVerdict": "AI_TOOL_USAGE", "framesTotal": 4, "framesFlagged": 1,
         "framesUnknown": 0, "framesErrored": 0},
    )
    assert "error" not in out and "framesAvailable" not in out
    # `t{offset:03d}.jpg` from the capture epochs: 0 s, 10.4 → 10, 19.6 → 20, 110.
    assert [f["frame"] for f in out["perFrame"]] == ["t000.jpg", "t010.jpg", "t020.jpg", "t110.jpg"]
    assert out["perFrame"][2] == {
        "frame": "t020.jpg", "verdict": "FAKE", "reasoning": "active chat", "content": 'ChatGPT tab: "what to say"',
    }
    assert out["perFrame"][0] == {"frame": "t000.jpg", "verdict": "REAL", "reasoning": "interview only", "content": "Buddy UI"}
    for args in brain.args:
        assert args.callType == "m5_tier4_video" and args.system == VISION_SYSTEM_MESSAGE and args.maxTokens == 250
        assert [p["type"] for p in args.user] == ["text", "image"]
        assert args.user[1]["mediaType"] == "image/png"

    # The compact block quotes the flagged frame under the reference's name.
    block = compact_tier4_for_m5({**combine_tier4({"video": out}), "pipelines": {"video": out}})
    assert block["overallVerdict"] == "FRAUD" and block["overallReason"] == "flagged by: video"
    assert block["pipelines"]["video"]["topFlaggedFrames"] == [
        {"frame": "t020.jpg", "content": 'ChatGPT tab: "what to say"', "reasoning": "active chat"}
    ]


def test_video_fails_closed(env):
    sid = env.session()
    screens = env.screen_snapshots(sid, [0, 10_000, 20_000])
    boom = RuntimeError("provider timeout")

    # Clean run.
    out = run_video_pipeline(make_ctx(env, sid, FakeBrain("VERDICT: REAL")))
    assert_matches(out, {"status": "ok", "finalVerdict": "REAL", "framesTotal": 3, "framesFlagged": 0})
    # ANY errored frame with nothing flagged → INSUFFICIENT_DATA (an API error must not pass as REAL).
    out = run_video_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, screens, {1: boom}, default="VERDICT: REAL"))))
    assert_matches(
        out,
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "frame_classification_errors", "framesErrored": 1},
    )
    assert out["perFrame"][1] == {"frame": "t010.jpg", "verdict": "ERROR", "reasoning": "provider timeout", "content": ""}
    # …but a flagged frame still wins over an errored one.
    out = run_video_pipeline(
        make_ctx(env, sid, FakeBrain(by_image(env, screens, {0: "VERDICT: FAKE", 1: boom}, default="VERDICT: REAL")))
    )
    assert_matches(out, {"status": "ok", "finalVerdict": "AI_TOOL_USAGE", "framesFlagged": 1, "framesErrored": 1})
    # > 50 % unparseable → INSUFFICIENT_DATA; exactly one of three is fine.
    out = run_video_pipeline(
        make_ctx(env, sid, FakeBrain(by_image(env, screens, {0: "hm", 1: "not sure"}, default="VERDICT: REAL")))
    )
    assert_matches(
        out, {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "frame_verdicts_unparseable", "framesUnknown": 2}
    )
    out = run_video_pipeline(make_ctx(env, sid, FakeBrain(by_image(env, screens, {0: "hm"}, default="VERDICT: REAL"))))
    assert_matches(out, {"status": "ok", "finalVerdict": "REAL", "framesUnknown": 1})

    # No screen snapshots at all (screen share never started).
    empty = env.session()
    brain = FakeBrain()
    out = run_video_pipeline(make_ctx(env, empty, brain))
    assert_matches(out, {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_screen_snapshots", "framesTotal": 0})
    assert out["reason"] == (
        "No screen snapshots were captured for this session (screen share never started, or the capture failed)."
    )
    # Rows exist but no file could be read.
    gone = env.session()
    env.screen_snapshots(gone, [0, 10_000], missing=(0, 1))
    assert_matches(
        run_video_pipeline(make_ctx(env, gone, brain)),
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "no_screen_snapshots_downloaded"},
    )
    assert brain.args == []


def test_video_falls_back_to_the_schedule_when_a_snapshot_has_no_offset():
    descriptor = {"alanInterview": {"screenSnapshots": [
        {"imageUrl": "https://x/0.jpg"}, {"imageUrl": "https://x/1.jpg", "timestampSec": None},
        {"imageUrl": None, "timestampSec": 20}, {"imageUrl": "https://x/3.jpg", "timestampSec": 34.5},
    ]}}
    ctx = {"sessionId": "sid", "media": FakeMedia(descriptor), "prompt": PROMPT, "brain": FakeBrain("VERDICT: REAL"),
           "logger": LOGGER, "faceVerify": None}
    out = run_video_pipeline(ctx)
    # i × 10 s for a missing offset; the frame with no URL is dropped; 34.5 rounds half-up to 35.
    assert [f["frame"] for f in out["perFrame"]] == ["t000.jpg", "t010.jpg", "t035.jpg"]


# ── runner ───────────────────────────────────────────────────────────────────


class FakePromptStore:
    def __init__(self, active: dict[str, SystemPromptConfig]):
        self.active = active
        self.asked: list[tuple[str, int | None]] = []

    def try_get_system_prompt_with_model(self, key, track_challenge_id):
        self.asked.append((key, track_challenge_id))
        return self.active.get(key)


def prompt_row(key: str) -> SystemPromptConfig:
    return SystemPromptConfig(content=f"PROMPT {key}", modelName="vision-model", promptId=f"row-{key}", version="v1")


ALL_GATES = {name: prompt_row(key) for name, key in TIER4_PROMPT_KEYS.items()}
NO_GATES = {"identity": None, "curtain": None, "video": None}


@pytest.fixture
def runner_factory(env, monkeypatch):
    """Builds a `Tier4Runner` over a fake brain; the audio pipeline (another
    module) is replaced by a stand-in that records its context."""
    audio_ctx: list[dict] = []
    audio = {"result": audio_disabled()}

    def fake_audio(ctx):
        audio_ctx.append(ctx)
        result = audio["result"]
        if isinstance(result, BaseException):
            raise result
        return dict(result)

    monkeypatch.setattr(runner_module, "_load_run_audio_pipeline", lambda: fake_audio)

    def build(brain, prompt_store=None) -> Tier4Runner:
        runner = Tier4Runner(brain=brain, prompt_store=prompt_store or FakePromptStore({}))
        runner.face_verify = None  # GPT-only, whatever models this machine has
        return runner

    build.audio = audio
    build.audio_ctx = audio_ctx
    return build


def tier4_counters() -> dict:
    return {
        k.removeprefix(metrics.BUDDY_METRICS_PREFIX): v
        for k, v in metrics.snapshot()["counters"].items()
        if "tier4_pipeline_count" in k
    }


def seeded_session(env: Env, monkeypatch, with_profile_pic: bool = True) -> tuple[str, list[str], list[str]]:
    sid = env.session()
    faces = env.face_snapshots(sid, 6)
    screens = env.screen_snapshots(sid, [0, 10_000, 20_000])
    if with_profile_pic:
        env.write("avatar/me.png", PNG)
        real = asm.get_buddy_session_media
        monkeypatch.setattr(
            asm, "get_buddy_session_media", lambda s: {**real(s), "profilePicUrl": "/api/buddy/media/avatar/me.png"}
        )
    return sid, faces, screens


def routed(replies: dict[str, object]):
    """A brain reply function keyed by callType."""
    return lambda args: replies[args.callType](args) if callable(replies[args.callType]) else replies[args.callType]


def test_runner_all_clear_is_real_and_shares_one_media_fetch(env, runner_factory, monkeypatch, caplog):
    sid, _faces, _screens = seeded_session(env, monkeypatch)
    loads: list[str] = []
    patched = asm.get_buddy_session_media
    monkeypatch.setattr(asm, "get_buddy_session_media", lambda s: (loads.append(s), patched(s))[1])
    brain = FakeBrain(routed({
        "m5_tier4_face": "REASONING: same person\nVERDICT: SAME_PERSON",
        "m5_tier4_curtain": "REASONING: bookshelf\nVERDICT: REAL",
        "m5_tier4_video": "CONTENT: Buddy UI\nREASONING: nothing else\nVERDICT: REAL",
    }))
    before = tier4_counters()
    with caplog.at_level(logging.INFO, logger="buddy.tier4"):
        outcome = runner_factory(brain).run({"sessionId": sid, "gates": ALL_GATES})

    assert list(outcome.keys()) == ["overallVerdict", "overallReason", "pipelines", "latencyMs"]
    assert outcome["overallVerdict"] == "REAL" and outcome["overallReason"] == "all pipelines passed"
    assert list(outcome["pipelines"].keys()) == ["identity", "curtain", "video", "audio"]
    assert_matches(outcome["pipelines"]["identity"], {"status": "ok", "finalVerdict": "REAL", "gpt": {"verdict": "SAME"}})
    assert_matches(outcome["pipelines"]["curtain"], {"status": "ok", "finalVerdict": "REAL", "framesAvailable": 6, "framesTotal": 5})
    assert_matches(outcome["pipelines"]["video"], {"status": "ok", "finalVerdict": "REAL", "framesTotal": 3})
    assert outcome["pipelines"]["audio"] == audio_disabled()
    assert isinstance(outcome["latencyMs"], int)

    # One media lookup for the four pipelines; each vision call uses its own prompt row.
    assert loads == [sid]
    assert sorted(a.callType for a in brain.args) == ["m5_tier4_curtain"] * 5 + ["m5_tier4_face"] + ["m5_tier4_video"] * 3
    for args in brain.args:
        assert args.model == "vision-model" and args.promptId == f"row-{args.callType}"
        assert args.user[0] == {"type": "text", "text": f"PROMPT {args.callType}"}
    # The audio pipeline gets the shared media source and the Reality Defender config.
    (audio_ctx,) = runner_factory.audio_ctx
    assert audio_ctx["sessionId"] == sid and isinstance(audio_ctx["media"], Tier4MediaSource)
    assert set(audio_ctx["config"].keys()) == {"apiKey", "enabled", "baseUrl"}

    after = tier4_counters()
    delta = {k: after.get(k, 0) - before.get(k, 0) for k in after}
    assert {k: v for k, v in delta.items() if v} == {
        "tier4_pipeline_count{outcome=ok,pipeline=identity}": 1,
        "tier4_pipeline_count{outcome=ok,pipeline=curtain}": 1,
        "tier4_pipeline_count{outcome=ok,pipeline=video}": 1,
        "tier4_pipeline_count{outcome=skipped,pipeline=audio}": 1,
    }
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("[tier4/identity] face verification complete") and sid in m for m in messages)
    assert any(m.startswith("[tier4/audio] voice analysis skipped") for m in messages)
    assert any(m.startswith("[tier4] deep media checks complete") for m in messages)


def test_runner_any_fraud_verdict_is_fraud_even_next_to_an_errored_pipeline(env, runner_factory, monkeypatch):
    sid, _faces, _screens = seeded_session(env, monkeypatch)
    brain = FakeBrain(routed({
        "m5_tier4_face": "VERDICT: SAME_PERSON",
        "m5_tier4_curtain": RuntimeError("provider down"),
        "m5_tier4_video": 'CONTENT: ChatGPT\nREASONING: answer being read\nVERDICT: FAKE',
    }))
    before = tier4_counters()
    outcome = runner_factory(brain).run({"sessionId": sid, "gates": ALL_GATES})
    assert outcome["overallVerdict"] == "FRAUD" and outcome["overallReason"] == "flagged by: video"
    assert_matches(outcome["pipelines"]["video"], {"status": "ok", "finalVerdict": "AI_TOOL_USAGE", "framesFlagged": 3})
    assert_matches(
        outcome["pipelines"]["curtain"],
        {"status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "frame_classification_errors"},
    )
    after = tier4_counters()
    assert after.get("tier4_pipeline_count{outcome=fraud,pipeline=video}", 0) - before.get(
        "tier4_pipeline_count{outcome=fraud,pipeline=video}", 0) == 1
    assert after.get("tier4_pipeline_count{outcome=insufficient_data,pipeline=curtain}", 0) - before.get(
        "tier4_pipeline_count{outcome=insufficient_data,pipeline=curtain}", 0) == 1

    # Several pipelines flagging are listed in pipeline order; the voice check can flag too.
    runner_factory.audio["result"] = {"pipeline": "audio", "status": "ok", "finalVerdict": "AI_VOICE", "latencyMs": 3}
    brain = FakeBrain(routed({
        "m5_tier4_face": "VERDICT: DIFFERENT_PERSON",
        "m5_tier4_curtain": "VERDICT: FABRIC_CURTAIN",
        "m5_tier4_video": "VERDICT: REAL",
    }))
    outcome = runner_factory(brain).run({"sessionId": sid, "gates": ALL_GATES})
    assert outcome["overallVerdict"] == "FRAUD"
    assert outcome["overallReason"] == "flagged by: identity, curtain, audio"
    assert outcome["pipelines"]["identity"]["finalVerdict"] == "FRAUD_IMPERSONATION"
    assert outcome["pipelines"]["curtain"]["finalVerdict"] == "CURTAIN_BACKGROUND"


def test_runner_an_errored_pipeline_without_fraud_is_suspicious(env, runner_factory, monkeypatch):
    # No profile picture (the local default) → identity NO_REFERENCE (ok); no
    # screen snapshots → video INSUFFICIENT_DATA → SUSPICIOUS.
    sid = env.session()
    env.face_snapshots(sid, 2)
    brain = FakeBrain(routed({"m5_tier4_curtain": "VERDICT: REAL"}))
    outcome = runner_factory(brain).run({"sessionId": sid, "gates": ALL_GATES})
    assert outcome["overallVerdict"] == "SUSPICIOUS" and outcome["overallReason"] == "errors: video"
    assert_matches(outcome["pipelines"]["identity"], {"status": "ok", "finalVerdict": "NO_REFERENCE"})
    assert_matches(outcome["pipelines"]["curtain"], {"status": "ok", "finalVerdict": "REAL", "framesTotal": 2})
    assert_matches(outcome["pipelines"]["video"], {"status": "error", "error": "no_screen_snapshots"})

    # A model without vision support: every vision call fails → each pipeline
    # is its own INSUFFICIENT_DATA, the run itself completes.
    sid, _faces, _screens = seeded_session(env, monkeypatch)
    outcome = runner_factory(FakeBrain(RuntimeError("model has no vision capability"))).run(
        {"sessionId": sid, "gates": ALL_GATES}
    )
    assert outcome["overallVerdict"] == "SUSPICIOUS" and outcome["overallReason"] == "errors: identity, curtain, video"
    assert {outcome["pipelines"][n]["finalVerdict"] for n in ("identity", "curtain", "video")} == {"INSUFFICIENT_DATA"}
    assert outcome["pipelines"]["identity"]["error"] == "gpt: model has no vision capability"


def test_runner_records_a_pipeline_that_raises_as_an_error_pipeline(env, runner_factory, monkeypatch, caplog):
    sid, _faces, _screens = seeded_session(env, monkeypatch)

    def exploding_curtain(_ctx):
        raise ValueError("decoder exploded " + "x" * 400)

    monkeypatch.setattr(runner_module, "run_curtain_pipeline", exploding_curtain)
    runner_factory.audio["result"] = TimeoutError("reality defender poll timed out")
    brain = FakeBrain(routed({"m5_tier4_face": "VERDICT: SAME_PERSON", "m5_tier4_video": "VERDICT: REAL"}))
    before = tier4_counters()
    with caplog.at_level(logging.WARNING, logger="buddy.tier4"):
        outcome = runner_factory(brain).run({"sessionId": sid, "gates": ALL_GATES})

    assert outcome["overallVerdict"] == "SUSPICIOUS" and outcome["overallReason"] == "errors: curtain, audio"
    curtain = outcome["pipelines"]["curtain"]
    assert set(curtain.keys()) == {"pipeline", "status", "finalVerdict", "error", "latencyMs"}
    assert_matches(curtain, {"pipeline": "curtain", "status": "error", "finalVerdict": "INSUFFICIENT_DATA"})
    assert curtain["error"].startswith("ValueError: decoder exploded xxx") and len(curtain["error"]) == 200
    assert outcome["pipelines"]["audio"]["error"] == "TimeoutError: reality defender poll timed out"
    # The others are untouched.
    assert outcome["pipelines"]["identity"]["finalVerdict"] == "REAL"
    assert outcome["pipelines"]["video"]["finalVerdict"] == "REAL"
    after = tier4_counters()
    key = "tier4_pipeline_count{outcome=insufficient_data,pipeline=curtain}"
    assert after.get(key, 0) - before.get(key, 0) == 1
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("[tier4] pipeline threw") and "curtain" in m for m in messages)
    assert any(m.startswith("[tier4/curtain] background analysis insufficient data") for m in messages)


def test_runner_gates_off_is_disabled_not_checked_and_never_touches_the_brain(env, runner_factory, monkeypatch):
    sid, _faces, _screens = seeded_session(env, monkeypatch)
    brain = FakeBrain()
    before = tier4_counters()
    outcome = runner_factory(brain).run({"sessionId": sid, "gates": NO_GATES})
    assert brain.args == []
    assert outcome["overallVerdict"] == "REAL" and outcome["overallReason"] == "all pipelines passed"
    for name, key in TIER4_PROMPT_KEYS.items():
        assert outcome["pipelines"][name] == {
            "pipeline": name,
            "status": "disabled",
            "finalVerdict": "NOT_CHECKED",
            "reason": f"no active {key} prompt for this challenge",
            "latencyMs": 0,
        }
    assert outcome["pipelines"]["audio"]["status"] == "disabled"
    after = tier4_counters()
    for name in ("identity", "curtain", "video", "audio"):
        key = f"tier4_pipeline_count{{outcome=skipped,pipeline={name}}}"
        assert after.get(key, 0) - before.get(key, 0) == 1
    # The compact block reads NOT_CHECKED with the reason for each.
    block = compact_tier4_for_m5(outcome)
    assert block["pipelines"]["curtain"] == {
        "verdict": "NOT_CHECKED", "evidence": "no active m5_tier4_curtain prompt for this challenge",
    }

    # One gate on: only that pipeline calls the model.
    brain = FakeBrain("VERDICT: REAL")
    outcome = runner_factory(brain).run({"sessionId": sid, "gates": {**NO_GATES, "video": ALL_GATES["video"]}})
    assert {a.callType for a in brain.args} == {"m5_tier4_video"}
    assert outcome["pipelines"]["video"]["status"] == "ok" and outcome["pipelines"]["identity"]["status"] == "disabled"


def test_any_tier4_gate_and_prompt_keys():
    assert TIER4_PROMPT_KEYS == {"identity": "m5_tier4_face", "curtain": "m5_tier4_curtain", "video": "m5_tier4_video"}
    assert any_tier4_gate(NO_GATES) is False
    assert any_tier4_gate({}) is False
    for name in ("identity", "curtain", "video"):
        assert any_tier4_gate({**NO_GATES, name: ALL_GATES[name]}) is True
    assert any_tier4_gate(ALL_GATES) is True


def test_resolve_gates_asks_the_prompt_store_per_pipeline(env, runner_factory):
    store = FakePromptStore({"m5_tier4_curtain": prompt_row("m5_tier4_curtain")})
    runner = runner_factory(FakeBrain(), store)
    gates = runner.resolve_gates(55)
    assert list(gates.keys()) == ["identity", "curtain", "video"]
    assert gates["identity"] is None and gates["video"] is None and gates["curtain"].promptId == "row-m5_tier4_curtain"
    assert store.asked == [("m5_tier4_face", 55), ("m5_tier4_curtain", 55), ("m5_tier4_video", 55)]
    assert any_tier4_gate(gates) is True


def test_resolve_gates_through_the_local_prompt_store(env, runner_factory):
    """The gate is the ACTIVE prompt row, resolved by the real `PromptStore`."""
    env.prompt("m5_tier4_face", "FACE PROMPT")
    env.prompt("m5_tier4_curtain", "OLD CURTAIN PROMPT", active=0)  # inactive → off
    env.prompt("m5_scorer", "unrelated")
    runner = runner_factory(FakeBrain(), PromptStore())
    gates = runner.resolve_gates(None)
    assert gates["curtain"] is None and gates["video"] is None
    assert isinstance(gates["identity"], SystemPromptConfig)
    assert gates["identity"].content == "FACE PROMPT" and gates["identity"].modelName is None
    assert any_tier4_gate(gates) is True
    assert any_tier4_gate(runner_factory(FakeBrain(), PromptStore()).resolve_gates(None)) is True
    env.prompt("m5_tier4_video", "VIDEO PROMPT")
    assert runner_factory(FakeBrain(), PromptStore()).resolve_gates(None)["video"].content == "VIDEO PROMPT"


def test_runner_audio_enabled_follows_the_key_and_the_kill_switch(env, runner_factory, monkeypatch):
    monkeypatch.delenv("BUDDY_REALITY_DEFENDER_API_KEY", raising=False)
    runner = runner_factory(FakeBrain())

    def with_rd(api_key, enabled):
        runner.properties = SimpleNamespace(
            reality_defender=SimpleNamespace(api_key=api_key, enabled=enabled, base_url="https://rd.example")
        )
        return runner.audio_enabled()

    assert with_rd("rd_key", True) is True
    assert with_rd("rd_key", False) is False
    assert with_rd(" ", True) is False
    assert with_rd(None, True) is False
    assert runner_module.reality_defender_config(runner.properties) == {
        "apiKey": None, "enabled": True, "baseUrl": "https://rd.example",
    }


# ── end to end: the real client against a local model without vision ─────────


def test_a_local_model_without_vision_is_insufficient_data_end_to_end(env, runner_factory, monkeypatch):
    """Runner → pipelines → the REAL `BrainLlmClient` → an Ollama server whose
    model lists no `vision` capability: every vision pipeline reports its own
    INSUFFICIENT_DATA, nothing is sent to the model, nothing raises."""
    import json

    from buddy.config import Properties
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

    sid, _faces, _screens = seeded_session(env, monkeypatch)
    chats: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.9.0"})
        if path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools"]})
        if path == "/api/chat":
            chats.append(json.loads(request.content))
            return httpx.Response(200, json={"message": {"content": "VERDICT: REAL"}})
        return httpx.Response(404)

    monkeypatch.setenv("BUDDY_LLM_BASE_URL", "http://llm.test:11434/v1")
    monkeypatch.setenv("BUDDY_LLM_MODEL", "qwen2.5:7b-instruct")
    monkeypatch.delenv("BUDDY_LLM_VISION_MODEL", raising=False)
    monkeypatch.setenv("BUDDY_BRAIN_FALLBACK_ENABLED", "false")
    client = BrainLlmClient()
    client.properties = Properties()
    client._http = httpx.Client(transport=httpx.MockTransport(handler))
    traced: list = []
    client.llm_call_log = SimpleNamespace(record=traced.append)

    # Prompt rows with no pinned model → the local default, a text-only model.
    gates = {
        name: SystemPromptConfig(content=f"PROMPT {key}", modelName=None, promptId=f"row-{key}", version="v1")
        for name, key in TIER4_PROMPT_KEYS.items()
    }
    outcome = runner_factory(client).run({"sessionId": sid, "gates": gates})

    assert chats == []  # a frame is never "classified" by a model that cannot see it
    assert outcome["overallVerdict"] == "SUSPICIOUS"
    assert outcome["overallReason"] == "errors: identity, curtain, video"
    for name in ("identity", "curtain", "video"):
        assert_matches(outcome["pipelines"][name], {"status": "error", "finalVerdict": "INSUFFICIENT_DATA"})
    assert outcome["pipelines"]["identity"]["error"].startswith("gpt: [BrainLlmClient] m5_tier4_face unavailable")
    assert outcome["pipelines"]["curtain"]["error"] == "frame_classification_errors"
    assert outcome["pipelines"]["video"]["error"] == "frame_classification_errors"
    # 1 face call + 5 sampled snapshots + 3 screen frames, each traced as an
    # error row with the image bytes redacted; the refusals never trip the breaker.
    assert len(traced) == 9 and all(row.isError and row.model == "qwen2.5:7b-instruct" for row in traced)
    assert all("<inline image omitted from log" in json.dumps(row.request) for row in traced)
    assert client.is_circuit_open("local") is False

    # The same run against a vision-capable model goes through.
    def vision_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "vision"]})
        return handler(request)

    client._http = httpx.Client(transport=httpx.MockTransport(vision_handler))
    client._ollama_vision.clear()
    outcome = runner_factory(client).run({"sessionId": sid, "gates": {**NO_GATES, "video": gates["video"]}})
    assert_matches(outcome["pipelines"]["video"], {"status": "ok", "finalVerdict": "REAL", "framesTotal": 3})
    assert len(chats) == 3 and all(len(c["messages"][1]["images"]) == 1 for c in chats)
    assert outcome["overallVerdict"] == "REAL"
