"""Port of test/server/unit/services/alan/OrchestratorFeatures.test.ts."""
import pytest

from buddy.services.buddy.brain.orchestrator_features import (
    acknowledgement_contains_recall,
    extract_mentions,
    merge_mentions,
    render_mentions_block,
    strip_legacy_progress_artifacts,
)


class TestExtractMentions:
    def test_tech_vocab_case_insensitive_canonical(self):
        found = extract_mentions("I used react and KAFKA daily, plus node.js on the backend.")
        for t in ["React", "Kafka", "Node.js"]:
            assert t in found

    def test_not_inside_larger_words(self):
        found = extract_mentions("I preached about being sparked awake.")
        assert "React" not in found
        assert "Spark" not in found

    def test_employer_anchors(self):
        found = extract_mentions("At Meridian Systems I owned the deploy pipeline.", ["Meridian Systems", "AlphaWorks"])
        assert "Meridian Systems" in found
        assert "AlphaWorks" not in found

    def test_skips_degenerate_anchors(self):
        assert extract_mentions("I did roleCredibility work on x.", ["x", "behavioral"]) == []

    def test_metric_phrases(self):
        found = extract_mentions("We cut deployment time by 35% and served 12M MAU.")
        assert any("35%" in f for f in found)
        assert "12M MAU" in found

    def test_empty(self):
        assert extract_mentions("") == []
        assert extract_mentions("   ") == []

    def test_dedupes(self):
        found = extract_mentions("React, react and REACT again.")
        assert len([m for m in found if m == "React"]) == 1


class TestMergeMentions:
    def test_appends_and_dedupes(self):
        assert merge_mentions(["React", "Kafka"], ["kafka", "MongoDB"]) == ["React", "Kafka", "MongoDB"]

    def test_null_existing(self):
        assert merge_mentions(None, ["React"]) == ["React"]

    def test_cap_keeps_oldest(self):
        existing = [f"metric {i}%" for i in range(64)]
        merged = merge_mentions(existing, ["React"])
        assert len(merged) == 64
        assert "React" not in merged
        assert merged[0] == "metric 0%"


class TestRenderMentionsBlock:
    def test_categorized(self):
        block = render_mentions_block(["Kafka", "React", "Meridian Systems", "40% latency reduction"])
        assert "Prior mentions:" in block
        assert "Tech: Kafka, React" in block
        assert "Employers: Meridian Systems" in block
        assert "Metrics: 40% latency reduction" in block

    def test_omits_empty_categories(self):
        block = render_mentions_block(["Kafka"])
        assert "Tech: Kafka" in block
        assert "Employers:" not in block
        assert "Metrics:" not in block

    def test_none(self):
        assert render_mentions_block([]) is None
        assert render_mentions_block(None) is None


@pytest.mark.parametrize(
    "ack",
    [
        "You mentioned Kafka earlier — that ties back.",
        "You brought up the checkout redesign in your last answer — that connects.",
        "Circling back to the API work you described.",
        "That connects with the workflow you described earlier.",
    ],
)
def test_recall_detected(ack):
    assert acknowledgement_contains_recall(ack) is True


@pytest.mark.parametrize("ack", ["Understood.", "No problem.", "That sounds like a tough context."])
def test_recall_not_fired(ack):
    assert acknowledgement_contains_recall(ack) is False


def test_recall_null_empty():
    assert acknowledgement_contains_recall(None) is False
    assert acknowledgement_contains_recall("") is False


class TestStripLegacyProgressArtifacts:
    def test_single(self):
        assert strip_legacy_progress_artifacts("Almost done — what did you own at Meridian?") == "what did you own at Meridian?"

    def test_stacked(self):
        assert (
            strip_legacy_progress_artifacts(
                "Almost done — one more — one quick timeline question. Did your education overlap with Brototype?"
            )
            == "Did your education overlap with Brototype?"
        )

    def test_moving_on(self):
        assert (
            strip_legacy_progress_artifacts("Moving on. One more question. What did you personally own day to day?")
            == "What did you personally own day to day?"
        )

    def test_preserves_closing(self):
        closing = "Before we wrap up, is there any final professional context you’d like the team to keep in mind?"
        assert strip_legacy_progress_artifacts(closing) == closing

    def test_preserves_soft(self):
        q = "To place the timeline clearly, did your Brototype role overlap with your time at Thalassery?"
        assert strip_legacy_progress_artifacts(q) == q

    def test_noop(self):
        q = "At Meridian Systems, what did you personally own day to day?"
        assert strip_legacy_progress_artifacts(q) == q

    def test_never_empty(self):
        assert strip_legacy_progress_artifacts("Almost done — one more.") == "Almost done — one more."
