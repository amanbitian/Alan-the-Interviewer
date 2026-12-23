"""Parity: the pure Tier 4 modules vs the ORIGINAL TypeScript under Node.

  brain/tier4/VisionVerdict.ts   ↔ tier4/vision_verdict.py
  brain/tier4/Tier4Compact.ts    ↔ tier4/tier4_compact.py
  brain/tier4/Tier4Log.ts        ↔ tier4/tier4_log.py
  brain/BrainLlmContent.ts       ↔ brain_llm_content.py
  + the pure helpers of CurtainPipeline / VideoPipeline (`sampleEvenly`,
    `screenFrameName`, constants) and the screen-snapshot offset / capture
    timestamp helpers of developer/ChallengeSubmissionsService (the upstream
    side of `buddy_session_media.py`).

Every function is driven with a fixed-seed generator plus hand-picked edge
cases; results cross the boundary as JSON and are compared with
`normalize(python) == ts`.
"""
from __future__ import annotations

import base64
import random

from buddy.services.buddy import buddy_session_media as asm
from buddy.services.buddy.brain import brain_llm_content as content
from buddy.services.buddy.brain.tier4 import (
    curtain_pipeline,
    identity_pipeline,
    tier4_compact,
    tier4_context,
    tier4_log,
    video_pipeline,
    vision_verdict,
)
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

VISION = "server/services/alan/brain/tier4/VisionVerdict"
COMPACT = "server/services/alan/brain/tier4/Tier4Compact"
LOG = "server/services/alan/brain/tier4/Tier4Log"
CONTENT = "server/services/alan/brain/BrainLlmContent"
CURTAIN = "server/services/alan/brain/tier4/CurtainPipeline"
VIDEO = "server/services/alan/brain/tier4/VideoPipeline"
IDENTITY = "server/services/alan/brain/tier4/IdentityPipeline"
CONTEXT = "server/services/alan/brain/tier4/Tier4Context"
SUBMISSIONS = "server/services/developer/ChallengeSubmissionsService/index"


def _assert_all(py_fn, ts_results, cases, label):
    mismatches = []
    for args, expected in zip(cases, ts_results):
        got = normalize(py_fn(*args))
        if got != expected:
            mismatches.append((args, got, expected))
    assert not mismatches, f"{label}: {len(mismatches)} mismatches, first: {mismatches[:3]}"
    assert len(ts_results) == len(cases)


def _ts_value(module, name):
    return ts_call_batch(module, "__shim.value", [[name]], shim="exports")[0]


# ── generators ───────────────────────────────────────────────────────────────

_WORDS = [
    "eyes", "differ", "same", "jawline", "curtain", "folds", "ChatGPT", "tab", "visible", "room",
    "dark", "blurred", "REAL", "FAKE", "real", "fake", "uncertain", "face", "No", "AI", "image",
    "straße", "ﬁne", "dıct", "ſame", "naïve", "😀", "𝒜", "日本語", "ΐ", "ŉ", "İ", "ǰ",
]
_SPACES = [" ", " ", " ", "\t", " ", "﻿", " ", " ", "\x0b", "\x1c", "\x85", "  "]
_NEWLINES = ["\n", "\n", "\n", "\r\n", "\n\n", "\r", " "]
_IDENTITY_TOKENS = [
    "SAME_PERSON", "DIFFERENT_PERSON", "AI_IMAGE", "NO_FACE", "DARK", "UNCERTAIN", "SAME", "same_person",
    "Different_Person", "ai_image", "no face", "NO_FACE DARK", "UNCERTAIN / SAME_PERSON", "NOT SAME_PERSON",
    "DARKNESS", "", "?", "different person",
]
_CURTAIN_TOKENS = [
    "FABRIC_CURTAIN", "HEAVILY_DARK", "HEAVILY_BLURRED", "FAKE", "REAL", "real", "fake", "fabric_curtain",
    "Heavily_Dark", "heavily blurred", "REAL (not FAKE)", "FAKE or REAL", "UNREAL", "REALLY", "", "curtain",
    "HEAVILY_BLURRED HEAVILY_DARK",
]
_VIDEO_TOKENS = ["FAKE", "REAL", "fake", "real", "REAL not FAKE", "Fake", "UNREAL", "", "AI", "FAKER", "re al"]
_LABELS = [
    "VERDICT", "Verdict", "verdict", "REASONING", "Reasoning", "reasoning", "CONTENT", "Content", "content",
    "VERDICTS", "REASONING_NOTE", "FINAL VERDICT", "NOTE", "verdıct", "REAſONING", "ＶＥＲＤＩＣＴ",
]


def _text(rng, max_words=6):
    out = []
    for _ in range(rng.randint(0, max_words)):
        out.append(rng.choice(_WORDS))
        out.append(rng.choice(_SPACES))
    if rng.random() < 0.2:
        out.append(": extra: colons")
    return "".join(out)


def _reply(rng, tokens):
    lines = []
    for _ in range(rng.randint(0, 5)):
        label = rng.choice(_LABELS)
        lead = rng.choice(["", "", "", " ", "\t", " ", "﻿", "- ", "**"])
        sep = rng.choice([":", ":", ": ", " :", " - ", "", "::", ":\t"])
        if label.upper().startswith("VERDICT") or rng.random() < 0.2:
            body = rng.choice(tokens) + rng.choice(["", "", " ", ".", " (confident)", " "])
        else:
            body = _text(rng)
        lines.append(f"{lead}{label}{sep}{body}")
    if rng.random() < 0.15:
        lines.insert(rng.randint(0, len(lines)), _text(rng))
    return "".join(line + rng.choice(_NEWLINES) for line in lines) if rng.random() < 0.8 else "\n".join(lines)


