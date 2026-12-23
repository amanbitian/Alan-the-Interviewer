"""Resume workflow regressions. No candidate data, network, or GPU required."""
from __future__ import annotations

import io
from dataclasses import replace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db, queues
from buddy.models.buddy.buddy_local_job import BuddyLocalJob
from buddy.models.resume import ResumeRun
from buddy.services.resume import assessment, documents, exports, semantic, workspace

TEXT = """Alex Example
alex@example.test | +1 (202) 555-0123

Experience
Engineer 2020-2024
- Responsible for maintaining Python APIs and PostgreSQL databases.
- Reduced query time through PostgreSQL indexing.

Skills
Python, PostgreSQL, Docker

Education
B.Tech Computer Science"""

JD = """Required skills:
- Experience with Python and PostgreSQL.
- Minimum 5+ years of experience.
- Bachelor's degree.
Preferred:
- Experience with Docker.
- Knowledge of Kubernetes."""


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'resume.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    monkeypatch.setattr(workspace, "get_properties", lambda: type("Props", (), {"data_dir": tmp_path})())
    db.init_db()
    yield tmp_path
    engine.dispose()


def settings(**overrides):
    return {"revision": 1, "role": "Backend engineer", "level": "mid", "locale": "", "jd": JD, "semantic": False, **overrides}


def read_job(key):
    with db.db_session() as session:
        return workspace.job_view(session, session.get(ResumeRun, key))


def test_document_report_deduplication_and_owner_isolation(store):
    first = workspace.upload(1, "sample.txt", TEXT.encode())
    assert workspace.upload(1, "same-content.txt", TEXT.encode())["id"] == first["id"]
    assert workspace.upload(2, "same-content.txt", TEXT.encode())["id"] != first["id"]
    with db.db_session() as session, pytest.raises(workspace.NotFoundError):
        workspace.owned(session, first["id"], 2)

    job = workspace.start_run(1, first["id"], "analysis", settings())
    assert job["status"] == "waiting"
    assert workspace.start_run(1, first["id"], "analysis", settings())["id"] == job["id"]
    assert queues.claim_next(exclude_resume=True) is None
    assert queues.run_pending(queues.RESUME_QUEUES) == 1
    result = read_job(job["id"])["result"]
    assert len(result["checks"]) == 42 and len(result["ats"]["checks"]) == 8
    assert result["quality"]["score"] is None and 0 < result["quality"]["coverage"] < 65
    assert result["ats"]["fields"]["phone"] == ["+1 (202) 555-0123"]
    assert [row["status"] for row in result["jobMatch"]["requirements"]] == [
        "supported", "below_requirement", "supported", "mentioned", "not_evidenced",
    ]
    assert workspace.start_run(1, first["id"], "analysis", settings())["id"] == job["id"]


def test_rewrite_verification_revision_and_delete(store):
    doc = workspace.upload(1, "sample.txt", TEXT.encode())
    job = workspace.start_run(1, doc["id"], "rewrite", {"revision": 1, "lineIds": ["L6"], "semantic": False})
    queues.run_pending(queues.RESUME_QUEUES)
    suggestion = read_job(job["id"])["result"]["suggestions"][0]
    assert suggestion["status"] == "supported"
    next_text = TEXT.replace(suggestion["original"], suggestion["proposal"])
    with pytest.raises(workspace.ConflictError):
        workspace.save(1, doc["id"], 1, next_text, False)
    saved = workspace.save(1, doc["id"], 1, next_text, False, [suggestion["id"]])
    assert saved["revision"] == 2 and saved["version"]["provenance"]["L6"]["source"] == "supported_edit"
    with pytest.raises(workspace.ConflictError):
        workspace.save(1, doc["id"], 1, TEXT, True)
    with db.db_session() as session:
        document = workspace.owned(session, doc["id"], 1)
        assert "Maintained Python" in workspace.compare(session, document, 1, 2)
        source = workspace.original_path(document)
    restored = workspace.restore(1, doc["id"], 2, 1)
    assert restored["revision"] == 3 and restored["version"]["text"] == TEXT
    workspace.remove(1, doc["id"])
    assert not source.exists()
    with db.db_session() as session:
        assert session.get(ResumeRun, job["id"]) is None
        assert session.scalar(select(BuddyLocalJob).where(BuddyLocalJob.subject_id == job["id"])) is None


def test_rewrite_blocks_unsupported_claims():
    assert workspace._rewrite_support("Supported Python migration.", "Led a Python migration.") == "blocked"
    assert workspace._rewrite_support("Maintained Python services.", "Maintained Python and Kubernetes services.") == "blocked"
    assert workspace._rewrite_support("Improved query speed.", "Improved query speed by 50%.") == "blocked"
    assert workspace._rewrite_support("Improved query speed.", "Made queries faster.") == "confirmation_required"


