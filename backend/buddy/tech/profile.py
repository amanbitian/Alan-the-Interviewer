"""Candidate context for tailoring — résumé + job description, in code.

Three uses, none of which calls an LLM:

* `relevance(problem, context)`  — how well a bank topic matches the job and
  the candidate's background (keyword families per topic); selection ranks
  discussion/design topics by it, and breaks ties between coding problems.
* `deep_dive_problem(...)`        — an experience deep-dive built from the
  candidate's own résumé: the most relevant recent role, an opening question
  naming it, and a follow-up quoting one concrete thing they claim to have
  built ("You mention you designed an idempotent ledger-posting API…").
* `complexity_rank(...)`          — orders big-O expressions so code can tell
  whether a stated approach meets the problem's optimal complexity.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select

from buddy.db import db_session

# Keyword families per bank topic. A topic is relevant when the job
# description or résumé uses words from its family.
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "concurrency": ["async", "asyncio", "thread", "concurren", "parallel", "celery", "goroutine", "worker", "multiprocess", "event loop"],
    "backend": ["backend", "back-end", "server", "service", "microservice", "python", "go ", "golang", "java", "node"],
    "databases": ["sql", "postgres", "mysql", "database", "index", "query", "orm", "mongodb", "dynamodb", "schema", "transaction"],
    "performance": ["performance", "latency", "throughput", "optimi", "profil", "p99", "scale"],
    "api_design": ["api", "rest", "grpc", "graphql", "endpoint", "idempoten", "openapi", "integration"],
    "debugging": ["debug", "incident", "on-call", "on call", "root cause", "postmortem", "troubleshoot"],
    "operations": ["sre", "observability", "opentelemetry", "tracing", "monitoring", "alerting", "slo", "kubernetes", "deploy"],
    "testing": ["test", "pytest", "jest", "tdd", "qa", "ci/cd", "ci ", "quality"],
    "quality": ["code review", "quality", "reliab"],
    "system_design": ["architecture", "design", "distributed", "scal", "high availability", "system"],
    "distributed_systems": ["distributed", "kafka", "consensus", "replication", "partition", "shard", "event-driven", "queue"],
    "storage": ["storage", "s3", "blob", "key-value", "cassandra", "redis"],
    "caching": ["cache", "redis", "memcache", "cdn"],
    "hashing": ["hash", "lookup", "dedup"],
    "graphs": ["graph", "dependency", "network", "routing"],
    "heap": ["priority", "scheduling", "top-k", "ranking"],
    "intervals": ["calendar", "scheduling", "booking", "time range"],
    "design": ["lru", "cache", "eviction"],
    "strings": ["text", "parsing", "nlp", "string"],
}

_VERBS = (
    "designed", "built", "led", "introduced", "implemented", "created", "migrated", "owned", "architected",
    "developed", "launched", "rewrote", "reduced", "improved", "scaled", "automated", "optimised", "optimized",
)
_TECH = re.compile(
    r"\b(python|go|golang|java|kotlin|scala|rust|c\+\+|typescript|javascript|node|react|postgres(?:ql)?|mysql|mongodb|"
    r"redis|kafka|rabbitmq|kubernetes|docker|aws|gcp|azure|spark|airflow|graphql|grpc|opentelemetry|elasticsearch)\b",
    re.I,
)


@dataclass
class CandidateContext:
    name: str = ""
    summary: str = ""
    experiences: list[dict[str, Any]] = field(default_factory=list)
    resume_text: str = ""
    job_description: str = ""
    job_title: str = ""

    @property
    def text(self) -> str:
        """Everything relevance is computed over (lower-cased)."""
        parts = [self.summary, self.resume_text, self.job_description]
        parts += [f"{e.get('title', '')} {e.get('description', '')}" for e in self.experiences]
        return " ".join(p for p in parts if p).lower()


def load_context(session: Any) -> CandidateContext:
    from buddy.models.buddy import BuddyProfileSnapshot
    from buddy.models.platform import Dv2ChallengeSubmit, Ms2Job, Ms2JobDetails, UserListV4

    raw: dict[str, Any] = {}
    jd = ""
    job_title = ""
    with db_session() as s:
        snap = s.get(BuddyProfileSnapshot, session.profile_snapshot_id) if session.profile_snapshot_id else None
        raw = (snap.raw_profile if snap is not None else None) or {}
        user = s.get(UserListV4, session.user_id)
        submit = s.scalars(select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id == session.submit_id).limit(1)).first()
        job_id = submit.job_id if submit is not None else None
        if job_id is not None:
            jd = s.scalars(select(Ms2JobDetails.summarised_public_description).where(Ms2JobDetails.job_id == job_id).limit(1)).first() or ""
            job = s.get(Ms2Job, job_id)
            job_title = (job.public_title if job is not None else None) or ""
    app = raw.get("applicationData") if isinstance(raw.get("applicationData"), dict) else {}
    parsed = raw.get("parsedResume") if isinstance(raw.get("parsedResume"), dict) else {}
    experiences = [e for e in (parsed.get("experiences") or []) if isinstance(e, dict)]
    summary = str(app.get("summary") or parsed.get("summary") or "")
    return CandidateContext(
        name=str(app.get("fullName") or parsed.get("full_name") or (user.full_name if user is not None else "") or ""),
        summary=summary,
        experiences=experiences,
        resume_text=str(parsed.get("resume_text") or "")[:6000],
        job_description=str(jd or "")[:4000],
        job_title=str(job_title)[:255],
    )


# ── role family (local addition) ─────────────────────────────────────────────
# Words that place a job in a role family. The title counts three times the
# description: "Senior Quant Developer" is a quant role even if the description
# also mentions APIs and databases.
ROLE_FAMILY_KEYWORDS: dict[str, list[str]] = {
    "quant": ["quant", "quantitative", "trading", "trader", "market data", "order book", "execution", "low-latency",
              "low latency", "hft", "portfolio", "pricing", "derivatives", "volatility", "alpha", "backtest", "exchange"],
    "frontend": ["frontend", "front-end", "front end", "react", "vue", "angular", "css", "html", "browser", "ui",
                 "web app", "typescript", "accessibility", "dom", "design system"],
    "backend": ["backend", "back-end", "back end", "api", "apis", "rest", "microservice", "microservices",
                "server-side", "database", "postgres", "payments", "web services"],
    "platform": ["platform", "infrastructure", "distributed", "sre", "reliability", "kubernetes", "cluster",
                 "scheduler", "cloud", "devops", "observability", "serving", "capacity"],
    "data": ["data engineer", "data engineering", "etl", "pipeline", "pipelines", "warehouse", "analytics", "sql",
             "spark", "airflow", "dbt", "batch", "event data", "spreadsheet", "spreadsheets", "csv", "delimiter",
             "imports", "file import", "reconciliation"],
    "analyst": ["data analyst", "business analyst", "product analyst", "analyst", "bi", "business intelligence",
                "dashboard", "dashboards", "reporting", "tableau", "power bi", "looker", "kpi", "kpis", "metrics",
                "excel"],
    "ml": ["machine learning", "ml", "model", "models", "training", "inference", "llm", "recommendation", "ranking",
           "embeddings", "feature store", "evaluation"],
}
_FAMILY_RES = {fam: [re.compile(rf"(?<![a-z]){re.escape(w)}(?![a-z])") for w in words]
               for fam, words in ROLE_FAMILY_KEYWORDS.items()}


def infer_role_families(job_title: str = "", job_description: str = "") -> list[str]:
    """Up to two role families for a job, strongest first; [] when nothing
    matches (the problem choice then stays general). Full-stack titles give
    both backend and frontend."""
    title, jd = (job_title or "").lower(), (job_description or "").lower()
    scores: dict[str, int] = {}
    for fam, patterns in _FAMILY_RES.items():
        score = sum(3 for p in patterns if p.search(title)) + sum(1 for p in patterns if p.search(jd))
        if score:
            scores[fam] = score
    if re.search(r"full[- ]?stack", title):
        scores["backend"] = scores.get("backend", 0) + 3
        scores["frontend"] = scores.get("frontend", 0) + 3
    ranked = sorted(scores, key=lambda f: (-scores[f], f))
    if not ranked:
        return []
    top = scores[ranked[0]]
    # A second family only when it is a real part of the job, not a passing word.
    return [ranked[0]] + [f for f in ranked[1:2] if scores[f] >= max(2, top // 2)]


# Families so broad they match nearly every engineer; they don't help choose.
_GENERIC_TOPICS = {"backend", "quality", "system_design"}


def relevance(problem: dict[str, Any], context_text: str, jd_text: str = "") -> int:
    """Distinct topic keywords the candidate's background mentions, plus the
    ones the job description mentions counted twice (the role's needs weigh
    more than the résumé)."""
    if not context_text and not jd_text:
        return 0
    words: set[str] = set()
    for topic in problem.get("topics") or []:
        if topic in _GENERIC_TOPICS:
            continue
        words.update(TOPIC_KEYWORDS.get(topic, [topic.replace("_", " ")]))
    jd = (jd_text or "").lower()
    return sum((2 if w in jd else 0) + (1 if w in context_text else 0) for w in words)


# ── experience deep dive ─────────────────────────────────────────────────────
DEEP_DIVE_KEY_POINTS: list[dict[str, Any]] = [
    {"id": "own_decisions", "point": "Their own technical decisions, not the team's", "keywords": ["i decided", "i chose", "i designed", "i built", "i wrote", "i proposed", "i led", "my decision", "i pushed"], "probe": "Which of those decisions did you make yourself, and why?"},
    {"id": "alternatives", "point": "Alternatives considered and trade-offs", "keywords": ["instead of", "alternative", "trade-off", "tradeoff", "versus", " vs ", "considered", "rather than", "pros and cons"], "probe": "What alternatives did you consider, and why did you rule them out?"},
    {"id": "numbers", "point": "Scale and results in numbers", "keywords": ["%", "per second", "per day", "million", "thousand", "ms", "latency", "throughput", "reduced", "increased", "requests"], "probe": "What did the numbers look like — scale, latency, or the improvement you measured?"},
    {"id": "failure", "point": "Something that went wrong and how they handled it", "keywords": ["broke", "outage", "incident", "bug", "failed", "went wrong", "rollback", "postmortem", "mistake"], "probe": "What went wrong along the way, and how did you deal with it?"},
    {"id": "reflection", "point": "What they would change now", "keywords": ["differently", "in hindsight", "next time", "would change", "learned", "learnt", "regret"], "probe": "If you built it again today, what would you change?"},
]

GENERIC_DEEP_DIVE = {
    "statement": "I'd like to go deep on one piece of your own work. Pick the technical project you're proudest of, and walk me through what it did and what you personally built.",
    "follow_ups": [
        # `coveredIf`: phrases that show the candidate already answered this
        # follow-up on their own, so Buddy does not ask it (improved mode). `min`
        # is how many distinct phrases one answer must contain.
        {"id": "dd1", "spoken": "What was the hardest technical problem in it, and how did you solve it?", "escalation": 1,
         "coveredIf": {"keywords": ["hardest", "toughest", "most difficult", "biggest challenge", "trickiest"], "min": 1}},
        {"id": "dd2", "spoken": "How did you know it was working well in production?", "escalation": 1,
         "coveredIf": {"keywords": ["in production", "monitor", "dashboard", "alert", "p99", "p95", "fell from", "dropped from", "went from", "tracked", "per week", "metric"], "min": 2}},
        {"id": "dd3", "spoken": "If the load grew ten times, what would break first?", "escalation": 2,
         "coveredIf": {"keywords": ["ten times", "10x", "10 times", "times the load", "times the traffic", "break first", "bottleneck"], "min": 1}},
    ],
}


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.;])\s+", text or "") if x.strip()]


def _claim_sentence(description: str) -> Optional[str]:
    """The most concrete thing the candidate claims to have built: a sentence
    starting with an action verb, preferring ones that name a technology."""
    best, best_score = None, -1
    for sent in _sentences(description):
        first = sent.split()[0].lower().rstrip(",") if sent.split() else ""
        if first not in _VERBS:
            continue
        score = 1 + len(_TECH.findall(sent)) + (1 if re.search(r"\d", sent) else 0)
        if first in ("designed", "built", "architected", "led", "created"):
            score += 1
        if score > best_score:
            best, best_score = sent.rstrip(".;"), score
    return best


def _experience_score(exp: dict[str, Any], index: int, jd: str) -> float:
    desc = f"{exp.get('title', '')} {exp.get('description', '')}".lower()
    overlap = len({m.lower() for m in _TECH.findall(desc)} & {m.lower() for m in _TECH.findall(jd or "")})
    current = 1.0 if not exp.get("ends_at") else 0.0
    return overlap * 2 + current + (1.0 if exp.get("description") else -5.0) - index * 0.5


_PLACEHOLDER_EMPLOYER_RE = re.compile(
    r"^\s*(?:fictional\b.*|confidential\b.*|undisclosed\b.*|stealth\b.*|n/?a|none|unknown|company|"
    r"(?:current|previous|earlier) employer\b.*)\s*$", re.IGNORECASE)


def _spoken_role(title: str, company: str, current: bool = True) -> str:
    """'you're a staff software engineer at Acme' / 'you were a data engineer'."""
    title = re.sub(r"\s+", " ", title or "").strip().rstrip(".")
    company = re.sub(r"\s+", " ", company or "").strip()
    if company and _PLACEHOLDER_EMPLOYER_RE.match(company):
        company = ""
    verb = "you're" if current else "you were"
    if not title:
        return f"{verb} at {company}" if company else "you list a recent role"
    words = title.split(" ")
    title_case = sum(1 for w in words if w[:1].isupper()) >= max(2, len(words) - 1)
    first = words[0]
    if not title_case and first[:1].isupper() and first[1:] == first[1:].lower():
        words[0] = first[0].lower() + first[1:]  # sentence case: "Backend developer..." -> "backend developer..."
    title = " ".join(words)
    first = words[0]
    if len(first) > 1 and first.isupper():  # an acronym is read letter by letter: "an ML engineer", "a QA lead"
        article = "an" if first[0] in "AEFHILMNORSX" else "a"
    else:
        article = "an" if title[:1].lower() in "aeiou" else "a"
    return f"{verb} {article} {title}" + (f" at {company}" if company else "")


