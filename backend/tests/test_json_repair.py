"""Sanity checks for buddy.services.buddy.brain.json_repair (port of JsonRepair.ts)."""
from buddy.services.buddy.brain.json_repair import (
    coerce_confidence_deep,
    coerce_stage_type_deep,
    extract_json,
    normalise_enum_values_deep,
    parse_or_repair_evaluator_json,
    parse_or_repair_plan_json,
    repair_evaluator_json,
    repair_truncated_json,
    snake_to_camel_deep,
)


def test_fenced_json_is_extracted():
    raw = '```json\n{"a": 1, "b": [1, 2]}\n```'
    assert extract_json(raw) == '{"a": 1, "b": [1, 2]}'
    assert parse_or_repair_plan_json(raw) == {"value": {"a": 1, "b": [1, 2]}, "repaired": False}


def test_plain_fence_without_language():
    assert parse_or_repair_plan_json('```\n{"x": true}\n```') == {"value": {"x": True}, "repaired": False}


def test_trailing_and_leading_prose():
    raw = 'Sure! Here is the plan:\n{"stages": [{"id": "opening"}]}\nLet me know if you need more.'
    assert parse_or_repair_plan_json(raw) == {"value": {"stages": [{"id": "opening"}]}, "repaired": False}


def test_truncated_object_is_repaired():
    raw = '{"candidateName": "Jo", "stages": [{"stageId": "opening"}, {"stageId": "educ'
    result = parse_or_repair_plan_json(raw)
    assert result is not None and result["repaired"] is True
    assert result["value"] == {"candidateName": "Jo", "stages": [{"stageId": "opening"}]}


def test_truncated_with_trailing_comma():
    assert repair_truncated_json('{"a": [1, 2,') == {"a": [1, 2]}


def test_unrepairable_returns_none():
    assert parse_or_repair_plan_json("no json here at all") is None
    assert repair_truncated_json("") is None


def test_nan_is_rejected_like_json_parse():
    assert parse_or_repair_plan_json('{"a": NaN}') is None


def test_evaluator_valid_json_gets_shape_defaults():
    out = parse_or_repair_evaluator_json('```json\n{"classification": "specific", "toolStatus": {"state": "ruled_out"}}\n```')
    assert out["repaired"] is False
    v = out["value"]
    assert v["confidence"] == 0.5
    assert v["reasoning"] is None
    assert v["needsFollowup"] is False
    assert v["followupHint"] is None and v["acknowledgement"] is None
    assert v["toolStatuses"] == [{"state": "ruled_out"}]
    assert "toolStatus" not in v


def test_evaluator_truncated_inside_string_keeps_partial_text():
    raw = '{"classification": "tooGeneric", "confidence": 0.8, "needsFollowup": true, "reasoning": "The candidate gave'
    out = parse_or_repair_evaluator_json(raw)
    assert out is not None and out["repaired"] is True
    assert out["value"]["classification"] == "tooGeneric"
    assert out["value"]["reasoning"] == "The candidate gave"


def test_evaluator_unknown_classification_rejected():
    assert parse_or_repair_evaluator_json('{"classification": "too_generic"}') is None
    assert repair_evaluator_json('{"classification": "bogus", "x": "y') is None


def test_deep_normalisers():
    data = {"track_scores": {"status": "likely_true", "confidence": 72, "stage_type": "x"}, "stageType": "education"}
    camel = snake_to_camel_deep(data)
    assert camel == {"trackScores": {"status": "likely_true", "confidence": 72, "stageType": "x"}, "stageType": "education"}
    norm = normalise_enum_values_deep(camel)
    assert norm["trackScores"]["status"] == "likelyTrue"
    staged = coerce_stage_type_deep({"stages": [{"stageType": "Opening"}, {"stageType": "employment0"}]})
    assert staged == {"stages": [{"stageType": "openingClosing"}, {"stageType": "substantive"}]}
    assert coerce_confidence_deep({"a": [{"confidence": 72}, {"confidence": 0.4}]}) == {
        "a": [{"confidence": 0.72}, {"confidence": 0.4}]
    }
