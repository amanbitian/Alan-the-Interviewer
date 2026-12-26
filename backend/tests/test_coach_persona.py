"""Buddy's personality: honest greetings, phrases that don't wear out, and styles that never change the exam."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

import pytest

from buddy import db
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewState
from buddy.services.buddy.blueprint import live, rules, talk_bank
from buddy.services.buddy.coach import concepts, persona, skills
from tests.test_blueprint_interview import blueprint, stage, turn, world  # noqa: F401 - `world` is a fixture

NOW = datetime(2026, 12, 24, 12)
WORDS_BEFORE = 379           # of the live prompt before Buddy had a personality


def event(number, concept, days_ago, score, **more):
    return {"id": str(number), "at": NOW - timedelta(days=days_ago), "kind": "answer", "concept": concept, "family": "explain",
            "level": "medium", "score": score, "hints": 0, "explained": False, "transfer": True, "question": f"skill:{number}",
            "mode": "coach", "quote": "", "missed": ["A point"] if score < 3 else [], "wrong_core": False, "session_id": str(number),
            "replaces": None, **more}


def kept(sid):
    with db.db_session() as s:
        return s.query(BuddyInterviewState).filter_by(session_id=sid).one().followup_per_stage


def change_plan(sid, change):
    with db.db_session() as s:
        row = s.query(BuddyInterviewPlan).filter_by(session_id=sid).one()
        row.plan_json = change(row.plan_json)


# ── honest lines ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("line, sources, fine", [
    ("Last week retries caught you.", ["Retries", "last week"], True),
    ("Last week retries caught you.", ["Retries", "yesterday"], False),
    ("You moved 2 million events a day through Kafka.", ["two million events with kafka"], True),
    ("You moved 3 million events a day.", ["two million events"], False),
    ("How did Kafka hold that?", ["we used a queue"], False),
    ("Kafka did that?", ["we used a queue"], False),
    ("How did that one hold?", [], True),
    ("Asha, how did that go?", ["Ben"], False),
    ("On Monday you said that.", ["you said that"], False),
])
def test_a_line_needs_a_source_for_each_name_number_and_date(line, sources, fine):
    assert persona.checked_line(line, sources) is fine


def test_200_greetings_have_no_line_without_a_source():
    names, seen = list(concepts.all_concepts()), 0
    for number in range(200):
        rng = random.Random(number)
        events = [event(i, rng.choice(names), rng.randint(0, 90), rng.choice((1.5, 2.0, 4.0, 4.5))) for i in range(rng.randint(0, 25))]
        events.sort(key=lambda e: e["at"])
        states = skills.states(events, NOW, role="ai_engineer", level="mid")
        asked = [e["concept"] for e in events] or names
        stages = [stage(n, payload={"concept": rng.choice(asked)}) for n in range(1, 6)]
        found = persona.remarks(states, stages, NOW.date(), number, later=True)
        lines = [line for line in (found["first"], *found["later"].values()) if line]
        assert len(found["later"]) <= persona.LATER_REMARKS
        assert sum("hard part" in line for line in found["later"].values()) <= 1       # never the same wording twice
        about = []
        for line in lines:
            # Everything it says comes from one concept that is really in the events, with the day of its last mistake.
            fits = [c for c in {e["concept"] for e in events} if persona.spoken_label(concepts.label(c)).lower() in line.lower()]
            whens = {persona.when_text(m["at"], NOW.date()) for c in fits for m in states[c]["mistakes"]}
            assert fits and persona.checked_line(line, [*map(concepts.label, fits), *whens]), line
            about.append(max(fits, key=lambda c: len(concepts.label(c))))
        assert len(about) == len(set(about))       # never the same failure twice
        seen += bool(found["first"])
        text = persona.greeting(number, setup={"mode": "practice"}, back=bool(events), remark=found["first"])["text"]
        assert "Buddy" in text and "?" not in text.replace("Back for more?", "")
        assert persona.checked_line(text, [found["first"]]), text
    assert seen > 100


def test_no_opening_is_repeated_in_ten_sessions():
    recent, texts, hellos, byes = {}, [], [], []
    for number in range(31):
        hello = persona.greeting(number, setup={}, recent=recent, back=number > 0)
        for moment, phrase in hello["used"].items():
            recent.setdefault(moment, []).append(phrase)
        texts.append(hello["text"])
        hellos.append(hello["used"]["hello"])
        byes.append(persona.closing(number, byes))
    assert all(len(set(texts[i:i + 10])) == 10 for i in range(22))
    assert len(set(hellos)) == len(set(byes)) == 31      # none of the last 30


def test_transitions_do_not_repeat_and_do_not_judge():
    used = []
    for number in range(31):
        used.append(persona.transition(number, used))
    assert len(set(used)) == 31
    everything = " ".join((*persona.TRANSITIONS, *persona.NEW_TOPIC)).lower()
    assert not any(word in everything for word in ("great", "excellent", "perfect", "well done", "?"))
    assert len(persona.transition(1, small_talk=False).split()) <= 2


def test_keep_it_short_and_real_mode_have_no_small_talk_about_the_past():
    assert persona.greeting(1, setup={}, remark="Last week retries caught you.", small_talk=False)["text"] == "Hi, I'm Buddy."
    assert persona.NO_HELP in persona.greeting(1, setup={"interviewMode": "real"})["text"]


def test_memory_of_a_real_person_is_used_and_phrases_are_kept(world):  # noqa: F811
    from buddy.services.buddy.coach import store

    room = world.start(blueprint(stage(1, payload={"concept": "caching"}), stage(2), interviewMode="coach"))
    with db.db_session() as s:
        plan = s.query(BuddyInterviewPlan).filter_by(session_id=room.sid).one().plan_json
        state = s.query(BuddyInterviewState).filter_by(session_id=room.sid).one()
        state.followup_per_stage = {}
    before = len(store.notes(601, "phrase"))
    store.add_event(601, key="old", kind="answer", concept="caching", family="explain", level="medium", score=1.5,
                    missed=["entries expire"], at=live.utc_now() - timedelta(days=8), question="skill:old", mode="coach")
    text = live.opening(plan, room.sid)
    assert "aching" in text and "ast week" in text and text.endswith("how does your cache stay fresh?")
    assert live.opening(plan, room.sid) == text                         # the same words when the start is repeated
    assert len(store.notes(601, "phrase")) == before + 2                # hello and how, written down once
    for setup in ({"interviewMode": "real"}, {"noMemory": True}):
        assert not persona.recall(601, room.sid, {**plan["setup"], **setup}, plan["stages"], live.utc_now())["first"]
    world.monkeypatch.setattr(store, "events", lambda _: 1 / 0)
    lost = persona.recall(601, room.sid, plan["setup"], plan["stages"], live.utc_now())
    assert lost["lost"] and not lost["first"]


# ── styles ───────────────────────────────────────────────────────────────────
def test_the_live_prompt_stays_short():
    """26 December 2026: 603 and 754 words were equally fast (0.94 to 0.97 s and 0.95 s for a reply), because the model server reads this part
    only once. Measure again before you raise it."""
    for style in persona.STYLES:
        system, user = live.messages(blueprint(stage(1)), stage(1), [], [{"role": "you", "text": "Hi"}], None, None, style=style)
        assert len(system.split()) - WORDS_BEFORE <= 375 and system.startswith(live._SYSTEM)
        assert "Known mistakes" not in user and "Earlier today" not in user


def test_the_company_decides_only_in_real_mode():
    assert persona.style_for({"interviewMode": "real", "company": "amazon", "interviewerStyle": "mentor"}) == "manager"
    assert persona.style_for({"interviewMode": "real", "interviewerStyle": "mentor"}, "sceptic") == "senior"
    assert persona.style_for({"interviewMode": "coach", "company": "amazon", "interviewerStyle": "mentor"}) == "mentor"
    assert persona.style_for({"interviewMode": "coach"}, "sceptic") == "sceptic"
    assert set(persona.COMPANY_STYLE) == set(rules.COMPANIES) and set(persona.COMPANY_STYLE.values()) <= set(rules.STYLES)


def test_every_style_asks_about_the_same_points_and_core_points_first():
    moved = 0
    for record in [r for r in talk_bank.every_record("skills") if any(p.get("core") for p in r["points"])]:
        points, everything = record["points"], range(1, len(record["points"]) + 1)
        for budget in (1, 2, 3):
            orders = {style: persona.point_order(style, points, everything, budget) for style in persona.STYLES}
            assert len({frozenset(order[:budget]) for order in orders.values()}) == 1
            for order in orders.values():
                core = [bool(points[n - 1].get("core")) for n in order]
                assert core == sorted(core, reverse=True) and sorted(order) == list(everything)
            moved += len(set(map(tuple, orders.values()))) > 1
    assert moved > 20       # a style does make a difference


@pytest.mark.parametrize("style", rules.STYLES)
def test_core_points_are_asked_in_every_style_also_after_a_challenge(world, style):  # noqa: F811
    points = [{"point": "logs the outcome", "probe": "What do you write down?", "core": False},
              {"point": "tests the rollback", "probe": "How do you go back?", "core": True},
              {"point": "tells customers", "probe": "Who has to hear about it?", "core": True}]
    room = world.start(blueprint(stage(1, points=points), stage(2), interviewerStyle=style, interviewMode="coach"))
    said = [room.say("I press the button and it is live.", turn("challenge", "And when it breaks at night?"))["contentText"]]
    said += [room.say(f"Answer number {n} about the release.", turn("next", "Okay.")) ["contentText"] for n in range(3)]
    assert {"How do you go back?", "Who has to hear about it?"} <= set(said) and "Question 2" in said[-1]
    assert f"Missing: {', '.join(map(str, persona.point_order(style, points, [1, 2, 3], 2)))}." in world.calls[0].user


# ── digging deeper ───────────────────────────────────────────────────────────
def test_a_known_mistake_brings_its_prepared_question(world):  # noqa: F811
    mistake = {"says": "The cache is always right.", "ask": "Then what does a customer see right after a price change?"}
    room = world.start(blueprint(stage(1, payload={"mistakes": [mistake]}), stage(2)))
    asked = room.say("The cache is always right.", {**turn("challenge", "That worries me."), "mistake": 1})
    assert asked["contentText"] == mistake["ask"] and mistake["says"] in world.calls[-1].user


def test_a_surprising_claim_is_followed_once_and_then_the_plan_goes_on(world):  # noqa: F811
    room = world.start(blueprint(stage(1), stage(2)))
    claim = "We served 9 million people from one laptop."
    assert room.say(claim, turn("surprise", "9 million from one laptop? How did that hold?"))["contentText"].startswith("9 million")
    assert room.say("It was mostly static.", turn("surprise", "How did the laptop cope?"))["contentText"] == "What happens to old data in case 1?"
    assert kept(room.sid)["practice_1"]["turns"] == 1                # the surprise took no turn from the points
    room = world.start(blueprint(stage(1), stage(2)))
    assert room.say(claim, turn("surprise", "How did Kafka help?"))["contentText"] == "What happens to old data in case 1?"


def test_links_to_earlier_answers_have_a_source_and_come_twice_at_most(world):  # noqa: F811
    room = world.start(blueprint(*[stage(n, points=[{"point": f"idea {n}", "probe": f"What about case {n}?"}]) for n in range(1, 6)]))
    room.say("At Finly we moved 40 services to Kubernetes.", turn("next", "Right.", [1]))
    assert "Earlier today they said" not in world.calls[0].user
    link = "Earlier you talked about moving 40 services. What did that change here?"
    assert room.say("I use a small store.", turn("follow_up", "Earlier you moved 90 services. What changed?", [], 1))["contentText"] == "What about case 2?"
    assert "- At Finly we moved 40 services to Kubernetes." in world.calls[-1].user
    room.say("Nothing special.", turn("next", "Right.", [1]))
    for _ in range(2):
        assert room.say("I use a small store.", turn("follow_up", link, [], 1))["contentText"] == link
        room.say("Nothing special.", turn("next", "Right.", [1]))
    assert kept(room.sid)["voice"]["links"] == 2
    room.say("I use a small store.", turn("follow_up", "What about the size?", [], 1))
    assert "Earlier today they said" not in world.calls[-1].user


def test_todays_facts_are_short_and_few():
    facts = persona.todays_facts([f"I built service number {n} with Kafka. It was fine. Why do you ask?" for n in range(12)])
    assert len(facts) == persona.MAX_FACTS and facts[-1] == "I built service number 11 with Kafka."


def test_the_next_question_does_not_always_start_with_okay(world):  # noqa: F811
    room = world.start(blueprint(*[stage(n) for n in range(1, 6)]))
    leads = [room.say("Entries expire and a save clears them.", turn("next", "Okay.", [1, 2]))["contentText"].split(" Question")[0] for _ in range(4)]
    assert len(set(leads)) == 4 and leads[0] == "Okay."


def test_what_was_not_heard_was_not_said(world):  # noqa: F811
    room = world.start(blueprint(stage(1), stage(2)))
    with db.db_session() as s:
        plan = s.query(BuddyInterviewPlan).filter_by(session_id=room.sid).one().plan_json
        state = s.query(BuddyInterviewState).filter_by(session_id=room.sid).one()
    _, user = live._input(room.sid, plan, state, "Wait, I know this one.", None, "Hi, I'm Buddy. Question")
    assert "Buddy: Hi, I'm Buddy. Question (interrupted)\nCandidate: Wait" in user
    assert "(interrupted)" not in live._input(room.sid, plan, state, "Wait, I know this one.", None)[1]


# ── easier or harder ─────────────────────────────────────────────────────────
def level_plan(**setup):
    plan = blueprint(*[stage(n) for n in range(1, 5)], reserve=[stage(8, difficulty="hard"), stage(9, difficulty="easy")], **setup)
    return {**plan, "frozen": {"sections": [{"section": "skills", "difficulty": "medium", "minutes": 16}]}}


def test_two_good_answers_bring_one_harder_question(world):  # noqa: F811
    room, good = world.start(level_plan(interviewMode="coach")), turn("next", "Right.", [1, 2])
    order = [room.say("Entries expire and a save clears them.", dict(good))["contentText"].split("Question ")[-1][:1] for _ in range(3)]
    assert order == ["2", "8", "4"]          # the harder one takes the place of question 3
    # The easy one is not used up at the end: the person's own questions come next.
    assert "question for me" in room.say("Entries expire and a save clears them.", dict(good))["contentText"]


def test_two_misses_bring_an_easier_question_but_only_in_coach_mode(world):  # noqa: F811
    for mode, expected in (("coach", ["2", "9"]), ("real", ["2", "3"])):
        room, order = world.start(level_plan(interviewMode=mode)), []
        for _ in range(2):
            said = [room.say(f"Something about other things, part {n}.", turn("follow_up", "", [], 0))["contentText"] for n in range(3)]
            order.append(said[-1].split("Question ")[-1][:1])
        assert order == expected