def deep_dive_problem(context: CandidateContext, section_id: str) -> dict[str, Any]:
    """Inline (not bank) problem for an experience deep dive, built from the
    candidate's most relevant recent role."""
    exps = [e for e in context.experiences if e.get("company") or e.get("title")]
    if exps:
        ranked = sorted(enumerate(exps), key=lambda ie: -_experience_score(ie[1], ie[0], context.job_description))
        exp = ranked[0][1]
    else:
        exp = None
    follow_ups = [dict(f) for f in GENERIC_DEEP_DIVE["follow_ups"]]
    if exp is None:
        statement, title = GENERIC_DEEP_DIVE["statement"], "Experience deep dive"
    else:
        role = " ".join(x for x in [str(exp.get("title") or "").split(",")[0], "at", str(exp.get("company") or "")] if x).strip()
        title = f"Deep dive: {role}"
        statement = (
            f"I'd like to go deep on one piece of your own work. On your resume you're {role}. "
            "Pick the most technically interesting thing you built there and walk me through it, including the parts you personally owned."
        )
        from buddy.config import get_properties

        if get_properties().improved:
            # Local fix: "you're Staff Software Engineer at" (no article, and a
            # dangling "at" with no employer); a placeholder employer
            # ("Confidential", "Fictional Current Employer") is not read out.
            spoken_role = _spoken_role(str(exp.get("title") or "").split(",")[0], str(exp.get("company") or ""),
                                       current=not exp.get("ends_at"))
            statement = (
                f"I'd like to go deep on one piece of your own work. On your resume {spoken_role}. "
                "Pick the most technically interesting thing you built there and walk me through it, including the parts you personally owned."
            )
        claim = _claim_sentence(str(exp.get("description") or ""))
        if claim:
            phrase = claim[0].lower() + claim[1:]
            follow_ups.insert(0, {"id": "dd_claim", "spoken": f"You mention you {phrase}. How did that work, and why did you build it that way?", "escalation": 1})
    return {
        "id": f"deep_dive_{section_id}",
        "kind": "deep_dive",
        "title": title,
        "statement": statement,
        "constraints": [],
        "examples": [],
        "difficulty": 3,
        "topics": ["experience"],
        "levels": [],
        "expectedMinutes": 10,
        "optimalComplexity": {},
        "clarifications": [],
        "hintLadder": [],
        "followUps": follow_ups,
        "rubricAnchors": {},
        "pitfalls": [],
        "signature": {},
        "starterCode": {},
        "referenceSolution": {},
        "extra": {"keyPoints": DEEP_DIVE_KEY_POINTS, "source": "resume", "company": (exp or {}).get("company")},
        "status": "approved",
        "exposureCount": 0,
    }


