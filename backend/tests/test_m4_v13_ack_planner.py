"""Port of test/server/unit/services/alan/M4V13AckPlanner.test.ts (itself a
port of the brain team's tests/test_orchestrator_m4v13.py plus the
record/promote bookkeeping and the payload contract). No network, no DB."""
import json

import pytest

from buddy.services.buddy.brain.domain_evaluator_payload import adapt_domain_evaluator_payload
from buddy.services.buddy.brain.m4_v13_ack_planner import (
    M4V13_CONNECTOR_CAP,
    M4V13_CONNECTORS,
    M4V13_OPENING_VARIANTS,
    M4V13_SHORT_NOD_PHRASES,
    M4V13_TARGET_SHAPE_MIX,
    choose_m4_v13_shape,
    derive_m4_v13_turn_state,
    empty_m4_v13_ack_state,
    m4_v13_ack_state_from_json,
    m4_v13_available_connectors,
    m4_v13_heuristic_state,
    m4_v13_opening_variant_for,
    next_m4_v13_short_nod_phrase,
    plan_m4_v13_ack,
    post_process_m4_v13_ack,
    promote_m4_v13_ack_record,
    record_m4_v13_ack_turn,
    validate_m4_v13_ack,
)
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_v13_prompt import m4_v13_user_message


def directives(**overrides):
    d = {
        "preferredAckShape": "connector",
        "availableConnectors": ["Got it —", "Right —"],
        "preferredShortNodPhrase": "Right.",
        "preferredOpeningVariant": None,
        "heuristicState": "substantive",
    }
    d.update(overrides)
    return d


# ── ack state serialization (Gap 2) ──────────────────────────────────────────
def test_hydrates_garbage_as_fresh():
    for value in [None, "nope", 42, [], {"shapes": "x"}]:
        assert m4_v13_ack_state_from_json(value) == empty_m4_v13_ack_state()


def test_round_trips_through_json():
    s1 = empty_m4_v13_ack_state()
    s1["turnCount"] = 7
    s1["shapes"] = ["connector", "short_nod", "skip", "connector", "bridge", "connector", "skip"]
    s1["acksSpoken"] = ["Got it — foo", "Right.", "Makes sense — bar"]
    s1["shortNodsSpoken"] = ["Right.", "Understood."]
    assert m4_v13_ack_state_from_json(json.loads(json.dumps(s1))) == s1


def test_ignores_unknown_fields_and_shapes():
    s = m4_v13_ack_state_from_json(
        {
            "turnCount": 3,
            "shapes": ["connector", "wave", 7, "skip"],
            "acksSpoken": ["Got it — a", None],
            "unknownFutureField": "xyz",
        }
    )
    assert s["turnCount"] == 3
    assert s["shapes"] == ["connector", "skip"]
    assert s["acksSpoken"] == ["Got it — a"]


# ── opening variant determinism (Gap 3) ──────────────────────────────────────
def test_same_seed_same_variant():
    assert m4_v13_opening_variant_for("my-stable-uuid-1234") == m4_v13_opening_variant_for("my-stable-uuid-1234")
    assert m4_v13_opening_variant_for("my-stable-uuid-1234") in M4V13_OPENING_VARIANTS


def test_spreads_seeds():
    seen = {m4_v13_opening_variant_for(f"seed-{c}") for c in "abcdefgh"}
    assert len(seen) >= 2


def test_variant_only_on_opening_connector():
    opening = plan_m4_v13_ack(
        {"answer": "Toronto.", "stageId": "opening", "state": empty_m4_v13_ack_state(), "sessionId": "sess-1"}
    )
    assert opening["preferredAckShape"] == "connector"
    assert opening["preferredOpeningVariant"] == m4_v13_opening_variant_for("sess-1")
    assert opening["availableConnectors"] == list(M4V13_CONNECTORS)
    assert opening["preferredShortNodPhrase"] is None
    employment = plan_m4_v13_ack(
        {"answer": "Toronto.", "stageId": "employment0", "state": empty_m4_v13_ack_state(), "sessionId": "sess-1"}
    )
    assert employment["preferredOpeningVariant"] is None


