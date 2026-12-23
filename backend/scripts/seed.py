"""Idempotent local seed — makes a fresh database usable out of the box.

    cd backend && ../.venv/bin/python -m scripts.seed

What it does (each step is skipped when its data already exists):
  1. `alan_ai_models`: one row per configured local model
     (`BUDDY_LLM_MODEL`, `BUDDY_LLM_FAST_MODEL`).
  2. `alan_brain_prompts`: every `backend/prompts/defaults/*.md` file is loaded
     as an active GLOBAL prompt (challenge_id NULL, model_id NULL so the call
     tier's configured model is used) when no row exists for
     (prompt_key, subcategory, challenge_id NULL). Front-matter keys:
     `prompt_key`, `category`, `subcategory` (optional), `version`,
     `description`, `requires` (optional). Existing rows — e.g. an imported
     production export — are never overwritten; a default this script seeded
     and nobody edited is refreshed (content + version) when its file changes.
     A prompt marked `requires: vision` (the Tier 4 image checks) is seeded
     INACTIVE unless `BUDDY_LLM_VISION_MODEL` names a vision-capable model, in
     which case the row is active and pinned to that model. An active row IS
     the switch for that check, and a text-only model cannot read images.
  3. A demo candidate (user 1) with a realistic resume (free text + the
     supply-flow parsed-resume shape), a demo Buddy challenge (with job title /
     description), a demo DOMAIN-EXPERTISE challenge (same job, plus
     `alan_configuration.domain_interview`) and an assignment (track challenge
     + submission) to each for user 1.
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any, Optional

if __package__ in (None, ""):  # allow `python scripts/seed.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from buddy.config import get_properties  # noqa: E402
from buddy.db import db_session, init_db  # noqa: E402
from buddy.old_names import saved_titles  # noqa: E402

logger = logging.getLogger("buddy.scripts.seed")

DEMO_USER_ID = 1
DEMO_EMAIL = "candidate@local.test"
DEMO_NAME = "Priya Raman"
DEMO_CHALLENGE_NAME = "Buddy Interview — Senior Backend Engineer (demo)"
DEMO_JOB_TITLE = "Senior Backend Engineer"
# Domain-expertise track demo: the same candidate and job, interviewed on
# hands-on proficiency with named applications instead of résumé authenticity.
# Both DomainTrackResolver gates are satisfied out of the box: this config is
# gate 1, the globally seeded m1_domain / m4_domain / m5_scorer_domain prompts
# are gate 2.
DEMO_DOMAIN_CHALLENGE_NAME = "Buddy Interview — Domain expertise: PostgreSQL & Kafka (demo)"
DEMO_DOMAIN_CONFIGURATION: dict[str, Any] = {
    "embed_job_description": True,
    "domain_interview": {
        "domain": "Backend data platforms",
        # One Application field; a comma-separated list is a multi-app anchor set.
        "application": "PostgreSQL, Apache Kafka",
    },
}
DEMO_JOB_DESCRIPTION = (
    "We are hiring a Senior Backend Engineer to own high-throughput Python and Go services "
    "behind our payments platform. You will design REST and event-driven APIs, run PostgreSQL "
    "and Kafka at scale on AWS, mentor engineers, and lead incident response. Requirements: 6+ "
    "years building production backend systems, strong SQL, experience with distributed "
    "systems, observability and on-call ownership."
)

DEMO_RESUME_TEXT = """PRIYA RAMAN
Senior Backend Engineer — Bengaluru, India
priya.raman@example.com · linkedin.com/in/priya-raman-dev · github.com/priyaraman

SUMMARY
Backend engineer with 7 years of experience building payment and logistics platforms in
Python and Go. Led the migration of a monolithic billing system to event-driven services on
AWS (Kafka, PostgreSQL, Kubernetes), cutting invoice-generation latency from 40 minutes to
under 3 minutes. Comfortable owning services end to end, from design reviews to on-call.

EXPERIENCE
Razorpay — Senior Software Engineer, Payments Core                    Jul 2021 – Present
- Tech lead for the settlements service (Go, PostgreSQL, Kafka) processing ~4M settlements/day.
- Designed an idempotent ledger-posting API; reduced duplicate-posting incidents to zero.
- Introduced OpenTelemetry tracing and SLO-based alerting; MTTR dropped from 55 to 18 minutes.
- Mentor to four engineers; run the backend design-review guild.

