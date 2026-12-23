"""The vocabulary hint for speech recognition (BUDDY_WHISPER_VOCABULARY).

Names are pulled from the interview plan and handed to Whisper as `hotwords`.
No model is used here: the extractor is pure text, and the recogniser is a
stand-in that records what it was called with.
"""
from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.services.buddy import speech_vocabulary  # noqa: E402
from buddy.services.buddy.speech_vocabulary import MAX_CHARS, MAX_TERMS, extract_terms, vocabulary_hint  # noqa: E402

GENERAL_PLAN = {
    "candidateName": "Priya Raman",
    "role": "Senior Backend Engineer",
    "promptShape": "v10",
    "closingMessage": "Thanks so much, Priya, I really appreciate you walking me through your background today.",
    "stages": [
        {
            "stageId": "opening",
            "stageType": "openingClosing",
            "primaryQuestion": "Hi Priya, thanks for joining today. To start, could you confirm the city you live in?",
            "targetClaim": None,
            "branches": {},
        },
        {
            "stageId": "employment0",
            "stageLabel": "Employment - Razorpay",
            "stageType": "substantive",
            "primaryQuestion": (
                "At Razorpay, you were the tech lead for the settlements service, processing ~4M settlements/day. "
                "Could you tell me about your role there?"
            ),
            "targetClaim": (
                "Razorpay - Senior Software Engineer, Payments Core, 2021-07-present; tech lead for the settlements "
                "service (Go, PostgreSQL, Kafka) processing ~4M settlements/day. Designed an idempotent ledger-posting "
                "API. Introduced OpenTelemetry tracing and SLO-based alerting, e.g. p99 latency on Node.js workers."
            ),
            "branches": {
                "ifOwnershipUnclear": "Which part of the migration did you personally design or build?",
                "ifMetricUnverified": "How did you measure the 4M daily settlements, and what was the starting number?",
            },
        },
    ],
}


def test_names_are_pulled_from_the_plan_and_ordinary_words_are_left_out():
    terms = extract_terms(GENERAL_PLAN)
    for expected in ("Razorpay", "Go", "PostgreSQL", "Kafka", "OpenTelemetry", "SLO", "API", "p99", "Node.js"):
        assert expected in terms, (expected, terms)
    lowered = {t.lower() for t in terms}
    # Sentence openers, job-title words, the candidate's own name, identifiers, plain numbers.
    for unwanted in (
        "could", "which", "how", "hi", "at", "to", "designed", "introduced", "thanks",
        "senior", "software", "engineer", "backend", "priya", "raman",
        "employment0", "openingclosing", "substantive", "v10", "e.g", "4m",
    ):
        assert unwanted not in lowered, (unwanted, terms)
    assert len(terms) == len(lowered)  # no word twice, whatever its capitals


def test_technical_spellings_come_before_capitalised_words_and_tool_fields_before_both():
    plan = {
        "stages": [
            {
                "primaryQuestion": "You moved reporting from Tableau to Apache Superset, and from MySQL to gRPC feeds?",
                "toolSlots": [{"jobTool": "Apache Superset", "role": "primary"}, {"jobTool": "Power BI", "role": "secondary"}],
            }
        ],
        "languages": ["python", "C++"],
    }
    terms = extract_terms(plan)
    # Tool fields are taken whole, as written, and lead the list.
    assert terms[:4] == ["Apache Superset", "Power BI", "python", "C++"], terms
    assert terms.index("MySQL") < terms.index("Tableau") and terms.index("gRPC") < terms.index("Tableau"), terms
    assert "primary" not in terms and "secondary" not in terms


def test_a_capitalised_word_needs_one_mid_sentence_use():
    plan = {"stages": [{"primaryQuestion": "Kafka first. Then tell me why you chose Kafka over Pulsar. Designed how?"}]}
    assert extract_terms(plan) == ["Kafka", "Pulsar"]
    # Only ever at the start of a sentence: indistinguishable from an ordinary word.
    assert extract_terms({"stages": [{"primaryQuestion": "Kafka first. Designed how?"}]}) == []


def test_the_hint_is_capped_in_terms_and_in_characters():
    # Short names: the count runs out first.
    many = {"stages": [{"primaryQuestion": "We used " + ", ".join(f"T{i}X" for i in range(200)) + "."}]}
    terms = extract_terms(many)
    assert len(terms) == MAX_TERMS and terms[:3] == ["T0X", "T1X", "T2X"]
    hint = vocabulary_hint(many)
    assert hint == ", ".join(terms) and len(hint) <= MAX_CHARS
    assert extract_terms(many, limit=3) == ["T0X", "T1X", "T2X"]
    # Long names: the characters run out first.
    long_names = {"stages": [{"primaryQuestion": "We used " + ", ".join(f"Tool{i}{'x' * 40}Y" for i in range(30)) + "."}]}
    long_terms = extract_terms(long_names)
    assert 0 < len(long_terms) < MAX_TERMS and len(vocabulary_hint(long_names)) <= MAX_CHARS
    assert len(vocabulary_hint(long_names)) > MAX_CHARS - 60  # and the room is used, not wasted


def test_the_technical_track_plan_gives_its_languages():
    plan = {
        "track": "technical_interview",
        "candidateName": "Priya",
        "targetLevel": "L4",
        "format": "coding_with_warmup",
        "languages": ["python", "javascript"],
        "planModel": "qwen2.5:7b-instruct",
        "sections": [{"sectionId": "warmup_1", "type": "warmup", "problemId": "valid_brackets", "problemTitle": "Balanced brackets"}],
    }
    assert extract_terms(plan) == ["python", "javascript"]  # no ids, no model name, no level