# ── heuristic pre-classifier (Gap 7 markers) ─────────────────────────────────
@pytest.mark.parametrize(
    "answer,expected",
    [
        ("Sorry, can you repeat that?", "meta"),
        ("Un momento por favor", "meta"),
        ("Un moment s'il vous plaît", "meta"),
        ("Ek minute please", "meta"),
        ("[inaudible] the answer is...", "meta"),
        (
            "I owned the retention dashboard end-to-end, moving from batch to streaming with Kafka and Redis for caching.",
            "substantive",
        ),
        # Leading filler + real content is NOT a pause (2026-09-24 rule).
        (
            "One moment. I'd handle it by first setting up the sandbox, then reconciling the ledger against the bank export.",
            "substantive",
        ),
    ],
)
def test_heuristic(answer, expected):
    assert m4_v13_heuristic_state(answer) == expected


# ── shape scheduler ──────────────────────────────────────────────────────────
def choose(prior, turn_idx, stage_id="employment0", heuristic="substantive"):
    return choose_m4_v13_shape(
        {"heuristicState": heuristic, "stageId": stage_id, "priorShapes": prior, "turnIdx": turn_idx}
    )


def test_forced_skip_stages():
    assert choose([], 0, "closing") == "skip"
    assert choose([], 0, "candidateaddendum") == "skip"
    assert choose([], 0, "candidateAddendum") == "skip"


def test_meta_forces_skip():
    assert choose([], 0, "employment0", "meta") == "skip"


def test_never_two_skips():
    assert choose(["skip"], 1) != "skip"


def test_opens_with_connector():
    assert choose([], 0) == "connector"


def test_tracks_target_mix():
    prior = []
    for i in range(100):
        prior.append(choose(list(prior), i))
    for shape, target in M4V13_TARGET_SHAPE_MIX:
        actual = len([s for s in prior if s == shape]) / 100
        assert abs(actual - target) <= 0.1
    assert "direct" not in prior


# ── connector CAP + GAP ──────────────────────────────────────────────────────
def test_all_connectors_no_history():
    assert set(m4_v13_available_connectors([])) == set(M4V13_CONNECTORS)


def test_cap():
    prior = ["Got it — foo", "Right — bar", "Makes sense — baz", "I see — x", "Got it — y"]
    assert M4V13_CONNECTOR_CAP == 2
    assert "Got it —" not in m4_v13_available_connectors(prior)


def test_gap():
    avail = m4_v13_available_connectors(["Got it — a", "Makes sense — b", "Right — c"])
    assert "Right —" not in avail
    assert "Got it —" not in avail
    assert "Makes sense —" not in avail
    assert "So" in avail


def test_short_nod_counts_toward_root():
    prior = ["Got it.", "So that was the whole team.", "Hmm — right.", "Got it."]
    assert "Got it —" not in m4_v13_available_connectors(prior)


def test_direct_when_exhausted():
    state = empty_m4_v13_ack_state()
    state["acksSpoken"] = [x for c in M4V13_CONNECTORS for x in (f"{c} a", f"{c} b")]
    d = plan_m4_v13_ack(
        {
            "answer": "I owned the checkout redesign and moved it to Temporal.",
            "stageId": "employment0",
            "state": state,
            "sessionId": "s",
        }
    )
    assert d["availableConnectors"] == []
    assert d["preferredAckShape"] == "direct"


# ── short nod rotation ───────────────────────────────────────────────────────
def test_nod_starts_first():
    assert next_m4_v13_short_nod_phrase([]) == M4V13_SHORT_NOD_PHRASES[0]


def test_nod_never_repeats():
    for last in M4V13_SHORT_NOD_PHRASES:
        assert next_m4_v13_short_nod_phrase([last]) != last
    assert next_m4_v13_short_nod_phrase(list(M4V13_SHORT_NOD_PHRASES)) != M4V13_SHORT_NOD_PHRASES[-1]


def test_nod_handed_over():
    state = empty_m4_v13_ack_state()
    state["turnCount"] = 1
    state["shapes"] = ["connector"]
    state["shortNodsSpoken"] = ["Understood."]
    d = plan_m4_v13_ack(
        {
            "answer": "We shipped it in March after two rounds of load testing.",
            "stageId": "employment0",
            "state": state,
            "sessionId": "s",
        }
    )
    assert d["preferredAckShape"] == "short_nod"
    assert d["preferredShortNodPhrase"] == "Right."