_PARSE_EDGE = [
    [None],
    [""],
    ["nothing useful"],
    ["VERDICT"],
    ["VERDICT:"],
    ["verdict: same_person"],
    ["REASONING: eyes differ\nVERDICT: DIFFERENT_PERSON"],
    ["VERDICT: SAME_PERSON\nVERDICT: nothing"],
    ["VERDICT: SAME_PERSON\nVERDICT: DARK"],
    ["VERDICT: FAKE\r\nREASONING: a: b: c  "],
    ["REASONING eyes differ"],
    ["REASONING: one\nREASONING: two"],
    ["CONTENT: ChatGPT tab: \"what to say\"\nREASONING: active chat\nVERDICT: FAKE"],
    ["  VERDICT : REAL  "],
    ["﻿VERDICT: FAKE"],
    ["\x85VERDICT: FAKE"],
    ["\x1cVERDICT: REAL"],
    ["VERDICT: REAL VERDICT: FAKE"],
    ["VERDICT: REAL\rVERDICT: FAKE"],
    ["VERDICT: HEAVILY_DARK FABRIC_CURTAIN"],
    ["VERDICT: REAL, not FAKE"],
    ["verdıct: fake"],
    ["verdict: ſame_person"],
    ["VERDICT: straße SAME_PERSON"],
    ["CONTENT:\nVERDICT:REAL\nREASONING:"],
    ["VERDICT: NO_FACE\nVERDICT: AI_IMAGE\nREASONING: x"],
]


@requires_ts
def test_vision_verdict_parsers_match_typescript():
    rng = random.Random(41001)
    for fn, py_fn, tokens in (
        ("parseIdentityVerdict", vision_verdict.parse_identity_verdict, _IDENTITY_TOKENS),
        ("parseCurtainVerdict", vision_verdict.parse_curtain_verdict, _CURTAIN_TOKENS),
        ("parseVideoVerdict", vision_verdict.parse_video_verdict, _VIDEO_TOKENS),
    ):
        cases = list(_PARSE_EDGE)
        for _ in range(700):
            cases.append([_reply(rng, tokens)])
        # Every token table entry on its own VERDICT line, both casings.
        for token in _IDENTITY_TOKENS + _CURTAIN_TOKENS + _VIDEO_TOKENS:
            cases.append([f"VERDICT: {token}"])
            cases.append([f"reasoning: because\nverdict: {token.lower()}\n"])
        ts = ts_call_batch(VISION, fn, cases)
        _assert_all(py_fn, ts, cases, fn)
        # The generator really reaches every verdict of the vocabulary.
        seen = {r["verdict"] for r in ts}
        assert "UNKNOWN" in seen and len(seen) >= 3, seen


_FRAME_VERDICTS = [
    "REAL", "REAL", "REAL", "FAKE", "UNKNOWN", "ERROR", "FABRIC_CURTAIN", "HEAVILY_DARK", "HEAVILY_BLURRED",
    "real", "", "SOMETHING_ELSE",
]


def _frames(rng, max_n=12, vocab=_FRAME_VERDICTS):
    frames = []
    for i in range(rng.randint(0, max_n)):
        frame = {"frame": f"snap_{i:02d}.jpg", "verdict": rng.choice(vocab), "reasoning": _text(rng, 3)}
        if rng.random() < 0.3:
            frame["content"] = _text(rng, 3)
        if rng.random() < 0.03:
            del frame["verdict"]
        frames.append(frame)
    return frames