# ── complexity ───────────────────────────────────────────────────────────────
_RANKS = [
    (re.compile(r"o\s*\(\s*1\s*\)|constant|o of (one|1)\b", re.I), 0),
    (re.compile(r"o\s*\(\s*log\s*n\s*\)|logarithmic", re.I), 1),
    (re.compile(r"o\s*\(\s*n\s*\*?\s*log\s*n\s*\)|n log n", re.I), 3),
    (re.compile(r"o\s*\(\s*(n|m|k|v|n\s*\+\s*\w+|r\s*[x×*]\s*c|n\s*[·*x]\s*l(\s*[·*x]\s*26)?)\s*\)|linear|o of n\b", re.I), 2),
    (re.compile(r"o\s*\(\s*n\s*(\^|\*\*)\s*2\s*\)|n squared|quadratic|o\s*\(\s*n\s*\*\s*n\s*\)", re.I), 4),
    (re.compile(r"o\s*\(\s*n\s*(\^|\*\*)\s*3\s*\)|cubic", re.I), 5),
    (re.compile(r"o\s*\(\s*2\s*(\^|\*\*)\s*n\s*\)|exponential", re.I), 6),
]


def complexity_rank(text: Optional[str]) -> Optional[int]:
    """Rank of the first time complexity mentioned (0 = O(1) … 6 = O(2^n))."""
    if not text:
        return None
    t = text.lower().split("space")[0]  # time complexity comes first in practice
    hits = []
    for pattern, rank in _RANKS:
        m = pattern.search(t)
        if m:
            hits.append((m.start(), rank))
    return min(hits)[1] if hits else None


def meets_optimal(stated: Optional[str], optimal_time: Optional[str]) -> Optional[bool]:
    a, b = complexity_rank(stated), complexity_rank(optimal_time)
    if a is None or b is None:
        return None
    return a <= b