# ── validate_m4_v13_ack ──────────────────────────────────────────────────────
def test_validate_skip():
    assert validate_m4_v13_ack("Got it — foo", "skip", ["Got it —"], "Right.", None) == ""


def test_validate_short_nod():
    assert validate_m4_v13_ack("some other text", "short_nod", ["Got it —"], "Understood.", None) == "Understood."


def test_validate_opening():
    assert (
        validate_m4_v13_ack("Got it — Toronto.", "connector", ["Got it —"], None, "Got it — thanks for confirming.")
        == "Got it — thanks for confirming."
    )


def test_validate_splices_connector():
    assert validate_m4_v13_ack("So — foo bar baz", "connector", ["Got it —"], None, None) == "Got it — foo bar baz"


def test_validate_keeps_allowed():
    ack = "Right — search rebuilt around broader talent pools."
    assert validate_m4_v13_ack(ack, "connector", ["Got it —", "Right —"], None, None) == ack


def test_validate_empty_falls_back_to_nod():
    assert validate_m4_v13_ack("", "connector", ["Got it —"], "Right.", None) == "Right."
    assert validate_m4_v13_ack("   ", "bridge", [], None, None) == M4V13_SHORT_NOD_PHRASES[0]


def test_validate_passes_bridge_direct():
    a = "Six engineers on search — that's the whole team?"
    assert validate_m4_v13_ack(a, "bridge", [], None, None) == a
    b = "You owned the visualization layer end-to-end."
    assert validate_m4_v13_ack(b, "direct", [], None, None) == b


# ── turn state derivation ────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "ev,expected",
    [
        ({"nextQuestionCategory": "no", "responseIfNo": "Of course, take your time."}, "wait"),
        ({"nextQuestionCategory": "no", "responseIfNo": "Please respond in English."}, "meta"),
        ({"nextQuestionCategory": "no", "responseIfNo": "Let's keep to your work history."}, "protected"),
        ({"nextQuestionCategory": "yes", "isWait": True, "classification": "specific"}, "wait"),
        ({"nextQuestionCategory": "yes", "isWait": False, "classification": "specific"}, "specific"),
        ({"nextQuestionCategory": "yes", "isWait": False, "classification": "tooGeneric"}, "nonSpecific"),
        ({}, "nonSpecific"),
    ],
)
def test_turn_state(ev, expected):
    assert derive_m4_v13_turn_state(ev) == expected


# ── post_process_m4_v13_ack ──────────────────────────────────────────────────
def test_post_answer_plus_wait_skips():
    r = post_process_m4_v13_ack(
        {
            "directives": directives(),
            "evaluation": {"nextQuestionCategory": "yes", "isWait": True, "classification": "specific"},
            "rawAck": "Got it — middleware with retries and DLQ routing.",
        }
    )
    assert r["turnState"] == "wait"
    assert r["shape"] == "skip"
    assert r["ack"] == ""


def test_post_meta_and_protected_skip():
    for response_if_no in ["Please respond in English.", "Let's keep to your work."]:
        r = post_process_m4_v13_ack(
            {
                "directives": directives(preferredAckShape="short_nod"),
                "evaluation": {"nextQuestionCategory": "no", "responseIfNo": response_if_no, "classification": "specific"},
                "rawAck": "Right.",
            }
        )
        assert r["shape"] == "skip"
        assert r["ack"] == ""


def test_post_trusts_opening_heuristic():
    r = post_process_m4_v13_ack(
        {
            "directives": directives(
                preferredOpeningVariant="Understood — thanks for that.", availableConnectors=list(M4V13_CONNECTORS)
            ),
            # The model mis-tagged the city as a protected topic.
            "evaluation": {"nextQuestionCategory": "no", "responseIfNo": "Let us move on.", "classification": "specific"},
            "rawAck": "Got it — Toronto, Canada.",
        }
    )
    assert r["shape"] == "connector"
    assert r["ack"] == "Understood — thanks for that."
    assert r["corrected"] is True