@requires_ts
def test_curtain_and_frame_set_decisions_match_typescript():
    rng = random.Random(41002)
    f = lambda v: {"frame": "x", "verdict": v, "reasoning": ""}  # noqa: E731
    curtain_cases = [
        [[]],
        [[f("REAL"), f("FABRIC_CURTAIN"), f("ERROR")]],
        [[f("HEAVILY_DARK"), f("HEAVILY_DARK"), f("REAL")]],
        [[f("HEAVILY_DARK"), f("REAL"), f("REAL"), f("REAL")]],
        [[f("HEAVILY_DARK"), f("REAL")]],  # exactly half is not a majority
        [[f("HEAVILY_BLURRED"), f("HEAVILY_BLURRED"), f("HEAVILY_BLURRED"), f("HEAVILY_DARK")]],
        [[f("HEAVILY_BLURRED"), f("HEAVILY_DARK")]],
        [[f("ERROR"), f("ERROR")]],
        [[f("UNKNOWN"), f("UNKNOWN"), f("REAL")]],
        [[f("UNKNOWN"), f("REAL")]],
        [[f("REAL"), f("ERROR"), f("REAL")]],
        [[f("FAKE")]],
        [[f("HEAVILY_DARK"), f("ERROR"), f("ERROR")]],
    ]
    for _ in range(800):
        vocab = rng.choice([_FRAME_VERDICTS, ["REAL", "HEAVILY_DARK"], ["HEAVILY_BLURRED", "UNKNOWN", "ERROR"], ["REAL", "UNKNOWN"]])
        curtain_cases.append([_frames(rng, vocab=vocab)])
    ts = ts_call_batch(VISION, "decideCurtainVerdict", curtain_cases)
    _assert_all(vision_verdict.decide_curtain_verdict, ts, curtain_cases, "decideCurtainVerdict")
    assert {r["finalVerdict"] for r in ts} == {
        "CURTAIN_BACKGROUND", "HEAVILY_DARK", "HEAVILY_BLURRED", "REAL", "INSUFFICIENT_DATA",
    }

    frame_cases = [
        [[], "AI_TOOL_USAGE"],
        [[f("REAL"), f("FAKE"), f("ERROR")], "AI_TOOL_USAGE"],
        [[f("REAL"), f("ERROR")], "AI_TOOL_USAGE"],
        [[f("REAL"), f("UNKNOWN"), f("REAL")], "AI_TOOL_USAGE"],
        [[f("REAL"), f("UNKNOWN"), f("UNKNOWN")], "AI_TOOL_USAGE"],
        [[f("REAL"), f("UNKNOWN")], "AI_TOOL_USAGE"],
        [[f("UNKNOWN")], "AI_TOOL_USAGE"],
        [[f("REAL"), f("REAL")], "AI_TOOL_USAGE"],
        [[f("FABRIC_CURTAIN")], "CURTAIN_BACKGROUND"],
    ]
    for _ in range(800):
        vocab = rng.choice([_FRAME_VERDICTS, ["REAL", "UNKNOWN"], ["REAL", "UNKNOWN", "ERROR"], ["REAL", "FAKE"]])
        frame_cases.append([_frames(rng, vocab=vocab), rng.choice(["AI_TOOL_USAGE", "CURTAIN_BACKGROUND", "X"])])
    ts = ts_call_batch(VISION, "decideFrameSetVerdict", frame_cases)
    _assert_all(vision_verdict.decide_frame_set_verdict, ts, frame_cases, "decideFrameSetVerdict")
    assert {"AI_TOOL_USAGE", "REAL", "INSUFFICIENT_DATA"} <= {r["finalVerdict"] for r in ts}


@requires_ts
def test_combine_identity_verdict_and_thresholds_match_typescript():
    rng = random.Random(41003)
    assert vision_verdict.ADAFACE_CONFIDENT_SAME == _ts_value(VISION, "ADAFACE_CONFIDENT_SAME")
    assert vision_verdict.ADAFACE_LIKELY_DIFFERENT == _ts_value(VISION, "ADAFACE_LIKELY_DIFFERENT")
    assert vision_verdict.ADAFACE_CONFIDENT_DIFFERENT == _ts_value(VISION, "ADAFACE_CONFIDENT_DIFFERENT")

    sims = [
        None, -1, -0.2, 0, 0.05, 0.0999999, 0.1, 0.1000001, 0.15, 0.1999999, 0.2, 0.2000001, 0.25,
        0.2999999, 0.3, 0.30000001, 0.5, 0.62, 1, 2,
    ]
    verdicts = [
        "SAME", "DIFFERENT_PERSON", "AI_IMAGE", "NO_FACE", "DARK", "UNCERTAIN", "UNKNOWN", "ERROR", "NOT_RUN",
        "same", "", None,
    ]
    cases = []
    for sim in sims:
        for verdict in verdicts:
            for has_reference in (True, False):
                cases.append([{"similarity": sim}, {"verdict": verdict}, has_reference])
    cases.append([{}, {"verdict": "SAME"}, True])  # no similarity key at all
    cases.append([{}, {}, True])
    for _ in range(600):
        sim = rng.choice([None, round(rng.uniform(-0.1, 0.6), rng.randint(1, 6))])
        cases.append([
            {"similarity": sim, "verdict": rng.choice(["STRONG_MATCH", "AMBIGUOUS", "NO_FACE_IN_TARGET"])},
            {"verdict": rng.choice(verdicts), "reasoning": _text(rng, 3)},
            rng.random() < 0.9,
        ])
    ts = ts_call_batch(VISION, "combineIdentityVerdict", cases)
    _assert_all(vision_verdict.combine_identity_verdict, ts, cases, "combineIdentityVerdict")
    assert set(ts) == {
        "REAL", "FRAUD_IMPERSONATION", "NEEDS_REVIEW_CONFLICT", "NEEDS_REVIEW_UNCERTAIN", "NEEDS_REVIEW_DARK",
        "NO_FACE", "AI_PROFILE", "NO_REFERENCE",
    }


# ── Tier4Compact / Tier4Log ──────────────────────────────────────────────────

_FINAL_VERDICTS = {
    "identity": [
        "REAL", "FRAUD_IMPERSONATION", "NEEDS_REVIEW_CONFLICT", "NEEDS_REVIEW_UNCERTAIN", "NEEDS_REVIEW_DARK",
        "NO_FACE", "AI_PROFILE", "NO_REFERENCE", "INSUFFICIENT_DATA",
    ],
    "curtain": ["REAL", "CURTAIN_BACKGROUND", "HEAVILY_DARK", "HEAVILY_BLURRED", "INSUFFICIENT_DATA"],
    "video": ["REAL", "AI_TOOL_USAGE", "INSUFFICIENT_DATA"],
    "audio": ["NOT_CHECKED", "REAL", "AI_VOICE", "VOICE_SUSPICIOUS", "INSUFFICIENT_DATA"],
}
_LONG = "evidence 😀 " * 40  # > 300 UTF-16 units, astral characters around the cut