def test_job_cancellation_does_not_publish_result(store):
    doc = workspace.create(1, "Sample", TEXT, True)
    waiting = workspace.start_run(1, doc["id"], "analysis", settings())
    with pytest.raises(workspace.NotFoundError):
        workspace.cancel(2, waiting["id"])
    assert workspace.cancel(1, waiting["id"])["status"] == "cancelled"
    assert queues.run_pending(queues.RESUME_QUEUES) == 0
    again = workspace.start_run(1, doc["id"], "analysis", settings())
    claim = queues.claim_next(queues.RESUME_QUEUES)
    assert claim is not None and claim.job_key == again["id"]
    workspace.cancel(1, again["id"])
    assert queues.execute_job(claim)
    assert read_job(again["id"])["result"] is None


def test_semantic_cache_reuses_unchanged_bullets_and_rejects_unknown_ids(store, monkeypatch):
    calls = []

    def fake(kind, _instruction, data, fields, _tokens, _cancelled):
        calls.append((kind, data))
        if kind == "impact":
            return [{"id": identifier, "overall": 3, "ratings": [3] * 8, "question": "What was the outcome?"}
                    for identifier, _, _ in data["lines"]] + [{"id": "L99999", "overall": 5, "ratings": [5] * 8}]
        return [{"id": item, "rating": 4, "status": "rated", "evidence": ["0"], "finding": "Evidence present."}
                for item in data.get("criteria", [])]

    monkeypatch.setattr(semantic, "_run", fake)
    doc = workspace.create(1, "Sample", TEXT, True)
    first = workspace.start_run(1, doc["id"], "analysis", settings(semantic=True, jd=""))
    queues.run_pending(queues.RESUME_QUEUES)
    report = read_job(first["id"])["result"]
    assert len(report["bulletFeedback"]) == 2 and report["quality"]["score"] is not None
    changed = TEXT.replace("Reduced query time", "Reduced reporting query time")
    workspace.save(1, doc["id"], 1, changed, True)
    second = workspace.start_run(1, doc["id"], "analysis", settings(revision=2, semantic=True, jd=""))
    queues.run_pending(queues.RESUME_QUEUES)
    assert len(read_job(second["id"])["result"]["bulletFeedback"]) == 2
    assert [len(data["lines"]) for kind, data in calls if kind == "impact"] == [2, 1]
    assert all("Alex Example" not in repr(data) and "alex@example.test" not in repr(data) for _, data in calls)


def test_partial_report_after_a_model_outage_is_redone_not_reused(store, monkeypatch):
    up = {"model": False}
    calls = []

    def fake(kind, _instruction, data, fields, _tokens, _cancelled):
        calls.append(kind)
        if not up["model"]:
            return []                       # the local model is unavailable
        if kind == "impact":
            return [{"id": i, "overall": 3, "ratings": [3] * 8, "question": ""} for i, _, _ in data["lines"]]
        return [{"id": item, "rating": 4, "status": "rated", "evidence": ["0"], "finding": ""} for item in data.get("criteria", [])]

    monkeypatch.setattr(semantic, "_run", fake)
    doc = workspace.create(1, "Sample", TEXT, True)
    first = workspace.start_run(1, doc["id"], "analysis", settings(semantic=True, jd=""))
    queues.run_pending(queues.RESUME_QUEUES)
    report = read_job(first["id"])["result"]
    assert report["partial"] is True and report["missingModelChecks"]
    up["model"] = True
    calls.clear()
    second = workspace.start_run(1, doc["id"], "analysis", settings(semantic=True, jd=""))
    assert second["id"] != first["id"]      # not the partial report again
    queues.run_pending(queues.RESUME_QUEUES)
    done = read_job(second["id"])["result"]
    assert done["partial"] is False and done["quality"]["score"] is not None and calls
    # a complete report is reused as before
    assert workspace.start_run(1, doc["id"], "analysis", settings(semantic=True, jd=""))["id"] == second["id"]


def test_private_inference_rejects_remote_and_hosted_models(monkeypatch):
    from buddy.config import LlmConfig
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient

    client = BrainLlmClient()
    cfg = replace(LlmConfig(), runtime="default", base_url="http://192.0.2.1/v1", default_model="qwen2.5:7b-instruct")
    monkeypatch.setattr(client, "_llm", lambda: cfg)
    with pytest.raises(ValueError, match="loopback"):
        client.call(BrainCallArgs(None, "instructions", "private data", 15, None, "resume_review"))
    cfg = replace(cfg, base_url="http://127.0.0.1:11434/v1")
    with pytest.raises(ValueError, match="loopback"):
        client.call(BrainCallArgs("gpt-4o", "instructions", "private data", 15, None, "resume_review"))