def test_post_unusable_output():
    r = post_process_m4_v13_ack(
        {
            "directives": directives(),
            "evaluation": {"nextQuestionCategory": "yes", "classification": "unclear"},
            "rawAck": None,
        }
    )
    assert r == {"shape": "skip", "ack": "", "turnState": "nonSpecific", "corrected": False}


def test_post_complied():
    r = post_process_m4_v13_ack(
        {
            "directives": directives(),
            "evaluation": {"nextQuestionCategory": "yes", "classification": "specific"},
            "rawAck": "Got it — IIM through March, Accenture from May.",
        }
    )
    assert r["corrected"] is False
    assert r["ack"] == "Got it — IIM through March, Accenture from May."


# ── record + promote bookkeeping ─────────────────────────────────────────────
def test_record_then_promote():
    state = empty_m4_v13_ack_state()
    record_m4_v13_ack_turn(state, {"shape": "skip", "ack": ""})
    assert state["turnCount"] == 1
    assert state["shapes"] == ["skip"]
    assert state["acksSpoken"] == []
    assert promote_m4_v13_ack_record(state, {"shape": "short_nod", "ack": "Right."}) is True
    assert state["turnCount"] == 1
    assert state["shapes"] == ["short_nod"]
    assert state["acksSpoken"] == ["Right."]
    assert state["shortNodsSpoken"] == ["Right."]


def test_refuses_promote_non_skip():
    state = empty_m4_v13_ack_state()
    record_m4_v13_ack_turn(state, {"shape": "connector", "ack": "Got it — x"})
    assert promote_m4_v13_ack_record(state, {"shape": "bridge", "ack": "y?"}) is False
    assert state["shapes"] == ["connector"]
    assert state["acksSpoken"] == ["Got it — x"]
    assert promote_m4_v13_ack_record(empty_m4_v13_ack_state(), {"shape": "bridge", "ack": "y?"}) is False


# ── payload + output contract ────────────────────────────────────────────────
def test_payload_keys_in_order():
    payload = {
        "currentQuestion": "Where are you joining us from today?",
        "currentAnswer": "I'm in Toronto, Canada.",
        "targetClaim": "",
        "evidenceObjective": "",
        "minimumSufficientEvidence": "",
        "activeStageId": "opening",
        "depthRemaining": 0,
        "nextPrimaryQuestion": "Walk me through your time at Acme.",
        "preferredAckShape": "connector",
        "availableConnectors": list(M4V13_CONNECTORS),
        "preferredShortNodPhrase": None,
        "preferredOpeningVariant": "Got it — thanks for confirming.",
        "consecutiveMetaCount": 0,
        "consecutiveProtectedTopicCount": 0,
        "conversationTail": [{"role": "Buddy", "text": "Hi Alex, thanks for joining."}],
    }
    parsed = json.loads(m4_v13_user_message(payload))
    assert list(parsed.keys()) == list(payload.keys())
    assert parsed["preferredOpeningVariant"] == "Got it — thanks for confirming."


def test_v13_response_validates_through_schema():
    from buddy.services.buddy.brain.types._zod import safe_parse
    from buddy.services.buddy.brain.types.evaluation import FastEvaluationSchema

    v13 = {
        "chosenShape": "connector",
        "ack": "Got it — you owned prioritization, tradeoff framing, and sequencing.",
        "ackReasoning": "Reflected the concrete responsibilities named in the answer.",
        "nextQuestionCategory": "yes",
        "responseIfNo": None,
        "isWait": False,
        "classification": "specific",
        "needsFollowup": False,
        "followupHint": None,
        "confidence": 0.9,
        "reasoning": "Names PRD ownership and tradeoff work — meets the bar.",
    }
    validated = safe_parse(FastEvaluationSchema, adapt_domain_evaluator_payload(v13))
    assert validated["success"] is True
    assert validated["data"]["acknowledgement"] == v13["ack"]
    assert validated["data"]["classification"] == "specific"
    assert "chosenShape" not in validated["data"]
    skipped = safe_parse(FastEvaluationSchema, adapt_domain_evaluator_payload({**v13, "chosenShape": "skip", "ack": ""}))
    assert skipped["success"] and skipped["data"]["acknowledgement"] is None