def _maybe(rng, d, key, value, p=0.85):
    """Set `key` most of the time; sometimes leave it off (undefined) or null."""
    roll = rng.random()
    if roll < p:
        d[key] = value
    elif roll < p + (1 - p) / 2:
        d[key] = None


def _pipeline_result(rng, name):
    status = rng.choice(["ok", "ok", "ok", "error", "disabled"])
    result = {"pipeline": name, "status": status}
    if status == "disabled":
        result["finalVerdict"] = "NOT_CHECKED"
        _maybe(rng, result, "reason", f"no active m5_tier4_{name} prompt for this challenge")
        _maybe(rng, result, "latencyMs", 0)
        return result
    final = "INSUFFICIENT_DATA" if status == "error" and rng.random() < 0.8 else rng.choice(_FINAL_VERDICTS[name])
    _maybe(rng, result, "finalVerdict", rng.choice([final, final, final, ""]), 0.95)
    if status == "error":
        _maybe(rng, result, "error", rng.choice(["no_snapshots", "ve_media: boom", "frame_classification_errors"]), 0.8)
    if rng.random() < 0.2:
        _maybe(rng, result, "reason", _text(rng, 4))
    _maybe(rng, result, "latencyMs", rng.randint(0, 90000), 0.9)
    if name == "identity":
        if rng.random() < 0.9:
            ada = {}
            _maybe(rng, ada, "similarity", rng.choice([None, 0.62, 0.25, 0.1, 1, 0, 1.0, 0.30000000000000004, 1e-7]))
            _maybe(rng, ada, "verdict", rng.choice(["STRONG_MATCH", "NOT_AVAILABLE", "ERROR:Error", "AMBIGUOUS"]))
            _maybe(rng, result, "adaface", ada, 0.95)
        if rng.random() < 0.9:
            gpt = {}
            _maybe(rng, gpt, "verdict", rng.choice(["SAME", "DIFFERENT_PERSON", "NOT_RUN", "ERROR", "UNKNOWN"]))
            _maybe(rng, gpt, "reasoning", rng.choice(["same jawline", "", _LONG, _text(rng, 6), "😀" * 151, "a" + "😀" * 150]))
            _maybe(rng, result, "gpt", gpt, 0.95)
        _maybe(rng, result, "referenceSource", rng.choice(["profile_pic_live", "none"]))
    elif name in ("curtain", "video"):
        frames = []
        for i in range(rng.randint(0, 8)):
            frame = {}
            _maybe(rng, frame, "frame", f"t{i * 10:03d}.jpg" if name == "video" else f"snap_{i:02d}.jpg", 0.9)
            _maybe(
                rng, frame, "verdict",
                rng.choice(["REAL", "FAKE", "UNKNOWN", "ERROR", "FABRIC_CURTAIN", "HEAVILY_DARK", "HEAVILY_BLURRED"]),
                0.97,
            )
            _maybe(rng, frame, "reasoning", rng.choice([_text(rng, 5), _LONG, "x" * 199 + "😀", "x" * 200 + "😀"]), 0.9)
            _maybe(rng, frame, "content", rng.choice([_text(rng, 5), _LONG, ""]), 0.6)
            frames.append(frame)
        _maybe(rng, result, "perFrame", frames, 0.9)
        _maybe(rng, result, "framesAvailable", rng.randint(0, 40), 0.5)
        _maybe(rng, result, "framesTotal", len(frames), 0.9)
        _maybe(rng, result, "framesFlagged", rng.randint(0, len(frames)), 0.9)
        _maybe(rng, result, "framesUnknown", rng.randint(0, len(frames)), 0.9)
        _maybe(rng, result, "framesErrored", rng.randint(0, len(frames)), 0.9)
    else:
        _maybe(rng, result, "requestId", "rd-123", 0.7)
        _maybe(rng, result, "rdStatus", rng.choice(["FAKE", "AUTHENTIC", "SUSPICIOUS", ""]), 0.7)
        _maybe(rng, result, "rdScore", rng.choice([91, 0, 44.5, 12.0, "91"]), 0.7)
        _maybe(rng, result, "clipsTotal", rng.randint(0, 20), 0.7)
        _maybe(rng, result, "clipsMerged", rng.randint(0, 20), 0.7)
    return result


def _pipelines(rng):
    pipelines = {}
    for name in ("identity", "curtain", "video", "audio"):
        if rng.random() < 0.95:
            pipelines[name] = _pipeline_result(rng, name)
    return pipelines


