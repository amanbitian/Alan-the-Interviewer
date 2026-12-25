"""How Buddy says names (coach/pronounce.py), the names speech recognition expects, and the pure parts of
tools/speech_check.py. No voice and no model."""
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest

from buddy.services.buddy import speech_vocabulary, voice_clone
from buddy.services.buddy.coach import pronounce
from buddy.services.buddy.coach.pronounce import spoken

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("written, said", [
    ("We put FAISS behind nginx.", "We put face behind engine X."),
    ("Postgres, PostgreSQL and MySQL", "post gres, post gres Q L and my S Q L"),
    ("KUBERNETES or kubernetes, with kubectl", "koo ber net eez or koo ber net eez, with cube control"),
    ("CI/CD on GitHub", "C I C D on git hub"),
    ("Kafka's topics", "kaff ka's topics"),
    ("Two APIs, three GPUs", "Two A P I's, three G P U's"),
    ("a RAG-based search", "a rag-based search"),
    ("p95 is 300 ms, p99 is 1,200 ms", "P 95 is 300 ms, P 99 is 1,200 ms"),
])
def test_names_are_said_the_right_way(written, said):
    assert spoken(written, []) == said


@pytest.mark.parametrize("text", [
    "", "How would you test it?", "Take 4 of the 12 servers and 2.5 seconds.",
    "Rapid capital is therapist", "He wiped it with a rag, Lora said.", "step5 and p5", "my_sql_table",
])
def test_everything_else_stays_as_it_is(text):
    assert spoken(text, []) == text


def test_the_persons_own_words_come_first():
    own = [{"write": "SQL", "say": "sequel"}, {"write": "Siobhan", "say": "shi  vawn"}, {"write": "IT", "say": "I T"},
           {"write": "C++", "say": "see plus plus"}]
    assert spoken("Siobhan, SIOBHAN: is SQL or C++ used in IT? Is it?", own) == \
        "shi vawn, shi vawn: is sequel or see plus plus used in I T? Is it?"
    # What was replaced is not replaced again, and a broken list is ignored.
    assert spoken("Buddy", [{"write": "Buddy", "say": "API"}]) == "API"
    for broken in (None, "SQL", [None, 3, {"write": "SQL"}, {"write": " ", "say": "x"}, {"write": "a", "say": 5}]):
        assert spoken("SQL", broken) == "S Q L"


def _person_with_words(words):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession, BuddyProfile

    user_id, session_id = uuid.uuid4().int % 10**9, str(uuid.uuid4())
    with db_session() as s:
        s.add(BuddyProfile(user_id=user_id, name="Test", settings={"words": words}))
        s.add(BuddyInterviewSession(id=session_id, user_id=user_id, track_challenge_id=1, submit_id=1,
                                    profile_snapshot_id=str(uuid.uuid4())))
    return session_id


def test_only_the_voice_gets_the_changed_text(monkeypatch):
    from buddy.services.buddy.tts.impl.clone_text_to_speech_service import CloneTextToSpeechService

    heard = []
    monkeypatch.setattr(voice_clone, "active_profile", lambda: {"id": "p", "name": "V", "engine": "chatterbox"})
    monkeypatch.setattr(voice_clone, "open_stream", lambda _id, text: heard.append(text) or (24000, iter(())))
    monkeypatch.setattr(voice_clone, "synthesize", lambda _id, text: heard.append(text) or (b"", {}))
    voice, question = CloneTextToSpeechService(), "Why Zuri and nginx?"
    voice.open_stream(question)
    voice.synthesize_stream(question)
    assert heard == ["Why Zuri and engine X?"] * 2

    token = pronounce._own.set(())
    try:
        pronounce.use_words_of(_person_with_words([{"write": "Zuri", "say": "zoo ree"}]))
        voice.open_stream(question)
        assert heard[-1] == "Why zoo ree and engine X?"
        pronounce.use_words_of("no-such-interview")
        voice.open_stream(question)
        assert heard[-1] == "Why Zuri and engine X?"
    finally:
        pronounce._own.reset(token)


# ── the names recognition expects ────────────────────────────────────────────
PLAN = {"stages": [{"primaryQuestion": "You ran nginx and kubectl by hand. Kafka came later. What did redis store?"}]}


def test_recognition_expects_technical_names_in_any_spelling(monkeypatch):
    monkeypatch.setattr(speech_vocabulary, "_improved", lambda: False)
    assert "nginx" not in speech_vocabulary.extract_terms(PLAN)        # as before outside improved mode
    monkeypatch.setattr(speech_vocabulary, "_improved", lambda: True)
    assert speech_vocabulary.extract_terms(PLAN) == ["nginx", "kubectl", "Kafka", "Redis"]


def test_the_persons_own_names_lead_the_hint_and_leave_room_for_the_plan(monkeypatch):
    monkeypatch.setattr(speech_vocabulary, "_improved", lambda: True)
    assert speech_vocabulary.vocabulary_hint(PLAN, ["Zuri", "zuri", "Kafka"]) == "Zuri, Kafka, nginx, kubectl, Redis."
    many = speech_vocabulary.vocabulary_hint(PLAN, [f"Name{i:03d}" for i in range(200)])
    assert "nginx" in many and len(many) <= speech_vocabulary.MAX_CHARS + 1
    monkeypatch.setattr(speech_vocabulary, "_load_plan", lambda _sid: PLAN)
    assert speech_vocabulary.session_plan_vocabulary(_person_with_words([{"write": "Zuri", "say": "zoo ree"}])).startswith("Zuri, ")


# ── tools/speech_check.py ────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("speech_check", ROOT / "tools" / "speech_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_thirty_different_sentences_that_match_themselves(check):
    assert len(set(check.SENTENCES)) == 30
    for sentence in check.SENTENCES:
        assert check.mistakes(sentence, sentence.lower().rstrip("."))[0] == 0


@pytest.mark.parametrize("written, heard", [
    ("Recall at 5 was 92 percent on 250 questions.", "recall at five was ninety-two % on two hundred and fifty questions"),
    ("4 million payments with 12 servers", "Four million payments with twelve servers."),
    ("It failed 3 times out of 1000", "It failed three times out of 1,000."),
    ("The SQL checks and the CI/CD pipeline", "the S Q L checks and the C I C D pipeline"),
    ("from 800 to 300 milliseconds", "from eight hundred to 300 ms"),
    ("I use a JWT", "I use a J W T"),
])
def test_another_way_of_writing_is_not_a_mistake(check, written, heard):
    wrong, _, what = check.mistakes(written, heard)
    assert wrong == 0, what


def test_mistakes_are_counted_and_named(check):
    assert check.mistakes("The service runs on Kubernetes", "the service runs on cuban eats") == \
        (2, 5, ["(nothing) -> cuban", "kubernetes -> eats"])
    assert check.mistakes("We ignore it", "We ignore") == (1, 3, ["it -> (nothing)"])
    assert check.mistakes("one two three", "one two")[:2] == (1, 3)
    assert check.mistakes("We handle a thousand and wait", "")[0] == 6


def test_choosing_sentences_and_help(check, capsys):
    assert check.chosen(None) == list(range(1, 31)) and check.chosen("1-3, 12") == [1, 2, 3, 12]
    for bad in ("x", "0", "31", "3-1", "1,,2"):
        with pytest.raises(ValueError):
            check.chosen(bad)
    with pytest.raises(SystemExit) as stop:
        check.main(["--help"])
    assert stop.value.code == 0 and "--recordings" in capsys.readouterr().out
    assert check.main(["--list", "--only", "2"]) == 0 and "nginx" in capsys.readouterr().out
