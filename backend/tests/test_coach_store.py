"""What Buddy remembers: events of an interview, facts, the profiles and their deletion (plan section 12, data tests)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from buddy import db, privacy
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn, BuddyProfileSnapshot
from buddy.models.buddy.buddy_learner import BuddyCandidateFact, BuddyLearnerEvent, BuddyLearnerNote, BuddyPrepPlan, BuddyProfile, BuddyQuestionCheck
from buddy.models.platform import UserListV4
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import builder, inputs, prepare, rules, sessions, talk_bank
from buddy.services.buddy.coach import facts as fact_list
from buddy.services.buddy.coach import profiles, skills, store
from buddy.timeutil import utc_now

RESUME = ("Asha Rao, backend developer\nBuilt the payment retry service at Finly with Kafka and PostgreSQL.\n"
          "Cut failed payments from 4 percent to 1 percent.\nMoved the billing API to Kubernetes.\nSkills: Python, Kafka, PostgreSQL, Docker.")
LINE = "Built the payment retry service at Finly with Kafka and PostgreSQL."
GOOD = "Every entry expires after five minutes, and a write deletes the entry right away so nobody reads an old price."
POINTS = [{"point": "Entries expire after a set time.", "core": False}, {"point": "A write clears the entry.", "core": True}]


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'coach.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    monkeypatch.setattr(privacy, "_media_root", lambda: tmp_path / "media")
    monkeypatch.setattr(privacy, "_purge_plan_cache", lambda names: 0)
    yield SimpleNamespace(me=profiles.create("Asha")["userId"], other=profiles.create("Ben")["userId"], monkeypatch=monkeypatch)
    engine.dispose()


def question(number=1, concept="caching", family="fix", section="skills", **changes):
    return {"id": f"s{number}", "group": f"g{number}", "part": "", "section": section, "difficulty": "medium", "minutes": 4, "skill": "Caching",
            "mustHave": False, "question": f"Question {number}: how does your cache stay fresh?", "points": POINTS, "examples": {}, "facts": [],
            "notes": "", "maxFollowups": 2, "source": {"type": "bank", "ref": f"skill:cache-{number}"},
            "payload": {"concept": concept, "family": family} if concept else {}, **changes}


def judgement(score=4, answer=GOOD, proved=(1, 2), section="skills", **changes):
    quote = " ".join(answer.split()[:8])
    return {"unclear": [], "points": [{"point": n, "quote": quote, "proved": n in proved} for n in (1, 2)], "wrong": [],
            "items": [{"item": n, "asked": True, "quote": quote, "reason": "You said how.", "score": score} for n in range(1, len(rules.RUBRIC[section]) + 1)],
            "skills": [], "contradictions": [], **changes}


def interview(user_id, stages, answers, marks, *, days_ago=0, status="completed", texts=None, hints=0, **setup):
    """A finished interview as the database has it. Returns its id."""
    sid, done = str(uuid.uuid4()), utc_now() - timedelta(days=days_ago)
    plan = {"blueprint": 1, "title": "Backend", "stages": stages, "reserve": [], "notes": [], "dropped": [], "style": {}, "basis": {},
            "setup": {"durationMinutes": 30, "mode": "practice", "level": "mid", "role": "software_developer", "interviewMode": "coach", **setup},
            "frozen": {"sections": [], "maxHelpCost": 1.5, "hintCost": 0.25, "explanationCost": 0.5}}
    with db.db_session() as s:
        snapshot = BuddyProfileSnapshot(user_id=user_id, source_types=["none"], raw_profile={}, checksum=sid)
        s.add(snapshot)
        s.flush()
        s.add(BuddyInterviewSession(
            id=sid, user_id=user_id, submit_id=0, track_challenge_id=0, profile_snapshot_id=snapshot.id, interview_type="mock_interview",
            status=status, role_applied="Backend", started_at=done - timedelta(minutes=30), completed_at=done, created_at=done - timedelta(minutes=31),
            mock_setup={"kind": "blueprint", "topic": "Backend", "difficulty": "medium", "durationMinutes": 30,
                        "setup": {**plan["setup"], **(texts or {})}},
            mock_feedback={"kind": "blueprint", "judged": {stage["group"]: mark for stage, mark in zip(stages, marks) if mark}}))
        s.add(BuddyInterviewPlan(session_id=sid, plan_json=plan, prompt_version="blueprint-1", generated_at=done))
        s.add(BuddyInterviewState(session_id=sid, stage_idx=0, followup_per_stage={}, denied_targets=[], concerns=[], active_question_text=""))
        number = 0
        for index, answer in enumerate(answers, 1):
            lines = [("interviewer", stages[index - 1]["question"], f"brain_practice_{index}_opening"),
                     *[("interviewer", "Think about time.", f"brain_practice_{index}_hint")] * hints, ("candidate", answer, None)]
            for role, text, prompt in lines:
                number += 1
                s.add(BuddyInterviewTurn(session_id=sid, sequence_num=number, role=role, content_text=text, prompt_id=prompt))
    return sid


def score_again(sid, group, mark):
    with db.db_session() as s:
        row = s.get(BuddyInterviewSession, sid)
        row.mock_feedback = {**row.mock_feedback, "judged": {**row.mock_feedback["judged"], group: mark}}


def count(model, user_id):
    with db.db_session() as s:
        return s.scalar(select(func.count()).select_from(model).where(model.user_id == user_id))


# ── an interview becomes events ──────────────────────────────────────────────
def test_each_scored_question_is_one_event(world):
    sid = interview(world.me, [question(1), question(2, family="choose")], [GOOD, "I would just restart the server every time."],
                    [judgement(4), judgement(2, "I would just restart the server every time.", proved=())], hints=1)
    assert store.record_interview(sid) == 2
    good, weak = sorted(store.events(world.me), key=lambda e: e["question"])
    assert (good["concept"], good["family"], good["level"], good["hints"], good["question"], good["mode"]) == ("caching", "fix", "medium", 1, "skill:cache-1", "coach")
    assert 3.5 <= good["score"] < 4.01 and good["quote"].startswith("Every entry expires") and good["missed"] == [] and good["session_id"] == sid
    assert weak["score"] < 3 and weak["missed"] == ["A write clears the entry.", "Entries expire after a set time."]    # the core point first
    assert not good["transfer"] and not weak["transfer"]       # nothing was practised before


def test_the_same_report_twice_counts_once_and_a_new_score_replaces_the_old_one(world):
    sid = interview(world.me, [question()], [GOOD], [judgement(4)], days_ago=2)
    assert store.record_interview(sid) == 1 and store.record_interview(sid) == 0
    [first] = store.events(world.me)
    score_again(sid, "g1", judgement(2, proved=(1,)))
    assert store.record_interview(sid) == 1 and store.record_interview(sid) == 0
    [new] = store.events(world.me)
    assert new["replaces"] == first["id"] and new["at"] == first["at"] and new["score"] < 3
    assert count(BuddyLearnerEvent, world.me) == 2             # nothing was changed or removed
    score_again(sid, "g1", judgement(2, unclear=[2], proved=()))
    assert store.record_interview(sid) == 1 and store.events(world.me) == []       # it was not heard after all


def test_a_corrected_transcript_uses_the_corrected_words(world):
    wrong = "Every entry expires after nine minutes, and a white deletes the entry."
    sid = interview(world.me, [question()], [wrong], [judgement(4)])
    with db.db_session() as s:
        row = s.get(BuddyInterviewSession, sid)
        row.mock_feedback = {**row.mock_feedback, "corrections": [{"answerId": 2, "questionId": "g1", "before": wrong, "after": GOOD}]}
    store.record_interview(sid)
    assert "five minutes" in store.events(world.me)[0]["quote"]


def test_the_score_of_a_second_look_wins(world):
    sid = interview(world.me, [question()], [GOOD], [judgement(4)])
    with db.db_session() as s:
        row = s.get(BuddyInterviewSession, sid)
        row.mock_feedback = {**row.mock_feedback, "questions": [{"id": "g1", "score": 3.1, "repeats": None, "wrong": []}]}
    store.record_interview(sid)
    assert store.events(world.me)[0]["score"] == 3.1


def test_transfer_is_an_unseen_question_on_a_concept_practised_before(world):
    for days, number in ((9, 1), (5, 1), (1, 2)):
        store.record_interview(interview(world.me, [question(number)], [GOOD], [judgement(4)], days_ago=days))
    assert [e["transfer"] for e in store.events(world.me)] == [False, False, True]
    assert store.seen_refs(world.me) == {"skill:cache-1", "skill:cache-2"}


def test_what_is_not_kept(world):
    stage, mark = question(), judgement(4)
    assert store.record_interview(interview(world.me, [stage], [GOOD], [mark], noMemory=True)) == 0
    assert store.record_interview(interview(world.me, [question(concept=None, skill="Origami")], [GOOD], [mark])) == 0      # not in the map
    assert store.record_interview(interview(world.me, [stage], [GOOD], [None])) == 0                                       # could not be scored
    assert store.record_interview(str(uuid.uuid4())) == 0
    sid = interview(world.me, [stage], [GOOD], [mark])
    profiles.save_settings(world.me, {"memory": False})
    assert store.record_interview(sid) == 0 and store.focus_for(world.me, "software_developer", "mid", 3) == []
    profiles.save_settings(world.me, {"memory": True})
    feature_switches.set_switch(feature_switches.MEMORY, False)
    assert store.record_interview(sid) == 0 and count(BuddyLearnerEvent, world.me) == 0


def test_learn_mode_is_kept_but_is_no_proof(world):
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(5)], interviewMode="learn"))
    [event] = store.events(world.me)
    assert (event["kind"], event["mode"]) == ("learn", "learn") and skills.result_of(event) is None
    assert [f for f in store.facts(world.me) if f["status"] == "shown"] == []


def test_a_broken_memory_never_breaks_the_report(world):
    sid = interview(world.me, [question()], [GOOD], [{"nonsense": True}])
    assert store.record_interview(sid) == 0
    world.monkeypatch.setattr(store, "events", lambda user_id: 1 / 0)
    assert store.focus_for(world.me, "software_developer", "mid", 3) == []


@pytest.mark.parametrize("stage, wanted", [
    (question(concept=None, skill="Kafka", section="projects", payload={"angle": "why"}), ("queues", "choose")),
    (question(concept=None, skill="Attention to detail", section="behaviour"), (None, None)),
    (question(concept=None, skill="Impact", section="behaviour", source={"type": "bank", "ref": "beh:medium-7"}), ("conflict", "story")),
    (question(concept=None, skill="Arrays", section="coding", payload={"problemId": "blind:two-sum"}), ("arrays-hashing", "build")),
    (question(concept=None, skill="Design a chat", section="design", source={"type": "bank", "ref": "design:design-data-3"}), ("shards-copies", "build")),
    (question(concept=None, skill="Engineering incident", section="case_study"), ("failures", "fix")),
    (question(concept=None, skill="Product", section="case_study"), (None, None)),
])
def test_questions_without_a_concept_get_one_only_when_it_fits(stage, wanted):
    assert store._concept_of({"stages": [stage], "section": stage["section"], "question": stage["question"]})[0] == wanted[0]
    if wanted[0]:
        assert store._concept_of({"stages": [stage], "section": stage["section"], "question": stage["question"]})[1] == wanted[1]


def test_an_extra_round_belongs_to_its_first_interview(world):
    first = interview(world.me, [question()], [GOOD], [judgement(4)])
    answer = "I delete the entry from the cache as soon as somebody saves a new price."
    extra = interview(world.me, [question(7, id="x1", group="extra-1")], [answer], [judgement(3, answer)], extraRoundOf=first)
    with db.db_session() as s:
        merged = {"kind": "blueprint", "judged": {"g1": judgement(4), "extra-1": judgement(3, answer)}}
        for sid in (first, extra):
            s.get(BuddyInterviewSession, sid).mock_feedback = merged
    assert store.record_interview(extra) == 2 and store.record_interview(first) == 0
    assert {e["session_id"] for e in store.events(world.me)} == {first}
    store.move_interview(extra, world.other)
    assert store.events(world.me) == [] and len(store.events(world.other)) == 2


def test_a_retired_question_is_left_out_everywhere(world):
    store.record_interview(interview(world.me, [question(1), question(2)], [GOOD, "I clear the entry when somebody writes a new value to it."],
                                     [judgement(4), judgement(4, "I clear the entry when somebody writes a new value to it.")]))
    world.monkeypatch.setattr(talk_bank, "labels", lambda: {"cache-1": {"label": "retired"}})
    assert [e["question"] for e in store.events(world.me)] == ["skill:cache-2"]
    assert store.states(world.me, "software_developer", "mid")["caching"]["questions"] == 1


# ── deleting and moving ──────────────────────────────────────────────────────
def test_deleting_an_interview_takes_its_events_and_its_own_facts(world):
    keep = interview(world.me, [question(1)], [GOOD], [judgement(4)], days_ago=3, texts={"resumeText": RESUME})
    gone = interview(world.me, [question(2, "queues", "build")], ["The queue keeps every message until a worker says that it is done."],
                     [judgement(4, "The queue keeps every message until a worker says that it is done.")], texts={"resumeText": RESUME})
    store.record_interview(keep), store.record_interview(gone)
    assert {"Can find faults in: Caching", "Can build: Queues", LINE} <= {f["text"] for f in store.facts(world.me)}
    with db.db_session() as s:
        privacy._delete_session_rows(s, [gone])
    assert [e["session_id"] for e in store.events(world.me)] == [keep]
    left = {f["text"] for f in store.facts(world.me)}
    assert "Can build: Queues" not in left and {"Can find faults in: Caching", LINE} <= left        # another source still has the line


def test_the_daily_clean_up_takes_events_too(world):
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)], days_ago=40))
    world.monkeypatch.setenv("BUDDY_RETENTION_INTERVIEW_DAYS", "30")
    assert privacy.purge_expired()["interviewsDeleted"] == 1
    assert count(BuddyLearnerEvent, world.me) == count(BuddyCandidateFact, world.me) == 0


def test_a_moved_interview_takes_its_events_and_facts(world):
    store.record_interview(interview(world.me, [question(1)], [GOOD], [judgement(4)], days_ago=5))
    moved = interview(world.me, [question(2)], [GOOD], [judgement(4)], texts={"resumeText": RESUME})
    store.record_interview(moved)
    assert store.events(world.me)[-1]["transfer"]
    assert store.move_interview(moved, world.other) == 1 and store.move_interview(moved, world.other) == 0
    [event] = store.events(world.other)
    assert not event["transfer"]                               # Ben never practised this before
    assert store.states(world.me, "other", "mid")["caching"]["questions"] == store.states(world.other, "other", "mid")["caching"]["questions"] == 1
    assert LINE in {f["text"] for f in store.facts(world.other)} and LINE not in {f["text"] for f in store.facts(world.me)}
    assert store.record_interview(moved) == 0 and len(store.events(world.other)) == 1
    privacy.delete_candidate(world.me)
    assert len(store.events(world.other)) == 1


def test_a_running_interview_or_a_missing_profile_is_not_moved(world):
    running = interview(world.me, [question()], [GOOD], [None], status="in_progress")
    for target in (world.other, 9999):
        with pytest.raises(Exception, match="Finish the interview|no longer exists"):
            store.move_interview(running, target)


def test_a_profile_deleted_while_scoring_runs_gets_nothing(world):
    sid = interview(world.me, [question()], [GOOD], [judgement(4)], status="processing", texts={"resumeText": RESUME})
    real = store._happened

    def deleted_meanwhile(*args):
        found = real(*args)
        profiles.clear(world.me)
        return found

    world.monkeypatch.setattr(store, "_happened", deleted_meanwhile)
    assert store.record_interview(sid) == 0
    assert count(BuddyLearnerEvent, world.me) == count(BuddyCandidateFact, world.me) == 0


def test_a_restart_in_the_middle_changes_nothing(world):
    """Nothing is kept in memory only: after new connections the same events are there, and recording again adds none."""
    sid = interview(world.me, [question()], [GOOD], [judgement(4)])
    store.record_interview(sid)
    before = store.events(world.me)
    db.engine.dispose()
    assert store.events(world.me) == before and store.record_interview(sid) == 0


# ── profiles ─────────────────────────────────────────────────────────────────
def test_a_guest_goes_after_a_day_and_nobody_else_is_touched(world):
    guest = profiles.guest()["userId"]
    assert profiles.guest()["userId"] == guest                 # the same guest until then
    sid = interview(guest, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME})
    store.record_interview(sid)
    store.add_note(guest, "goal", "AI engineer")
    with db.db_session() as s:
        s.add(BuddyPrepPlan(user_id=guest, aim={}, days=[], starts_on=utc_now().date()))
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)]))
    assert profiles.clear_old_guests(utc_now() + timedelta(hours=23)) == 0 and store.events(guest)
    assert profiles.clear_old_guests(utc_now() + timedelta(hours=25)) == 1
    for model in (BuddyProfile, BuddyLearnerEvent, BuddyCandidateFact, BuddyLearnerNote, BuddyPrepPlan, BuddyInterviewSession):
        assert count(model, guest) == 0
    assert len(store.events(world.me)) == 1
    assert profiles.guest()["userId"] > guest                  # a tab still open as the old guest can't become somebody else


def test_an_interview_keeps_the_guest_alive(world):
    guest = profiles.guest()["userId"]
    with db.db_session() as s:
        s.get(BuddyProfile, guest).used_at = utc_now() - timedelta(days=3)
    interview(guest, [question()], [GOOD], [None])
    assert profiles.clear_old_guests() == 0
    with db.db_session() as s:
        for row in s.scalars(select(BuddyInterviewSession)):
            row.created_at = row.started_at = row.completed_at = utc_now() - timedelta(hours=30)
            row.status = "processing"
    assert profiles.clear_old_guests() == 0                    # still being scored
    assert profiles.clear_old_guests(utc_now() + timedelta(hours=20)) == 1


def test_only_people_who_practise_are_in_the_list(world):
    with db.db_session() as s:
        s.add_all([UserListV4(id=700, email="hiring@example.test", full_name="Only Hiring"), UserListV4(id=701, email="practice@alan.local")])
    assert [one["name"] for one in profiles.listing()] == ["Asha", "Ben"]
    interview(701, [question()], [GOOD], [None])
    profiles.guest()
    assert [(one["name"], one["guest"]) for one in profiles.listing()] == [("Asha", False), ("Ben", False), ("You", False), ("Guest", True)]
    assert "Only Hiring" in [one["name"] for one in profiles.listing(700)]     # the person who is signed in always sees themselves
    with pytest.raises(Exception, match="no longer exists"):
        profiles.clear(700)


# ── facts ────────────────────────────────────────────────────────────────────
def test_facts_of_a_resume_keep_their_line(world):
    found = fact_list.from_resume(RESUME)
    assert {(f["kind"], f["text"]) for f in found} >= {("project", LINE), ("number", "Cut failed payments from 4 percent to 1 percent."), ("skill", "Kafka")}
    assert next(f for f in found if f["text"] == "Kafka")["sourceLine"] == LINE and all(f["status"] == "written" for f in found)
    assert fact_list.from_resume("") == fact_list.from_jd("") == []


def test_an_answer_gives_what_was_said_and_what_was_shown(world):
    told = ("I chose the retry design alone. I wanted to try something new. I moved here because my wife was ill. "
            "Then I wrote the worker that sends a payment again when the bank does not answer.")
    stage = question(1, "retries-recovery", "build", "projects", source={"type": "resume", "ref": LINE})
    store.record_interview(interview(world.me, [stage], [told], [judgement(4, told, section="projects")], texts={"resumeText": RESUME}))
    found = {f["text"]: f for f in store.facts(world.me)}
    assert found["I chose the retry design alone."]["status"] == "said" and "I wanted to try something new." not in found
    assert not any("wife" in text for text in found)
    assert any(f["status"] == "shown" and f["kind"] == "skill" for f in found.values())
    # The story is told about the line of the resume, so telling it again makes it one story, told twice.
    assert sorted(f["kind"] for f in store.facts(world.me) if f["text"] == LINE) == ["project", "story"]


def test_a_new_resume_makes_old_lines_old(world):
    for days, text in ((5, RESUME), (1, RESUME.replace(LINE, "Built the search page at Shoply with Elasticsearch and Redis."))):
        store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)], days_ago=days, texts={"resumeText": text}))
    assert LINE not in {f["text"] for f in store.facts(world.me)}
    assert {f["status"] for f in store.facts(world.me, old=True) if f["text"] == LINE} == {"old"}


def test_deleted_and_corrected_facts_stay_that_way(world):
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)], days_ago=2, texts={"resumeText": RESUME}))
    by_text = {f["text"]: f["id"] for f in store.facts(world.me)}
    store.delete_fact(world.me, by_text["Kafka"])
    store.correct_fact(world.me, by_text[LINE], "Built the payment retry service at Finly with RabbitMQ.")
    store.record_interview(interview(world.me, [question(2)], [GOOD], [judgement(4)], texts={"resumeText": RESUME}))
    found = {f["text"]: f["status"] for f in store.facts(world.me)}
    assert "Kafka" not in found and LINE not in found and found["Built the payment retry service at Finly with RabbitMQ."] == "corrected"
    with db.db_session() as s:
        assert not s.scalars(select(BuddyCandidateFact).where(BuddyCandidateFact.text == "Kafka")).all()       # really gone
    with pytest.raises(Exception, match="any more"):
        store.delete_fact(world.other, next(iter(by_text.values())))


def test_i_never_did_that_removes_the_line(world):
    stage = question(1, "queues", "build", "projects", source={"type": "resume", "ref": LINE})
    answer = "Sorry, I never did that. It was another team."
    store.record_interview(interview(world.me, [stage], [answer], [judgement(1, answer, proved=(), section="projects")], texts={"resumeText": RESUME}))
    assert LINE not in {f["sourceLine"] for f in store.facts(world.me)}
    assert "Cut failed payments from 4 percent to 1 percent." in {f["text"] for f in store.facts(world.me)}


def test_a_sentence_needs_a_source_for_every_name_and_number():
    known = [*fact_list.from_resume(RESUME), *fact_list.from_jd("Data scientist at a phone company. You will build churn models with Spark.")]
    good = ["Your resume says the retry service uses Kafka. What happens when the same message arrives twice?",
            "Suppose your cache gets ten times more traffic. What breaks first?", "You cut failed payments to 1 percent. How did you measure that?",
            "This job uses Spark. How would you decide what counts as a lost customer?"]
    bad = ["For the churn model you built at Netflix, what broke first?", "You cut failed payments by 90 percent.", "Suppose Netflix calls you. What now?",
           "Tell me about the churn model you built.", "Your resume says you led 10 people."]
    assert [line for line in good if not fact_list.grounded(line, known)] == []
    assert [line for line in bad if fact_list.grounded(line, known)] == []
    assert not fact_list.grounded("Tell me about the model you built.", []) and fact_list.grounded("Suppose your model gets slow. What now?", [])


# ── notes and practice ───────────────────────────────────────────────────────
def test_notes(world):
    note = store.add_note(world.me, "goal", "AI engineer", {"role": "ai_engineer"})
    assert [(n["id"], n["data"]) for n in store.notes(world.me, "goal")] == [(note, {"role": "ai_engineer"})]
    assert not store.delete_note(world.other, note) and store.delete_note(world.me, note) and store.notes(world.me, "goal") == []


def test_solved_problems_and_lessons_become_events(world):
    at = "2026-12-20T10:00:00.000Z"
    items = [{"id": "arrays-1", "status": "solved", "firstSolvedAt": at, "updatedAt": at},
             {"id": "sql-joins-1", "status": "solved", "firstSolvedAt": at, "updatedAt": at, "hints": 0, "solutionOpened": False},
             {"id": "graphs-2", "status": "solved", "updatedAt": at, "hints": 0, "solutionOpened": True},
             {"id": "design-data-2", "status": "solved", "updatedAt": at}, {"id": "trees-1", "status": "attempted", "updatedAt": at}]
    assert store.save_progress(world.me, items) == 5
    found = {e["concept"]: e for e in store.events(world.me)}
    assert set(found) == {"arrays-hashing", "sql-joins", "graphs", "shards-copies"}
    two_sum = found["arrays-hashing"]
    assert (two_sum["score"], two_sum["level"], two_sum["question"], two_sum["family"]) == (3.5, "easy", "blind:two-sum", "build")
    assert two_sum["at"] == datetime(2026, 12, 20, 10) and found["sql-joins"]["score"] == 4.0
    assert skills.result_of(found["graphs"]) is None and found["shards-copies"]["kind"] == "lesson"
    assert store.read_lesson(world.me, "llm-rag", 6) and not store.read_lesson(world.me, "llm-rag", 6) and not store.read_lesson(world.me, "dp", 0.5)
    assert {"grounding", "shards-copies"} <= store.said_concepts(world.me)


def test_every_coding_question_has_a_level():
    from buddy.services.buddy.coach import concepts

    levels = store._coding_levels()
    assert len(levels) > 400 and set(levels.values()) == {"easy", "medium", "hard"}
    assert all(concepts.of_page(store._topic(name)) for name in levels)


def test_recording_uses_what_was_just_scored(world):
    """The lead passes the plan and record along, so code is not run a second time."""
    sid = interview(world.me, [question()], [GOOD], [judgement(4)])
    happened = sessions.record_of(sid)
    world.monkeypatch.setattr(sessions, "record_of", lambda _: 1 / 0)
    assert store.record_interview(sid, happened) == 1


def test_the_map_counts_the_days_of_this_computer(world):
    """An answer half an hour after midnight belongs to the new day, although UTC may still be on the day before."""
    from datetime import datetime, timezone

    midnight = datetime(2026, 12, 25, 0, 30)
    stored = midnight.astimezone(timezone.utc).replace(tzinfo=None)
    store.add_event(9001, key="late", kind="answer", concept="caching", family="fix", level="medium", mode="coach", score=1.0,
                    question="skill:late", at=stored)
    found = store.states(9001, "ai_engineer", "mid", stored)["caching"]
    assert found["missed"].isoformat() == "2026-12-25"


# ── what the next interview may use of the resume ────────────────────────────
def _next(world, asked=(), **setup):
    return prepare.without_denied(world.me, {"resumeText": RESUME, **setup}, list(asked))


def test_a_denied_line_is_not_in_the_next_interview(world):
    stage = question(1, "queues", "build", "projects", source={"type": "resume", "ref": LINE})
    answer = "Sorry, I never did that. It was another team."
    store.record_interview(interview(world.me, [stage], [answer], [judgement(1, answer, proved=(), section="projects")], texts={"resumeText": RESUME}))
    setup, doubtful = _next(world)
    assert "Finly" not in setup["resumeText"] and "Moved the billing API" in setup["resumeText"] and doubtful == []
    broken = RESUME.replace("Finly with", "Finly\nwith")              # a PDF cuts lines anywhere
    assert "Finly" not in _next(world, resumeText=broken)[0]["resumeText"]
    assert "Finly" in _next(world, noMemory=True)[0]["resumeText"]
    plan = builder.build({"inputCase": "resume", "role": "software_developer", "level": "mid", "durationMinutes": 30, "mode": "practice", **setup}, seed=1)
    assert "Finly" not in str(plan)


def test_a_deleted_skill_and_a_corrected_line_are_used_as_the_person_said(world):
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME}))
    by_text = {f["text"]: f["id"] for f in store.facts(world.me)}
    store.delete_fact(world.me, by_text["Docker"])
    store.correct_fact(world.me, by_text[LINE], "Built the payment retry service at Finly with RabbitMQ.")
    resume = _next(world)[0]["resumeText"]
    assert "Docker" not in resume and LINE not in resume and "PostgreSQL" in resume
    assert "Built the payment retry service at Finly with RabbitMQ." in inputs.usable_lines(resume)


def test_a_line_that_did_not_fit_is_asked_once_without_blame(world):
    with db.db_session() as s:
        s.add(BuddyCandidateFact(id=str(uuid.uuid4()), user_id=world.me, kind="project", text=LINE, source="resume", source_line=LINE, status="disputed"))
    setup, doubtful = _next(world)
    assert doubtful == [LINE] and LINE in setup["resumeText"]
    stage = {**question(section="projects", source={"type": "resume", "ref": LINE}, payload={"kind": "project", "angle": "why"}), "question": ""}
    builder.ask_neutrally(stage, {"setup": {}, "stages": [stage], "reserve": []}, __import__("random").Random(1))
    assert "Finly" in stage["question"] and stage["question"].endswith(builder.NOT_CLEAR) and stage["points"]
    setup, doubtful = _next(world, asked=[stage["question"]])
    assert doubtful == [] and LINE not in setup["resumeText"]


def test_new_topics_and_other_right_ways_are_kept_for_the_admin_page(world):
    known, new = question(1), question(2, concept=None, skill="Quantum networks", source={"type": "topic", "ref": "Quantum networks"})
    sid = interview(world.me, [known, new], [GOOD, GOOD], [judgement(5, proved=(1,)), judgement(4)])
    row = {"section": "skills", "score": 4.0, "repeats": None}
    with db.db_session() as s:
        saved = s.get(BuddyInterviewSession, sid)
        saved.mock_feedback = {**saved.mock_feedback, "questions": [
            {**row, "id": "g1", "concept": "caching", "ref": "skill:cache-1", "missingCore": [POINTS[1]["point"]]},
            {**row, "id": "g2", "concept": None, "ref": "", "skill": "Quantum networks", "question": new["question"], "missingCore": []}]}
    store.record_interview(sid)
    store.record_interview(sid)                                        # a second time changes nothing
    with db.db_session() as s:
        found = {(row.kind, row.question, row.note) for row in s.scalars(select(BuddyQuestionCheck))}
        assert len(s.scalars(select(BuddyQuestionCheck)).all()) == len(found)
    assert ("new_topic", "Quantum networks", new["question"]) in found
    assert ("other_way", "skill:cache-1", "A write clears the entry.") in found