@requires_ts
def test_tier4_compact_matches_typescript():
    rng = random.Random(41004)
    assert _ts_value(COMPACT, "combineTier4") == "__function__"

    combine_cases = [[{}]]
    for _ in range(700):
        combine_cases.append([_pipelines(rng)])
    ts = ts_call_batch(COMPACT, "combineTier4", combine_cases)
    _assert_all(tier4_compact.combine_tier4, ts, combine_cases, "combineTier4")
    assert {r["overallVerdict"] for r in ts} == {"REAL", "SUSPICIOUS", "FRAUD"}

    pipeline_cases = [
        ["identity", None],
        ["curtain", None],
        ["audio", {"pipeline": "audio", "status": "disabled", "finalVerdict": "NOT_CHECKED"}],
        ["identity", {"pipeline": "identity", "status": "ok", "finalVerdict": "REAL"}],
        ["video", {"pipeline": "video", "status": "ok", "finalVerdict": "REAL"}],
        ["audio", {"pipeline": "audio", "status": "error", "finalVerdict": "INSUFFICIENT_DATA", "error": "merge_failed"}],
        ["audio", {"pipeline": "audio", "status": "ok", "finalVerdict": "REAL", "clipsMerged": 3}],
        ["other", {"pipeline": "other", "status": "ok", "finalVerdict": "", "error": "e"}],
        ["other", {"pipeline": "other", "status": "ok", "reason": "r", "error": "e"}],
    ]
    for _ in range(900):
        name = rng.choice(["identity", "curtain", "video", "audio"])
        # Mostly the pipeline's own result; sometimes another pipeline's shape under this name.
        shape = name if rng.random() < 0.9 else rng.choice(["identity", "curtain", "video", "audio"])
        pipeline_cases.append([name, _pipeline_result(rng, shape)])
    ts = ts_call_batch(COMPACT, "compactTier4Pipeline", pipeline_cases)
    _assert_all(tier4_compact.compact_tier4_pipeline, ts, pipeline_cases, "compactTier4Pipeline")

    block_cases = []
    for _ in range(400):
        pipelines = _pipelines(rng)
        outcome = {**tier4_compact.combine_tier4(pipelines), "pipelines": pipelines, "latencyMs": rng.randint(0, 9999)}
        block_cases.append([outcome])
    ts = ts_call_batch(COMPACT, "compactTier4ForM5", block_cases)
    _assert_all(tier4_compact.compact_tier4_for_m5, ts, block_cases, "compactTier4ForM5")


@requires_ts
def test_tier4_log_matches_typescript():
    rng = random.Random(41005)
    assert tier4_log.TIER4_CHECK_NAMES == _ts_value(LOG, "TIER4_CHECK_NAMES")
    cases = [
        [{"pipeline": "audio", "status": "disabled", "finalVerdict": "NOT_CHECKED", "reason": "off", "latencyMs": 0}],
        [{"pipeline": "identity", "status": "ok", "finalVerdict": "REAL"}],
        [{"pipeline": "identity", "status": "ok", "finalVerdict": "REAL", "adaface": None, "gpt": None}],
        [{"pipeline": "video", "status": "error"}],
        [{"pipeline": "mystery", "status": "ok", "finalVerdict": "REAL"}],
        [{"pipeline": "mystery", "status": "disabled"}],
        [{"status": "error", "error": "x"}],
    ]
    for _ in range(900):
        cases.append([_pipeline_result(rng, rng.choice(["identity", "curtain", "video", "audio"]))])
    ts = ts_call_batch(LOG, "tier4PipelineLogEntry", cases)
    _assert_all(tier4_log.tier4_pipeline_log_entry, ts, cases, "tier4PipelineLogEntry")
    assert {r["level"] for r in ts} == {"info", "warn"}


# ── BrainLlmContent ──────────────────────────────────────────────────────────

_MEDIA_TYPES = [
    None, "", "image/jpeg", "image/png", "image/webp", "IMAGE/PNG", " image/png ", "image/png; charset=binary",
    "image/webp;q=1", "Image/WebP ; x", "application/octet-stream", "image/gif", "image/jpg", "png",
    "﻿image/png", "\x85image/png", "image/png ", ";image/png", "image/png;image/webp", "text/html",
    "ımage/png", "image/pnG", "IMAGE/WEBP\t",
]
_PATHS = [
    None, "", "a.png", "a.PNG", "a.webp", "a.jpg", "a.jpeg", "a.JPEG", "a.bin", "a", "buddy/x/face_snapshots/1-2.png?X-Goog=1",
    "https://x/a.jpg#frag", "https://x/a.webp?sig=a.png", "a.png#x.jpg", "a.jpg?", "a.png.", ".png", "png", "a.jpgx",
    "/api/buddy/media/sid/screen_snapshots/1762855200000-uuid.webp", "a.PnG?x#y", "?a.png", "#a.png", "a.jpeg ",
    "a.KPG", "a.ＰＮＧ",
]


@requires_ts
def test_media_type_helpers_match_typescript():
    rng = random.Random(41006)
    type_cases = [[m] for m in _MEDIA_TYPES]
    path_cases = [[p] for p in _PATHS]
    for _ in range(500):
        base = rng.choice(["image/png", "image/webp", "image/jpeg", "image/gif", "application/pdf", "x"])
        mutated = "".join(c.upper() if rng.random() < 0.3 else c for c in base)
        type_cases.append([rng.choice(_SPACES + [""]) + mutated + rng.choice(["", ";", "; a=b", " ", "\t", "﻿", ";;"])])
        stem = rng.choice(["a", "buddy/s/face_snapshots/1-2", "https://h/p/q", "x.y", ""])
        ext = rng.choice([".png", ".webp", ".jpg", ".jpeg", ".gif", ".bin", "", ".PNG", ".JpEg", ".WEBP"])
        tail = rng.choice(["", "", "?x=1", "#f", "?a.png", "#b.webp", "?x#y", "."])
        path_cases.append([stem + ext + tail])
    ts = ts_call_batch(CONTENT, "normaliseImageMediaType", type_cases)
    _assert_all(content.normalise_image_media_type, ts, type_cases, "normaliseImageMediaType")
    assert set(ts) == {"image/jpeg", "image/png", "image/webp"}
    ts = ts_call_batch(CONTENT, "imageMediaTypeFromPath", path_cases)
    _assert_all(content.image_media_type_from_path, ts, path_cases, "imageMediaTypeFromPath")
    assert set(ts) == {None, "image/jpeg", "image/png", "image/webp"}


