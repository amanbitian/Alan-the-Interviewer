"""Live question research (buddy.research) and mock-interview recording.

Unit tests run in-process; the end-to-end run uses a throwaway database in a
subprocess, with search, page reading and the model replaced by fakes, so no
test ever touches the internet.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from buddy.research import live
from buddy.research.extract import clean_questions, grounded, question_key
from buddy.research.fetch import FetchRefused, fetch_text, html_to_text, skip_reason
from buddy.research.search import ddgs_search

BACKEND = Path(__file__).resolve().parents[1]


# ── the live window ──────────────────────────────────────────────────────────
def test_offline_by_default_and_requests_refused():
    assert live.is_live() is False
    with pytest.raises(live.OfflineError):
        live.require_live()
    with pytest.raises(live.OfflineError):
        fetch_text("https://example.com/")
    with pytest.raises(live.OfflineError):
        ddgs_search("anything")


def test_window_closes_even_when_the_run_fails():
    with pytest.raises(ValueError):
        with live.live_window():
            assert live.is_live()
            raise ValueError("boom")
    assert live.is_live() is False


def test_kill_switch_blocks_the_window(monkeypatch):
    monkeypatch.setenv("BUDDY_LIVE_RESEARCH", "false")
    with pytest.raises(live.OfflineError):
        with live.live_window():
            pass
    assert live.is_live() is False


def test_one_live_run_at_a_time():
    assert live.try_claim_run() is True
    try:
        assert live.try_claim_run() is False
    finally:
        live.release_run()
    assert live.try_claim_run() is True
    live.release_run()


# ── page reading ─────────────────────────────────────────────────────────────
def test_login_walled_sites_are_skipped():
    assert skip_reason("https://www.glassdoor.co.in/Interview/x") is not None
    assert skip_reason("https://in.linkedin.com/posts/x") is not None
    assert skip_reason("https://leetcode.com/discuss/x") is not None
    assert skip_reason("ftp://example.com/") is not None
    assert skip_reason("https://example.com/blog/google-interview") is None
    assert skip_reason("https://notlinkedin.com/") is None


def test_private_addresses_are_refused_inside_the_window():
    with live.live_window():
        for url in ("http://127.0.0.1:8000/admin", "http://localhost/", "http://169.254.169.254/latest", "http://10.0.0.5/"):
            with pytest.raises(FetchRefused):
                fetch_text(url)


def test_html_to_text_drops_scripts_and_keeps_title():
    title, text = html_to_text(
        "<html><head><title> Google SWE interview </title><script>var x=1</script></head>"
        "<body><nav>menu</nav><h2>Round 1</h2><p>Reverse a linked list.</p></body></html>"
    )
    assert title == "Google SWE interview"
    assert "Reverse a linked list." in text and "var x" not in text and "menu" not in text


# ── extraction ───────────────────────────────────────────────────────────────
PAGE = (
    "My onsite had four rounds. In the coding round they asked me to find the longest substring without "
    "repeating characters. The system design round: design a URL shortener that handles a billion links. "
    "Behavioral: tell me about a time you disagreed with your manager."
)


def test_grounding_rejects_invented_questions():
    assert grounded("Find the longest substring without repeating characters.", PAGE)
    assert not grounded("Implement a red-black tree with deletion and rebalancing.", PAGE)


def test_clean_questions_validates_and_dedupes():
    raw = {"questions": [
        {"question": "Find the longest substring without repeating characters.", "round_type": "coding", "difficulty": "medium"},
        {"question": "find the LONGEST substring without repeating characters", "round_type": "coding"},
        {"question": "Design a URL shortener that handles a billion links.", "round_type": "System Design", "topic": "storage"},
        {"question": "Implement a red-black tree with deletion and rebalancing.", "round_type": "coding"},
        {"question": "short?", "round_type": "coding"},
        {"question": "Tell me about a time you disagreed with your manager.", "round_type": "weird", "difficulty": "brutal"},
    ]}
    out = clean_questions(raw, PAGE)
    assert [q["round_type"] for q in out] == ["coding", "system_design", "other"]
    assert out[2]["difficulty"] == "unknown"
    assert question_key("Find the Longest, substring!") == "find the longest substring"


# ── end to end on a throwaway database ───────────────────────────────────────
E2E = textwrap.dedent(r"""
    import json, sys
    from buddy.db import init_db, db_session
    init_db()
    from buddy.research import service, search, fetch, live
    from buddy.research.search import SearchHit
    from buddy.errors import BadRequestError

    out = {}
    # 1. "Go live" must be explicit.
    try:
        service.start_run("Acme", "Backend Engineer", live_requested=False)
        out["refused"] = False
    except BadRequestError:
        out["refused"] = True

    PAGE = ("Acme backend interview. Coding round: design an LRU cache with get and put in constant time. "
            "Then they asked me to merge overlapping intervals. System design: design a rate limiter for a public API. "
            "Behavioral: describe a production incident you owned end to end. " * 3)

    class FakeSearx:
        def __init__(self): self.started = False; self.stopped = False
        def start(self):
            live.require_live(); self.started = True
        def stop(self): self.stopped = True
        def search(self, q, limit=10):
            live.require_live()
            return [SearchHit("https://blog.example.com/acme-1", "Acme 1", "", "searxng"),
                    SearchHit("https://www.glassdoor.com/acme", "GD", "", "searxng"),
                    SearchHit("https://forum.example.org/acme-2", "Acme 2", "", "searxng")]

    seen_live = []
    def fake_fetch(url, timeout_s=15.0):
        seen_live.append(live.is_live())
        return url, "Acme interview", PAGE

    def fake_llm(system, user):
        return json.dumps({"questions": [
            {"question": "Design an LRU cache with get and put in constant time.", "round_type": "coding", "topic": "caching"},
            {"question": "Merge overlapping intervals.", "round_type": "coding", "topic": "intervals"},
            {"question": "Design a rate limiter for a public API.", "round_type": "system_design"},
            {"question": "Describe a production incident you owned end to end.", "round_type": "behavioral"},
            {"question": "Invert a binary tree in place using recursion only.", "round_type": "coding"},
        ]})

    service.fetch_text = fake_fetch
    searx = FakeSearx()
    with db_session() as s:
        from buddy.research.models import BuddyResearchRun
        run = BuddyResearchRun(company="Acme", role="Backend Engineer", company_key="acme",
                              role_key="backend engineer", status="queued", requested_count=10, log=[])
        s.add(run); s.flush(); rid = run.id
    service.execute_run(rid, llm=fake_llm, searx=searx)
    r = service.get_run(rid)
    out["status"], out["backend"], out["pages"] = r["status"], r["backend"], r["pagesRead"]
    out["found"], out["new"] = r["questionsFound"], r["questionsNew"]
    out["searx_stopped"] = searx.stopped
    out["fetched_while_live"] = all(seen_live) and len(seen_live) > 0
    out["offline_after"] = live.is_live() is False
    qs = service.list_questions("ACME", "backend engineer")
    out["mentions"] = {q["question"]: q["mentions"] for q in qs}
    out["invented_dropped"] = all("binary tree" not in q["question"] for q in qs)

    # 2. A second run merges instead of duplicating.
    with db_session() as s:
        run = BuddyResearchRun(company="Acme", role="Backend Engineer", company_key="acme",
                              role_key="backend engineer", status="queued", requested_count=10, log=[])
        s.add(run); s.flush(); rid2 = run.id
    service.fetch_text = lambda url, timeout_s=15.0: (url + "?v2", "Acme interview", PAGE)
    service.execute_run(rid2, llm=fake_llm, searx=FakeSearx())
    out["second_new"] = service.get_run(rid2)["questionsNew"]
    out["count_after_two"] = len(service.list_questions("Acme", "Backend Engineer"))

    # 3. Hidden questions are kept out of interviews; the bank reads offline.
    first = service.list_questions("Acme", "Backend Engineer")[0]
    service.set_hidden(first["id"], True)
    bank = service.bank_for("Acme", "Backend Engineer", count=10)
    out["bank_size"] = len(bank)
    out["hidden_excluded"] = all(b["question"] != first["question"] for b in bank)
    out["design_only"] = len(service.bank_from_spec({"company": "Acme", "role": "Backend Engineer",
                                                       "round_types": ["system_design"]}))

    # 4. question_bank: "trending" (domain track, improved mode) and tech_discussion "trending".
    from buddy import config
    import os
    os.environ["BUDDY_FIDELITY_MODE"] = "improved"; config.get_properties.cache_clear()
    from buddy.services.buddy.brain.question_bank import question_bank
    qb = question_bank({"question_bank": "trending", "trending": {"company": "Acme", "role": "Backend Engineer", "count": 3}})
    out["domain_bank"] = len(qb)
    from buddy.tech.resolver import normalize_tech_config
    cfg = normalize_tech_config({"sections": [{"type": "tech_discussion", "questions": "trending"}],
                                 "trending": {"company": "Acme", "role": "Backend Engineer", "count": 2}})
    out["tech_questions"] = len(next(s for s in cfg["sections"] if s["type"] == "tech_discussion").get("questions") or [])
    print("RESULT" + json.dumps(out))