@pytest.mark.parametrize("plan", [None, {}, [], "text", 7, {"stages": []}, {"stages": [{"primaryQuestion": "tell me more."}]}])
def test_nothing_to_say_is_no_hint(plan):
    assert extract_terms(plan) == [] and vocabulary_hint(plan) is None


# ── the setting ──────────────────────────────────────────────────────────────


def _props(on: bool):
    class _Speech:
        whisper_vocabulary = on

    class _Props:
        speech = _Speech()

    return _Props()


def test_off_by_default_and_then_the_plan_is_not_even_read(monkeypatch):
    from buddy.config import SpeechConfig

    monkeypatch.delenv("BUDDY_WHISPER_VOCABULARY", raising=False)
    assert SpeechConfig().whisper_vocabulary is False
    monkeypatch.setenv("BUDDY_WHISPER_VOCABULARY", "true")
    assert SpeechConfig().whisper_vocabulary is True

    read = []
    monkeypatch.setattr(speech_vocabulary, "_load_plan", lambda sid: read.append(sid) or GENERAL_PLAN)
    monkeypatch.setattr(speech_vocabulary, "get_properties", lambda: _props(False))
    assert speech_vocabulary.vocabulary_for_session("s1") is None and read == []


def test_on_it_returns_the_plans_names_and_never_raises(monkeypatch):
    monkeypatch.setattr(speech_vocabulary, "get_properties", lambda: _props(True))
    monkeypatch.setattr(speech_vocabulary, "_load_plan", lambda sid: GENERAL_PLAN)
    hint = speech_vocabulary.vocabulary_for_session("s1")
    assert hint == vocabulary_hint(GENERAL_PLAN) and "Razorpay" in hint
    assert speech_vocabulary.vocabulary_for_session(None) is None
    assert speech_vocabulary.vocabulary_for_session("") is None

    monkeypatch.setattr(speech_vocabulary, "_load_plan", lambda sid: None)  # no plan row
    assert speech_vocabulary.vocabulary_for_session("s1") is None

    def boom(_sid):
        raise RuntimeError("db down")

    monkeypatch.setattr(speech_vocabulary, "_load_plan", boom)
    assert speech_vocabulary.vocabulary_for_session("s1") is None  # the turn goes on without a hint
    # The script's helper ignores the setting; it exists to try the hint before switching it on.
    monkeypatch.setattr(speech_vocabulary, "get_properties", lambda: _props(False))
    monkeypatch.setattr(speech_vocabulary, "_load_plan", lambda sid: GENERAL_PLAN)
    assert speech_vocabulary.session_plan_vocabulary("s1") == hint


# ── the recogniser ───────────────────────────────────────────────────────────


def _wav(seconds: float = 0.5, rate: int = 8000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return out.getvalue()


class _Seg:
    text = " We ran it on Kubernetes. "


class _Model:
    def __init__(self, knows_hotwords: bool = True) -> None:
        self.knows_hotwords = knows_hotwords
        self.calls: list[dict] = []

    def transcribe(self, source, **kw):
        self.calls.append(kw)
        if "hotwords" in kw and not self.knows_hotwords:
            raise TypeError("transcribe() got an unexpected keyword argument 'hotwords'")
        return [_Seg()], None


@pytest.fixture
def stt(monkeypatch):
    pytest.importorskip("numpy")
    pytest.importorskip("av")
    from buddy import config
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    monkeypatch.setenv("BUDDY_STT_PROVIDER", "auto")
    monkeypatch.setattr(SpeechToTextService, "is_whisper_installed", staticmethod(lambda: True))
    config.get_properties.cache_clear()

    def build(model: _Model) -> SpeechToTextService:
        service = SpeechToTextService()
        monkeypatch.setattr(service, "_get_model", lambda: model)
        return service

    yield build
    monkeypatch.undo()
    config.get_properties.cache_clear()


def test_the_hint_reaches_the_model_as_hotwords_only_when_there_is_one(stt):
    model = _Model()
    service = stt(model)
    plain = service.transcribe(_wav(), "audio/wav")
    assert plain["text"] == "We ran it on Kubernetes." and "hotwords" not in model.calls[0]
    for empty in (None, "", "   "):
        service.transcribe(_wav(), "audio/wav", hotwords=empty)
        assert "hotwords" not in model.calls[-1]

    hinted = service.transcribe(_wav(), "audio/wav", hotwords="  Kafka, Kubernetes ")
    assert model.calls[-1]["hotwords"] == "Kafka, Kubernetes"
    # Everything else about the call is the same with and without the hint.
    assert {k: v for k, v in model.calls[-1].items() if k != "hotwords"} == model.calls[0]
    assert set(hinted) == set(plain)  # the result has the same fields either way


def test_a_whisper_too_old_for_hotwords_still_transcribes_the_answer(stt):
    model = _Model(knows_hotwords=False)
    service = stt(model)
    out = service.transcribe(_wav(), "audio/wav", hotwords="Kafka")
    assert out is not None and out["text"] == "We ran it on Kubernetes."
    assert [("hotwords" in call) for call in model.calls] == [True, False]


def test_the_health_status_says_whether_the_hint_is_on(monkeypatch):
    from buddy import config
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    try:
        monkeypatch.delenv("BUDDY_WHISPER_VOCABULARY", raising=False)
        config.get_properties.cache_clear()
        assert SpeechToTextService().status()["vocabularyHint"] is False
        monkeypatch.setenv("BUDDY_WHISPER_VOCABULARY", "true")
        config.get_properties.cache_clear()
        assert SpeechToTextService().status()["vocabularyHint"] is True
    finally:
        monkeypatch.undo()
        config.get_properties.cache_clear()