def _b64(rng, max_len=300):
    return base64.b64encode(bytes(rng.getrandbits(8) for _ in range(rng.randint(0, max_len)))).decode("ascii")


def _part_specs(rng):
    specs = []
    for _ in range(rng.randint(0, 5)):
        if rng.random() < 0.5:
            specs.append({"text": rng.choice([_text(rng, 5), "Photo A (Buddy interview):", "", "json please", "😀"])})
        else:
            specs.append({"b64": _b64(rng), "mediaType": rng.choice(_MEDIA_TYPES)})
    return specs


def _py_map_parts(specs):
    parts = [
        content.image_part(base64.b64decode(s["b64"]), s.get("mediaType")) if "b64" in s else content.text_part(s["text"])
        for s in specs
    ]
    openai = content.to_open_ai_input(parts)
    anthropic = content.to_anthropic_user_content(parts)
    return {
        "parts": parts,
        "openai": openai,
        "anthropic": anthropic,
        "redactedOpenai": content.redact_image_payloads({"model": "m", "input": openai}),
        "redactedAnthropic": content.redact_image_payloads({"messages": [{"role": "user", "content": anthropic}]}),
    }


@requires_ts
def test_content_parts_and_provider_mappings_match_typescript():
    rng = random.Random(41007)
    # imagePart / textPart (the Buffer crosses the boundary as base64 → shim).
    image_cases = [["", None], [base64.b64encode(b"jpegbytes").decode(), "image/jpeg; charset=binary"], ["AA==", "application/octet-stream"]]
    for _ in range(300):
        image_cases.append([_b64(rng), rng.choice(_MEDIA_TYPES)])
    ts = ts_call_batch(CONTENT, "__shim.imagePartB64", image_cases, shim="tier4_content")
    _assert_all(lambda b64, mt: content.image_part(base64.b64decode(b64), mt), ts, image_cases, "imagePart")
    text_cases = [[_text(rng, 8)] for _ in range(100)] + [[""], ["Photo A:"]]
    ts = ts_call_batch(CONTENT, "textPart", text_cases)
    _assert_all(content.text_part, ts, text_cases, "textPart")

    # Parts built by each side from the same specs, mapped per provider and redacted.
    spec_cases = [[[]], [[{"text": "Photo A:"}, {"b64": base64.b64encode(b"jpegbytes").decode(), "mediaType": "image/jpeg; charset=binary"}]]]
    for _ in range(500):
        spec_cases.append([_part_specs(rng)])
    ts = ts_call_batch(CONTENT, "__shim.mapParts", spec_cases, shim="tier4_content")
    _assert_all(_py_map_parts, ts, spec_cases, "mapParts")

    # Plain strings stay strings; hand-written part lists (incl. malformed ones).
    user_cases = [
        ["hello"],
        [""],
        [[]],
        [[{"type": "text", "text": "a"}]],
        [[{"type": "image", "mediaType": "image/png", "data": "QUJD"}]],
        [[{"type": "text"}]],  # no text → key dropped on the wire
        [[{"type": "text", "text": None}]],
        [[{"type": "image", "mediaType": "image/png"}]],  # no data → "undefined" in the data URI
        [[{"type": "image", "data": "QUJD"}]],
        [[{"type": "image", "mediaType": None, "data": None}]],
        [[{"type": "other", "mediaType": "image/webp", "data": "QQ=="}]],  # anything not text is an image
        [[{"type": "text", "text": "x", "extra": 1}, {"type": "image", "mediaType": "image/jpeg", "data": "", "extra": 2}]],
    ]
    for fn, py_fn in (("toOpenAiInput", content.to_open_ai_input), ("toAnthropicUserContent", content.to_anthropic_user_content)):
        ts = ts_call_batch(CONTENT, fn, user_cases)
        _assert_all(py_fn, ts, user_cases, fn)