def test_private_model_uses_local_transport_and_excludes_content_from_logs(monkeypatch):
    import json
    import httpx
    from types import SimpleNamespace

    from buddy.config import LlmConfig
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient

    def model(request):
        sent = json.loads(request.content)
        assert str(request.url) == "http://127.0.0.1:18090/v1/test-background/scorer/chat/completions"
        assert request.headers["X-DGPU-Capture-Content"] == "false"
        assert "X-Buddy-Resume-Private" not in request.headers
        assert sent["model"] == "dgpu:test-background"
        assert sent["messages"][1]["content"] == "local private data"
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"rows": []}'}}]})

    def unexpected_log(*_):
        pytest.fail("A resume prompt or reply reached the interview logger.")

    client = BrainLlmClient()
    cfg = replace(LlmConfig(), runtime="amd_dual_gpu", amd_gateway_url="http://127.0.0.1:18090",
                  amd_fast_lane="test-live", amd_background_lane="test-background")
    monkeypatch.setattr(client, "_llm", lambda: cfg)
    monkeypatch.setattr(client, "llm_call_log", SimpleNamespace(record=unexpected_log))
    with httpx.Client(transport=httpx.MockTransport(model)) as transport:
        monkeypatch.setattr(client, "_resume_http", transport)
        assert json.loads(client.call(BrainCallArgs(None, "instructions", "local private data", 15, None, "resume_review")).text) == {"rows": []}


@pytest.mark.parametrize("fmt,dependency", [("pdf", "reportlab"), ("docx", "docx")])
def test_export_and_parse_round_trip(fmt, dependency):
    pytest.importorskip(dependency)
    raw = exports.export(TEXT, fmt, "compact")
    parsed = documents.parse_upload(raw, fmt)
    assert "alex@example.test" in parsed["text"] and "B.Tech Computer Science" in parsed["text"]
    assert "+1 (202) 555-0123" in parsed["text"]


def test_word_declared_entities_and_bad_pdf_are_rejected():
    import zipfile

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("word/document.xml", "<!DOCTYPE example [<!ENTITY x 'malformed'>]><example>&x;</example>")
    with pytest.raises(ValueError, match="unsupported XML"):
        documents.parse_upload(archive.getvalue(), "docx")
    with pytest.raises(ValueError, match="Invalid PDF"):
        documents.parse_upload(b"not a PDF", "pdf")


def test_page_labels_stay_aligned_with_canonical_editor_lines():
    spans = assessment.spans_for("Experience\nWork done\n\nSkills\nPython", ["", "Experience\nWork done", "Skills\nPython"])
    assert [(span["id"], span["page"]) for span in spans] == [("L1", 2), ("L2", 2), ("L4", 3), ("L5", 3)]


# ── local fixes: headings, negation, alternatives, competencies ──────────────
@pytest.mark.parametrize("line, section", [
    ("RECENT EXPERIENCE", "experience"), ("EARLIER PROJECT EXPERIENCE", "projects"), ("PROFESSIONAL PROFILE", "summary"),
    ("Selected Projects", "projects"), ("Technical Skills", "skills"), ("EDUCATION AND DEVELOPMENT", "education"),
    ("Work Experience:", "experience"), ("TECHNICAL OR OPERATING PRACTICE", "skills"),
    ("PROJECT MANAGER", None), ("Senior Data Scientist", None), ("Python, SQL, Docker", None),
    ("Led the project experience migration.", None),
])
def test_section_headings_are_recognised_in_common_styles(line, section):
    assert assessment.heading_section(line, 1) == section


def test_resume_with_uncommon_headings_is_scorable():
    text = "Jane Example\nPROFESSIONAL PROFILE\nAnalyst.\nRECENT EXPERIENCE\n2021-2024 | Analyst, Example Co\n- Built SQL reports for finance.\n"
    content = assessment.professional(assessment.spans_for(text))
    assert any(s["section"] == "experience" for s in content)


def test_denied_skill_is_not_evidence_and_alternatives_need_one():
    text = "Jane Example\nExperience\nEngineer 2021-2024\n- Never used Kubernetes on production services.\n- Built and deployed Docker images for the payments API.\n"
    spans = assessment.spans_for(text)
    kube = assessment.match_job("Required:\n- Experience with Kubernetes.", spans)["requirements"][0]
    either = assessment.match_job("Required:\n- Experience with Docker or Kubernetes.", spans)["requirements"][0]
    assert kube["status"] == "not_evidenced"
    assert either["status"] == "supported"
    assert assessment.skills_any_of("Python, Java or Go", {"Python", "Java"})
    assert not assessment.skills_any_of("Python and SQL", {"Python", "SQL"})


def test_competency_requirement_finds_related_work():
    text = ("Jane Example\nExperience\nAnalyst 2021-2024\n"
            "- Built churn models and evaluated performance against a practical baseline for each customer segment.\n")
    spans = assessment.spans_for(text)
    row = assessment.match_job("Required:\n- Build a comparison against a practical baseline and evaluate performance in the segments.",
                               spans)["requirements"][0]
    assert row["status"] == "partial" and row["evidence"]