Delhivery — Software Engineer II, Shipment Platform                   Jun 2018 – Jun 2021
- Built the shipment-tracking event pipeline (Python, Celery, RabbitMQ, Redis).
- Migrated the billing monolith (Django) to services on AWS ECS; owned the cut-over plan.
- Wrote the rate-card engine used for 30k+ B2B customers.

Mu Sigma — Associate Engineer                                          Jul 2017 – May 2018
- Built ETL jobs in Python and SQL for retail analytics clients.

EDUCATION
National Institute of Technology, Tiruchirappalli — B.Tech, Computer Science   2013 – 2017

CERTIFICATIONS
AWS Certified Solutions Architect – Associate (2022)

SKILLS
Python, Go, PostgreSQL, Kafka, Redis, Django, FastAPI, Kubernetes, AWS, Terraform, OpenTelemetry
"""

DEMO_PARSED_RESUME: dict[str, Any] = {
    "full_name": DEMO_NAME,
    "first_name": "Priya",
    "last_name": "Raman",
    "city": "Bengaluru",
    "state": "Karnataka",
    "country_full_name": "India",
    "headline": "Senior Backend Engineer — payments & distributed systems",
    "summary": (
        "Backend engineer with 7 years of experience building payment and logistics platforms "
        "in Python and Go."
    ),
    "total_experience_in_months": 88,
    "experiences": [
        {
            "company": "Razorpay",
            "title": "Senior Software Engineer, Payments Core",
            "starts_at": {"year": 2021, "month": 7},
            "ends_at": None,
            "employment_type": "full_time",
            "location": "Bengaluru, India",
            "description": (
                "Tech lead for the settlements service (Go, PostgreSQL, Kafka) processing ~4M "
                "settlements/day. Designed an idempotent ledger-posting API. Introduced "
                "OpenTelemetry tracing and SLO-based alerting."
            ),
        },
        {
            "company": "Delhivery",
            "title": "Software Engineer II, Shipment Platform",
            "starts_at": {"year": 2018, "month": 6},
            "ends_at": {"year": 2021, "month": 6},
            "employment_type": "full_time",
            "location": "Gurugram, India",
            "description": (
                "Built the shipment-tracking event pipeline (Python, Celery, RabbitMQ, Redis). "
                "Migrated the billing monolith to services on AWS ECS."
            ),
        },
        {
            "company": "Mu Sigma",
            "title": "Associate Engineer",
            "starts_at": {"year": 2017, "month": 7},
            "ends_at": {"year": 2018, "month": 5},
            "employment_type": "full_time",
            "location": "Bengaluru, India",
            "description": "Built ETL jobs in Python and SQL for retail analytics clients.",
        },
    ],
    "education": [
        {
            "school": "National Institute of Technology, Tiruchirappalli",
            "degree_name": "B.Tech",
            "field_of_study": "Computer Science",
            "starts_at": {"year": 2013},
            "ends_at": {"year": 2017},
        }
    ],
    "certifications": [
        {
            "name": "AWS Certified Solutions Architect – Associate",
            "authority": "Amazon Web Services",
            "starts_at": {"year": 2022},
        }
    ],
}


# ── default prompts ──────────────────────────────────────────────────────────
_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)


def parse_prompt_file(path: Path) -> Optional[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(raw)
    if not match:
        logger.warning("[seed] %s has no front-matter; skipped", path.name)
        return None
    meta: dict[str, Any] = {}
    for line in match.group(1).splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key.strip()] = value
    if not meta.get("prompt_key"):
        logger.warning("[seed] %s has no prompt_key; skipped", path.name)
        return None
    return {
        "prompt_key": meta["prompt_key"],
        "category": meta.get("category") or "system_prompt",
        "subcategory": meta.get("subcategory") or None,
        "version": meta.get("version") or "local-1.0",
        "description": meta.get("description") or None,
        "requires": (meta.get("requires") or "").strip().lower() or None,
        "content": match.group(2).strip() + "\n",
        "file": path.name,
    }


def load_default_prompts() -> list[dict[str, Any]]:
    prompts_dir = get_properties().prompts_dir
    if not prompts_dir.is_dir():
        return []
    out = []
    for path in sorted(prompts_dir.glob("*.md")):
        parsed = parse_prompt_file(path)
        if parsed:
            out.append(parsed)
    return out


def vision_model_name() -> Optional[str]:
    """`BUDDY_LLM_VISION_MODEL` — the model the Tier 4 image checks run on, or
    None when no vision-capable model is configured."""
    import os

    name = getattr(get_properties().llm, "vision_model", None) or os.environ.get("BUDDY_LLM_VISION_MODEL")
    return name.strip() if isinstance(name, str) and name.strip() else None


def seed_models() -> int:
    from buddy.models.buddy import BuddyAiModel
    from buddy.services.buddy.brain.brain_fallback_policy import infer_provider

    llm = get_properties().llm
    created = 0
    with db_session() as s:
        for name, label in (
            (llm.default_model, "default"),
            (llm.fast_model, "fast"),
            (vision_model_name(), "vision"),
        ):
            if not name:
                continue
            if s.scalars(select(BuddyAiModel).where(BuddyAiModel.model_name == name).limit(1)).first():
                continue
            s.add(
                BuddyAiModel(
                    model_name=name,
                    display_name=f"{name} (local {label})",
                    provider=infer_provider(name),
                    is_active=1,
                )
            )
            s.flush()
            created += 1
    return created


def seed_prompts() -> int:
    from buddy.models.buddy import BuddyAiModel, BuddyBrainPrompt

    created = 0
    vision_name = vision_model_name()
    with db_session() as s:
        vision_model_id: Optional[int] = None
        if vision_name:
            row = s.scalars(select(BuddyAiModel).where(BuddyAiModel.model_name == vision_name).limit(1)).first()
            vision_model_id = row.id if row is not None else None
        for p in load_default_prompts():
            needs_vision = p.get("requires") == "vision"
            # A vision prompt is only switched on when there is a model to run it.
            want_active = 0 if needs_vision and vision_model_id is None else 1
            want_model_id = vision_model_id if needs_vision else None
            stmt = select(BuddyBrainPrompt).where(
                BuddyBrainPrompt.prompt_key == p["prompt_key"],
                BuddyBrainPrompt.challenge_id.is_(None),
            )
            stmt = (
                stmt.where(BuddyBrainPrompt.subcategory.is_(None))
                if p["subcategory"] is None
                else stmt.where(BuddyBrainPrompt.subcategory == p["subcategory"])
            )
            existing = s.scalars(stmt.limit(1)).first()
            if existing is not None:
                # Refresh a default we seeded ourselves when the file changed, but
                # never once someone edited it in the AI Prompts admin.
                untouched = (
                    existing.created_by == "seed"
                    and existing.created_at is not None
                    and existing.updated_at is not None
                    and abs((existing.updated_at - existing.created_at).total_seconds()) < 1
                )
                changes: dict[str, Any] = {}
                if untouched and (existing.content != p["content"] or existing.version != p["version"]):
                    changes.update(content=p["content"], description=p["description"], version=p["version"])
                # Vision prompts follow BUDDY_LLM_VISION_MODEL until someone takes
                # the row over in the AI Prompts admin.
                if untouched and needs_vision and (
                    int(existing.is_active or 0) != want_active or existing.model_id != want_model_id
                ):
                    changes.update(is_active=want_active, model_id=want_model_id)
                if changes:
                    s.execute(
                        BuddyBrainPrompt.__table__.update()
                        .where(BuddyBrainPrompt.id == existing.id)
                        .values(**changes, updated_at=existing.created_at)
                    )
                    created += 1
                continue
            s.add(
                BuddyBrainPrompt(
                    prompt_key=p["prompt_key"],
                    category=p["category"],
                    subcategory=p["subcategory"],
                    version=p["version"],
                    model_id=want_model_id,
                    challenge_id=None,
                    content=p["content"],
                    description=p["description"],
                    is_active=want_active,
                    created_by="seed",
                )
            )
            s.flush()
            created += 1
    if created:
        try:
            from buddy.container import Container
            from buddy.services.buddy.brain.prompt_store import PromptStore

            Container.get(PromptStore).invalidate()
        except Exception:  # noqa: BLE001
            pass
    return created


# ── demo data ────────────────────────────────────────────────────────────────
def seed_demo() -> dict[str, Any]:
    from buddy.api.local import create_assignment, upsert_candidate, upsert_challenge
    from buddy.models.platform import DeveloperDetail, Dv2Challenge, Dv2TrackChallenge, UserListV4

    out: dict[str, Any] = {}
    with db_session() as s:
        user = s.get(UserListV4, DEMO_USER_ID)
        if user is None:
            s.add(UserListV4(id=DEMO_USER_ID, email=DEMO_EMAIL, full_name=DEMO_NAME))
            s.flush()
            out["candidate"] = "created"
        dev = s.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == DEMO_USER_ID).limit(1)).first()
        if dev is None or not dev.parsed_resume_data:
            user = s.get(UserListV4, DEMO_USER_ID)
            upsert_candidate(
                s,
                {
                    "fullName": user.full_name or DEMO_NAME,
                    "resumeText": DEMO_RESUME_TEXT,
                    "parsedResumeData": DEMO_PARSED_RESUME,
                    "linkedinUrl": "https://www.linkedin.com/in/priya-raman-dev",
                    "githubUrl": "https://github.com/priyaraman",
                    "summary": DEMO_PARSED_RESUME["summary"],
                    "yearsOfExperience": 7,
                    "country": "India",
                },
                user_id=DEMO_USER_ID,
            )
            out.setdefault("candidate", "resume added")
        elif not dev.country:
            # Seeded before `developer_detail.country` existed: the country was
            # only written into the parsed résumé. Location v2 reads the column.
            dev.country = "India"
            out.setdefault("candidate", "profile country added")

        challenge = s.scalars(
            select(Dv2Challenge).where(Dv2Challenge.challenge_name.in_(saved_titles(DEMO_CHALLENGE_NAME))).limit(1)
        ).first()
        if challenge is not None:
            challenge.challenge_name = DEMO_CHALLENGE_NAME   # it may still have the title from before the rename
        if challenge is None:
            view = upsert_challenge(
                s,
                {
                    "challengeName": DEMO_CHALLENGE_NAME,
                    "challengeDescription": "Voice interview with Buddy about your work history.",
                    "challengeDuration": 25,
                    "alanConfiguration": {"embed_job_description": True},
                    "jobTitle": DEMO_JOB_TITLE,
                    "jobDescription": DEMO_JOB_DESCRIPTION,
                },
            )
            challenge_id = view["challengeId"]
            out["challenge"] = challenge_id
        else:
            challenge_id = challenge.challenge_id

        assigned = s.scalars(
            select(Dv2TrackChallenge)
            .where(Dv2TrackChallenge.user_id == DEMO_USER_ID, Dv2TrackChallenge.challenge_id == challenge_id)
            .limit(1)
        ).first()
        if assigned is None:
            out["assignment"] = create_assignment(s, DEMO_USER_ID, challenge_id)

        # Domain-expertise demo challenge + assignment.
        domain_challenge = s.scalars(
            select(Dv2Challenge).where(Dv2Challenge.challenge_name.in_(saved_titles(DEMO_DOMAIN_CHALLENGE_NAME))).limit(1)
        ).first()
        if domain_challenge is not None:
            domain_challenge.challenge_name = DEMO_DOMAIN_CHALLENGE_NAME
        if domain_challenge is None:
            view = upsert_challenge(
                s,
                {
                    "challengeName": DEMO_DOMAIN_CHALLENGE_NAME,
                    "challengeDescription": (
                        "Voice interview with Buddy about your hands-on work with PostgreSQL and Kafka."
                    ),
                    "challengeDuration": 30,
                    "alanConfiguration": DEMO_DOMAIN_CONFIGURATION,
                    "jobTitle": DEMO_JOB_TITLE,
                    "jobDescription": DEMO_JOB_DESCRIPTION,
                },
            )
            domain_challenge_id = view["challengeId"]
            out["domainChallenge"] = domain_challenge_id
        else:
            domain_challenge_id = domain_challenge.challenge_id
        domain_assigned = s.scalars(
            select(Dv2TrackChallenge)
            .where(
                Dv2TrackChallenge.user_id == DEMO_USER_ID,
                Dv2TrackChallenge.challenge_id == domain_challenge_id,
            )
            .limit(1)
        ).first()
        if domain_assigned is None:
            out["domainAssignment"] = create_assignment(s, DEMO_USER_ID, domain_challenge_id)
    return out


TECH_DEMO_CHALLENGES = [
    {
        "challengeName": "Buddy Tech — Software Engineer L4 coding (demo)",
        "challengeDescription": "Live coding interview with Buddy: a warm-up, one main problem, then your questions.",
        "challengeDuration": 45,
        "jobTitle": "Software Engineer II",
        "alanConfiguration": {
            "embed_job_description": False,
            "technical_interview": {
                "format": "coding_with_warmup",
                "target_level": "L4",
                "languages": ["python", "javascript"],
                "candidate_feedback": True,
                "company_faq": [
                    "Q: What are the next steps? A: The recruiting team reviews the interview and gets back to you within a week.",
                    "Q: What does the team work on? A: Backend services and developer tooling, mostly in Python and TypeScript.",
                ],
            },
        },
    },
    {
        "challengeName": "Buddy Tech — Backend Engineer L4 technical screen (demo)",
        "challengeDescription": "A spoken technical interview with Buddy: concurrency, databases, APIs, debugging — no coding.",
        "challengeDuration": 40,
        "jobTitle": "Backend Engineer",
        "jobDescription": (
            "Backend Engineer, Payments. Build and run high-throughput payment APIs in Go and Python on PostgreSQL "
            "and Kafka. You will design idempotent REST APIs, tune slow queries and indexes, own services in "
            "production (on-call, incident response, tracing and alerting), and keep them reliable as traffic grows."
        ),
        "alanConfiguration": {
            "embed_job_description": False,
            "technical_interview": {"format": "tech_screen", "target_level": "L4", "languages": ["python"]},
        },
    },
    {
        "challengeName": "Buddy Tech — Senior Engineer L5 full loop (demo)",
        "challengeDescription": "Coding plus behavioral questions with Buddy.",
        "challengeDuration": 50,
        "jobTitle": "Senior Software Engineer",
        "alanConfiguration": {
            "embed_job_description": False,
            "technical_interview": {"format": "full_loop", "target_level": "L5", "languages": ["python", "javascript"]},
        },
    },
]


def seed_tech() -> dict[str, Any]:
    """Buddy Tech: problem bank + demo technical-interview challenges assigned to
    the demo candidate."""
    from buddy.api.local import create_assignment, upsert_challenge
    from buddy.models.platform import Dv2Challenge, Dv2TrackChallenge
    from buddy.tech.problem_bank import seed_problem_bank

    out: dict[str, Any] = {"problems": seed_problem_bank()}
    with db_session() as s:
        for spec in TECH_DEMO_CHALLENGES:
            challenge = s.scalars(select(Dv2Challenge).where(Dv2Challenge.challenge_name.in_(saved_titles(spec["challengeName"]))).limit(1)).first()
            if challenge is None:
                challenge_id = upsert_challenge(s, dict(spec))["challengeId"]
                out.setdefault("challenges", []).append(challenge_id)
            else:
                challenge_id = challenge.challenge_id
                challenge.challenge_name = spec["challengeName"]
            assigned = s.scalars(
                select(Dv2TrackChallenge)
                .where(Dv2TrackChallenge.user_id == DEMO_USER_ID, Dv2TrackChallenge.challenge_id == challenge_id)
                .limit(1)
            ).first()
            if assigned is None:
                create_assignment(s, DEMO_USER_ID, challenge_id)
    return out


def seed() -> dict[str, Any]:
    """Idempotent: safe to run on every startup."""
    init_db()
    summary = {
        "modelsCreated": seed_models(),
        "promptsCreated": seed_prompts(),
        "demo": seed_demo(),
        "tech": seed_tech(),
    }
    logger.info("[seed] %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    print(seed())