def _json_value(rng, depth=0):
    """Random JSON with image-shaped objects sprinkled at every depth."""
    roll = rng.random()
    if depth > 3 or roll < 0.25:
        return rng.choice([None, True, False, 0, 1, -2.5, "", "plain", "data:image/png;base64,QUJD", _text(rng, 3)])
    if roll < 0.4:
        return [_json_value(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    if roll < 0.55:
        url = rng.choice([
            "data:image/jpeg;base64," + _b64(rng, 60), _b64(rng, 60), "data:;base64,", "data:x", "https://x/a.jpg",
            "data:a,b,c", "", "data:image/png;base64,😀😀😀", "\ndata:image/png;base64,QUJD", "data:image\n/png;base64,QUJDRA==",
            None, 5, {"url": "data:image/png;base64,QUJD"},
        ])
        return {"type": rng.choice(["input_image", "input_image", "image_url", "image"]), "image_url": url, "detail": "auto"}
    if roll < 0.7:
        source = rng.choice([
            {"type": "base64", "media_type": "image/jpeg", "data": _b64(rng, 60)},
            {"type": "base64", "media_type": "image/png", "data": "data:image/png;base64," + _b64(rng, 30)},
            {"type": "url", "url": "https://x/a.jpg"},
            {"data": 5}, {"data": None}, {}, [], ["x"], None, "str", 0,
            {"data": "QUJD", "nested": {"type": "input_image", "image_url": "QUJD"}},
        ])
        out = {"type": rng.choice(["image", "image", "input_image", "text"]), "source": source}
        if rng.random() < 0.3:
            out["cache_control"] = {"type": "ephemeral"}
        return out
    keys = rng.sample(["model", "input", "messages", "content", "role", "type", "text", "source", "image_url", "10", "2", "meta"], rng.randint(0, 5))
    return {k: _json_value(rng, depth + 1) for k in keys}


@requires_ts
def test_redact_image_payloads_matches_typescript():
    rng = random.Random(41008)
    cases = [
        [{"input": "plain"}],
        [None], ["str"], [0], [False], [[]], [{}],
        [{"type": "input_image", "image_url": "data:image/png;base64,QUJDRA=="}],
        [{"type": "input_image", "image_url": "QUJDRA=="}],
        [{"type": "input_image", "image_url": ""}],
        [{"type": "input_image", "image_url": {"url": "data:image/png;base64,QUJD"}}],
        [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJDRA=="}}],
        [{"type": "image", "source": {"type": "url", "url": "https://x"}}],
        [{"type": "image", "source": ["data"]}],
        [{"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}],  # chat-completions shape: untouched upstream
        [{"role": "user", "content": "x", "images": ["QUJD"]}],  # ollama shape: untouched upstream
        [[{"type": "input_image", "image_url": "x" * 1001}, {"type": "input_text", "text": "t"}]],
    ]
    for _ in range(900):
        cases.append([_json_value(rng)])
    ts = ts_call_batch(CONTENT, "redactImagePayloads", cases)
    _assert_all(content.redact_image_payloads, ts, cases, "redactImagePayloads")
    assert any("<inline image omitted from log" in str(r) for r in ts)
    # Key order of the walked copy is part of what gets persisted.
    for (value,), expected in zip(cases[-200:], ts[-200:]):
        got = content.redact_image_payloads(value)
        if isinstance(got, dict) and isinstance(expected, dict):
            assert list(normalize(got).keys()) == list(expected.keys())


# ── pipeline helpers and constants ───────────────────────────────────────────


@requires_ts
def test_sample_evenly_and_screen_frame_name_match_typescript():
    rng = random.Random(41009)
    cases = [[[], 5], [["a"], 5], [["a", "b", "c"], 0], [["a", "b", "c"], -1], [list(range(6)), 1]]
    for n in range(0, 45):
        for count in (1, 2, 3, 4, 5, 6, 7):
            cases.append([[f"s{i}" for i in range(n)], count])
    for _ in range(300):
        cases.append([[f"s{i}" for i in range(rng.randint(0, 200))], rng.randint(0, 12)])
    ts = ts_call_batch(CURTAIN, "sampleEvenly", cases)
    _assert_all(curtain_pipeline.sample_evenly, ts, cases, "sampleEvenly")

    name_cases = [[0], [110], [10], [5], [9.5], [10.5], [0.5], [0.49999999999999994], [-0.5], [-3], [999], [1000], [123456],
                  [1e21], [2.5], [3.5], [119.999], [1.0]]
    for _ in range(500):
        name_cases.append([rng.choice([rng.randint(0, 130), round(rng.uniform(-5, 130), rng.randint(0, 3)), rng.randint(0, 12) * 10 + 0.5])])
    ts = ts_call_batch(VIDEO, "screenFrameName", name_cases)
    _assert_all(video_pipeline.screen_frame_name, ts, name_cases, "screenFrameName")


@requires_ts
def test_tier4_constants_match_typescript():
    assert curtain_pipeline.TIER4_CURTAIN_PROMPT_KEY == _ts_value(CURTAIN, "TIER4_CURTAIN_PROMPT_KEY") == "m5_tier4_curtain"
    assert curtain_pipeline.CURTAIN_SYSTEM_MESSAGE == _ts_value(CURTAIN, "CURTAIN_SYSTEM_MESSAGE")
    assert curtain_pipeline.CURTAIN_SAMPLE_SIZE == _ts_value(CURTAIN, "CURTAIN_SAMPLE_SIZE")
    assert video_pipeline.TIER4_VIDEO_PROMPT_KEY == _ts_value(VIDEO, "TIER4_VIDEO_PROMPT_KEY") == "m5_tier4_video"
    assert video_pipeline.SCREEN_FRAME_INTERVAL_SEC == _ts_value(VIDEO, "SCREEN_FRAME_INTERVAL_SEC")
    assert video_pipeline.SCREEN_FRAME_MAX_SEC == _ts_value(VIDEO, "SCREEN_FRAME_MAX_SEC")
    assert identity_pipeline.TIER4_IDENTITY_PROMPT_KEY == _ts_value(IDENTITY, "TIER4_IDENTITY_PROMPT_KEY") == "m5_tier4_face"
    assert identity_pipeline.ADAFACE_NOT_AVAILABLE == _ts_value(IDENTITY, "ADAFACE_NOT_AVAILABLE")
    assert tier4_context.VISION_SYSTEM_MESSAGE == _ts_value(CONTEXT, "VISION_SYSTEM_MESSAGE")


# ── developer/ChallengeSubmissionsService helpers (buddy_session_media.py) ────

# The service file imports two directory modules and the GCS client, which the
# bundler cannot resolve; they are swapped for stubbed infra paths. No logic
# is touched — the helpers under test are the pure functions at the bottom of
# the file.
_SUBMISSIONS_PATCHES = [
    ("from 'server/services/media';", "from 'server/services/utils/media';"),
    ("from 'server/services/alan/MediaService';", "from 'server/services/utils/AlanMediaService';"),
    ("from 'server/services/acc/Dv2ChallengeSubmitService';", "from 'server/services/utils/Dv2ChallengeSubmitService';"),
]
_SUBMISSIONS_PRIVATE = ["capturedAtFromGcsPath", "captureEpochMsFromGcsPath", "extensionOf"]


def _submissions(fn, cases):
    return ts_call_batch_ext(
        SUBMISSIONS, fn, cases, private_exports=_SUBMISSIONS_PRIVATE, source_patches=_SUBMISSIONS_PATCHES
    )


def _snapshot_key(rng, t0):
    roll = rng.random()
    if roll < 0.6:
        epoch = t0 + rng.choice([0, 10_000, 10_400, 9_500, 20_499, 20_500, 110_000, -3_000, rng.randint(0, 130_000)])
        return f"buddy/s/screen_snapshots/{epoch}-{rng.randint(0, 99)}.jpg"
    if roll < 0.75:
        return rng.choice(["legacy.jpg", "buddy/s/screen_snapshots/abc-1.jpg", "buddy/s/screen_snapshots/123-1.jpg", ""])
    digits = "".join(rng.choice("0123456789") for _ in range(rng.choice([9, 10, 13, 16, 17, 18])))
    return f"s/{digits}-x.png"


@requires_ts
def test_screen_snapshot_offsets_and_capture_helpers_match_typescript():
    rng = random.Random(41010)
    t0 = 1_762_855_200_000
    assert asm.SCREEN_SNAPSHOT_INTERVAL_SEC == _submissions("SCREEN_SNAPSHOT_INTERVAL_SEC.valueOf", [[]])[0]
    assert asm.SIGNED_URL_TTL_SECONDS == _submissions("SIGNED_URL_TTL_SECONDS.valueOf", [[]])[0]

    offset_cases = [
        [[]],
        [[
            {"gcsPath": f"buddy/s/screen_snapshots/{t0}-a.jpg", "sequenceNum": 1},
            {"gcsPath": f"buddy/s/screen_snapshots/{t0 + 10_400}-b.jpg", "sequenceNum": 2},
            {"gcsPath": f"buddy/s/screen_snapshots/{t0 + 110_000}-c.jpg", "sequenceNum": 12},
        ]],
        [[{"gcsPath": "legacy.jpg", "sequenceNum": 3}, {"gcsPath": "legacy2.jpg", "sequenceNum": None}]],
        [[{"gcsPath": "legacy.jpg", "sequenceNum": 0}, {"gcsPath": f"x/{t0}-a.jpg", "sequenceNum": -1}]],
    ]
    for _ in range(600):
        artifacts = [
            {"gcsPath": _snapshot_key(rng, t0), "sequenceNum": rng.choice([None, 0, 1, 2, 5, 12, -1, i + 1])}
            for i in range(rng.randint(0, 14))
        ]
        offset_cases.append([artifacts])
    ts = _submissions("screenSnapshotOffsetsSec", offset_cases)
    _assert_all(asm.screen_snapshot_offsets_sec, ts, offset_cases, "screenSnapshotOffsetsSec")

    paths = [
        "", "legacy.jpg", f"buddy/s/face_snapshots/{t0}-uuid.jpg", f"{t0}-uuid.jpg", f"{t0}uuid.jpg", "123456789-x.jpg",
        "1234567890-x.jpg", "12345678901234567-x.jpg", "123456789012345678-x.jpg", "0000000000-x.jpg",
        "8640000000000000-x.png", "0253402300800000-x.png", "253402300799999-x.png", "253402300800000-x.png",
        "a/b/c/", "a/1762855200000-", "١٢٣٤٥٦٧٨٩٠-x.jpg", "x.tar.gz", ".hidden", "noext", "a.b/c", "A.WEBM", "a/b.M4A",
        "9007199254740993-x.jpg",
    ]
    for _ in range(400):
        paths.append(_snapshot_key(rng, t0))
    path_cases = [[p] for p in paths]
    ts = _submissions("captureEpochMsFromGcsPath", path_cases)
    # A 17-digit epoch is a double on both sides; Node prints its shortest
    # round-trip form (…780 for …784), so compare as doubles, not as text.
    ts = [None if r is None else float(r) for r in ts]
    _assert_all(asm.capture_epoch_ms_from_gcs_path, ts, path_cases, "captureEpochMsFromGcsPath")
    assert sum(r is not None for r in ts) > 100 and sum(r is None for r in ts) > 20
    ts = _submissions("extensionOf", path_cases)
    _assert_all(asm.extension_of, ts, path_cases, "extensionOf")

    # `new Date(ms).toISOString()` throws a RangeError past ±8.64e15 ms.
    ts = _submissions("capturedAtFromGcsPath", path_cases)
    for (path,), expected in zip(path_cases, ts):
        if isinstance(expected, dict) and "__error__" in expected:
            try:
                asm.captured_at_from_gcs_path(path)
            except ValueError:
                continue
            raise AssertionError(f"expected a RangeError twin for {path!r}")
        assert asm.captured_at_from_gcs_path(path) == expected, path
    assert any(isinstance(r, dict) for r in ts) and any(isinstance(r, str) for r in ts)
