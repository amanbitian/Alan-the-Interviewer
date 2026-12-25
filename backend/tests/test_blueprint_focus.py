"""The topic somebody picked on the skill map, in Pre Buddy or for a Learn session is the one that gets asked."""
import random

import pytest

from buddy.services.buddy.blueprint import builder
from buddy.services.buddy.coach import concepts


def _first(concept: str, mode: str, difficulty: str):
    setup = {"mode": "practice", "inputCase": "role", "role": "ai_engineer", "level": "mid", "interviewMode": mode, "difficulty": difficulty,
             "durationMinutes": 15, "topic": "", "sections": [{"section": "skills", "difficulty": difficulty, "choice": None}],
             "focus": [{"concept": concept, "family": "explain", "reason": ""}]}
    plan = builder.build(setup, seed=1)
    stage = plan["stages"][0]
    return stage, builder.from_bank(stage, plan, random.Random(1))


@pytest.mark.parametrize("mode,difficulty", [("learn", "easy"), ("coach", "medium")])
def test_a_picked_topic_never_gives_way_to_another(mode, difficulty):
    for concept in concepts.all_concepts():
        if concepts.is_people(concept):
            continue
        stage, found = _first(concept, mode, difficulty)
        assert stage["payload"]["concept"] == concept
        assert found is None or found["payload"]["concept"] == concept


def test_only_learn_takes_a_checked_question_of_another_level():
    levels = {mode: set() for mode in ("learn", "coach")}
    for mode in levels:
        for concept in concepts.all_concepts():
            if not concepts.is_people(concept) and (found := _first(concept, mode, "easy")[1]):
                levels[mode].add(found["difficulty"])
    assert levels["coach"] == {"easy"}
    assert levels["learn"] > {"easy"}
