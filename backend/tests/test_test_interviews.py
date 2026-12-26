"""The admin page with the interviews of Buddy's own tests: it reads files, for admins only, and only from its own folder."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from buddy import main
from buddy.api import test_interviews as api
from buddy.api.auth import generate_token
from buddy.services.buddy import test_interviews as service

BASE = "/api/admin/buddy/test-interviews"
SAVED = {
    "name": "project", "persona": "strong", "minutesUsed": 9.6, "setup": {"level": "senior", "interviewMode": "coach"},
    "plan": {"title": "AI engineer", "stages": [
        {"id": "s1", "skill": "Search", "question": "Why did you add a cache?", "points": [{"point": "Names the slow part."}, {"point": "Says what got faster."}]}]},
    "turns": [
        {"stage": "s1", "section": "projects", "asked": "Hello. Why did you add a cache?", "answer": "The search was slow.", "said": [1], "reply": "What changed?"},
        {"stage": "s1", "section": "projects", "asked": "What changed?", "answer": "It took 20 ms.", "said": [2, 9], "reply": "Thank you, goodbye."}],
    "report": {"result": {"verdict": "pass", "label": "Pass", "performance": 3.8, "why": ["3.80 is above the mark."]},
               "sections": [{"label": "Projects", "score": 3.8, "items": [{"label": "Depth", "score": 4, "quote": "20 ms", "reason": "Clear.", "asked": True}]}]},
}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "get_properties", lambda: SimpleNamespace(data_dir=tmp_path))
    root = tmp_path / "simulated-interviews"
    for run in ("2026-12-24-a", "2026-12-26-a", "2026-12-25-broken"):
        (root / run).mkdir(parents=True)
    for run in ("2026-12-24-a", "2026-12-26-a"):
        (root / run / "project.json").write_text(json.dumps(SAVED), encoding="utf-8")
    (root / "2026-12-26-a" / "about.txt").write_text("Last night, run 1\n", encoding="utf-8")
    (root / "2026-12-25-broken" / "one.json").write_text("{not json", encoding="utf-8")
    (root / "2026-12-25-broken" / "two.json").write_text(json.dumps({"name": "two", "error": "model is down"}), encoding="utf-8")
    (tmp_path / "secret.json").write_text(json.dumps(SAVED), encoding="utf-8")
    app = FastAPI(exception_handlers=main.app.exception_handlers)
    app.include_router(api.router)
    client = TestClient(app)
    return lambda path="", admin=True: client.get(BASE + path, headers={"Authorization": f"Bearer {generate_token(9, admin=admin)}"})


def test_the_newest_run_is_first_and_broken_ones_are_left_out(world):
    runs = world().json()["data"]
    assert [(run["run"], run["about"], run["date"]) for run in runs] == [
        ("2026-12-26-a", "Last night, run 1", "2026-12-26"), ("2026-12-24-a", "2026-12-24-a", "2026-12-24")]
    one = runs[0]["interviews"][0]
    assert (one["title"], one["candidate"], one["sections"], one["answers"], one["result"], one["score"]) == (
        "AI engineer", "Strong candidate", [service.rules.SECTIONS["projects"]], 2, "Pass", 3.8)


def test_a_conversation_has_every_line_and_its_scores(world):
    one = world("/2026-12-26-a/project").json()["data"]
    assert [(line["buddy"], line["candidate"]) for line in one["lines"]] == [
        ("Hello. Why did you add a cache?", "The search was slow."), ("What changed?", "It took 20 ms.")]
    assert [line["question"] for line in one["lines"]] == ["Why did you add a cache?", None]
    assert [line["shown"] for line in one["lines"]] == [["Names the slow part."], ["Says what got faster."]]
    assert one["goodbye"] == "Thank you, goodbye." and one["scores"][0]["items"][0]["quote"] == "20 ms"


@pytest.mark.parametrize("path", ["/2026-12-26-a/other", "/2026-12-25-broken/two", "/..%2F/secret", "/2026-12-26-a/..%2F..%2Fsecret", "/%2e%2e/secret"])
def test_nothing_else_can_be_read(world, path):
    assert world(path).status_code == 404


def test_only_admins_see_them(world):
    assert world(admin=False).status_code in (401, 403)


def test_no_folder_is_no_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "get_properties", lambda: SimpleNamespace(data_dir=tmp_path / "none"))
    assert service.runs() == []