""")


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("research")
    env = dict(os.environ)
    env.update(BUDDY_DATABASE_URL=f"sqlite:///{tmp / 'r.db'}", BUDDY_DATA_DIR=str(tmp),
               BUDDY_LLM_BASE_URL="http://127.0.0.1:9/v1", PYTHONUTF8="1")
    proc = subprocess.run([sys.executable, "-c", E2E], cwd=str(BACKEND), env=env, capture_output=True, text=True, timeout=120)
    line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT")), None)
    assert line, proc.stdout[-2000:] + proc.stderr[-3000:]
    return json.loads(line[len("RESULT"):])


def test_go_live_must_be_explicit(e2e):
    assert e2e["refused"] is True


def test_run_searches_reads_and_stores(e2e):
    assert (e2e["status"], e2e["backend"]) == ("done", "searxng")
    assert e2e["pages"] == 2  # glassdoor skipped
    assert e2e["found"] == 4 and e2e["new"] == 4
    assert e2e["invented_dropped"] is True
    assert all(m == 2 for m in e2e["mentions"].values())  # same question on two pages


def test_network_only_inside_the_window(e2e):
    assert e2e["fetched_while_live"] is True
    assert e2e["offline_after"] is True
    assert e2e["searx_stopped"] is True


def test_second_run_merges(e2e):
    assert e2e["second_new"] == 0 and e2e["count_after_two"] == 4


def test_stored_questions_feed_interviews(e2e):
    assert e2e["bank_size"] == 3 and e2e["hidden_excluded"] is True
    assert e2e["design_only"] == 1
    assert e2e["domain_bank"] == 3
    assert e2e["tech_questions"] == 2


# ── strict offline (BUDDY_OFFLINE_STRICT, how main.py runs Buddy) ──────────────
def test_strict_offline_lets_only_the_live_research_thread_out():
    import socket
    import threading

    from buddy.assessment import readiness

    def lookup():
        try:
            socket.getaddrinfo("example.com", 443)
            return "allowed"
        except OSError as e:
            return "blocked" if "strict offline" in str(e) else "allowed"  # DNS failure still means it was let through

    readiness.install_offline_guard()
    try:
        assert lookup() == "blocked"
        with live.live_window():
            assert lookup() == "allowed"
            other = []
            t = threading.Thread(target=lambda: other.append(lookup()))
            t.start(); t.join()
            assert other == ["blocked"]  # interviews and scoring stay offline
        assert lookup() == "blocked"
    finally:
        readiness.uninstall_offline_guard()
