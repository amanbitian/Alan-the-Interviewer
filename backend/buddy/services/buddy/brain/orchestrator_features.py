"""Port of brain/OrchestratorFeatures.ts — pv2.6 orchestrator feature helpers
(brain handoff §5.3–§5.4, §5.2).

Pure functions only — no DI, no DB, no LLM calls — so they are unit-testable
without the DB harness. Ports of the brain repo's orchestrator_features.py
helpers:

  - MentionsExtractor  → extract_mentions / merge_mentions / render_mentions_block
  - recallAwareAckDetector → acknowledgement_contains_recall
  - stripLegacyProgressArtifacts → strip_legacy_progress_artifacts

The LowContentCounter from the handoff is intentionally NOT ported — the
brain team dropped it (it was a workaround for a recording issue that no
longer reproduces; LOW_CONTENT_THRESHOLD is disregarded).
"""
from __future__ import annotations

import re
from typing import Iterable, Optional, Sequence

from buddy.services.buddy.brain._js_compat import js_ci_literal, js_regex, js_trim, js_trim_start, utf16_len

# Distinctive tech-term vocabulary the mentions extractor recognises
# (handoff §5.3). Matched case-insensitively on word boundaries; the
# canonical casing below is what gets stored / rendered back to M4.
# Deliberately a curated list, not an open-ended NER pass — the goal is
# recall-worthy, unambiguous terms only (matching "go" or "c" would flood
# the block with false positives).
TECH_VOCAB: tuple[str, ...] = (
    "React",
    "Next.js",
    "Node.js",
    "Express",
    "MERN",
    "TypeScript",
    "JavaScript",
    "Python",
    "Django",
    "Flask",
    "FastAPI",
    "Java",
    "Spring Boot",
    "Kotlin",
    "Swift",
    "GraphQL",
    "REST",
    "gRPC",
    "Kubernetes",
    "Docker",
    "Terraform",
    "Ansible",
    "Jenkins",
    "AWS",
    "GCP",
    "Azure",
    "Kafka",
    "RabbitMQ",
    "Redis",
    "MongoDB",
    "PostgreSQL",
    "MySQL",
    "DynamoDB",
    "Cassandra",
    "Elasticsearch",
    "Redshift",
    "Snowflake",
    "BigQuery",
    "Airflow",
    "Spark",
    "Hadoop",
    "Flink",
    "dbt",
    "PyTorch",
    "TensorFlow",
    "scikit-learn",
    "LangChain",
    "OpenAI",
    "GPT-4",
    "Claude",
    "Gemini",
    "Llama",
    "Hugging Face",
    "Razorpay",
    "Stripe",
    "Kubeflow",
    "Grafana",
    "Prometheus",
    "Datadog",
    "Selenium",
    "Cypress",
    "Playwright",
    "Vue.js",
    "Angular",
    "Svelte",
    "Flutter",
    "React Native",
    "Webpack",
    "Vite",
    "Tailwind",
    "Figma",
    "Jira",
    "Salesforce",
    "SAP",
    "Tableau",
    "Power BI",
    "Looker",
    "Excel VBA",
)

# Lowercased lookup used to categorise stored mentions back into "Tech".
TECH_VOCAB_SET: frozenset[str] = frozenset(t.lower() for t in TECH_VOCAB)


def _vocab_pattern(term: str) -> "re.Pattern[str]":
    """Word-ish boundary matcher for a vocab term. `\\b` alone breaks on terms
    with dots ("Node.js") and hyphens ("GPT-4", "scikit-learn"), so we use
    custom boundaries: not preceded/followed by a word char or dot — "node.js"
    matches, "unode.jsx" does not, and plain "node" does NOT match "Node.js"
    (a separate "Node" entry is deliberately absent — too ambiguous)."""
    # `new RegExp(`(?<![\\w.])${escaped}(?![\\w.-])`, 'i')` — the escaped term
    # is a literal, matched with JS's non-`u` `i` folding (js_ci_literal), and
    # `\w` is ASCII as in JS.
    return re.compile(rf"(?<![A-Za-z0-9_.]){js_ci_literal(term)}(?![A-Za-z0-9_.\-])")


# Metric-phrase extractor: percentages with a short trailing qualifier
# ("40% latency reduction", "reduced deployment time by 35%") and
# magnitude+audience figures ("12M MAU", "2 million users"). Phrases are
# kept short (≤ 4 words after the number) so the mentions block stays a
# compact recall index, not a transcript quote.
METRIC_PATTERNS: tuple["re.Pattern[str]", ...] = (
    # "40% latency reduction" / "35% improvement" — % followed by ≤3 words.
    js_regex(r"\d+(?:\.\d+)?\s*%(?:\s+[a-z][a-z-]*){0,3}", "gi"),
    # "12M MAU", "3.5k requests", "2 million users".
    js_regex(
        r"\d+(?:\.\d+)?\s*(?:[kKmMbB]|million|billion|thousand)\+?\s*"
        r"(?:MAU|DAU|users|customers|requests|transactions|QPS|RPS|downloads)",
        "gi",
    ),
)
_WS_RUN = js_regex(r"\s+", "g")
_ALL_LOWER = js_regex(r"^[a-z]+$")
_DIGIT = js_regex(r"\d")


def extract_mentions(answer: Optional[str], employer_names: Sequence[str] = ()) -> list[str]:
    """Extract recall-worthy mentions from one candidate answer.

    :param answer:         raw candidate answer text
    :param employer_names: employer anchors from the plan (stage targetClaims) —
                           matched case-insensitively as whole phrases
    :returns:              deduped canonical mention strings found in THIS answer
    """
    text = js_trim(answer if answer is not None else "")
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def push(mention: str) -> None:
        key = mention.lower()
        if key not in seen:
            seen.add(key)
            found.append(mention)

    for term in TECH_VOCAB:
        if _vocab_pattern(term).search(text):
            push(term)
    for employer in employer_names or ():
        name = js_trim(employer if employer is not None else "")
        # Skip empty / degenerate anchors ("roleCredibility", single letters).
        if utf16_len(name) < 3 or _ALL_LOWER.search(name):
            continue
        if _vocab_pattern(name).search(text):
            push(name)
    for pattern in METRIC_PATTERNS:
        for match in pattern.finditer(text):
            push(js_trim(_WS_RUN.sub(" ", match.group(0))))
            if len(found) > 32:
                break  # pathological-input guard
    return found


# Hard cap on stored mentions — the block is a recall index, not a log.
MAX_STORED_MENTIONS = 64


def merge_mentions(existing: Optional[list[str]], found: Iterable[str]) -> list[str]:
    """Append newly-found mentions to the persisted list, case-insensitively
    deduped, capped at MAX_STORED_MENTIONS (oldest kept — early-interview
    mentions are the ones later stages call back to)."""
    merged = list(existing if existing is not None else [])
    seen = {m.lower() for m in merged}
    for mention in found:
        if len(merged) >= MAX_STORED_MENTIONS:
            break
        key = mention.lower()
        if key not in seen:
            seen.add(key)
            merged.append(mention)
    return merged


def _is_metric_mention(mention: str) -> bool:
    """True when the stored mention looks like a metric phrase."""
    return _DIGIT.search(mention) is not None


def render_mentions_block(mentions: Optional[list[str]]) -> Optional[str]:
    """Render the persisted mentions into the compact `mentionsBlock` string M4
    receives on every call (handoff §5.3 shape). Returns None when there is
    nothing to render so the caller can omit the field entirely.

      Prior mentions:
        Tech: kafka, react, node.js
        Employers: netflix, razorpay
        Metrics: 40% latency reduction, 12M MAU
    """
    all_mentions = mentions if mentions is not None else []
    if len(all_mentions) == 0:
        return None
    tech: list[str] = []
    metrics: list[str] = []
    employers: list[str] = []
    for mention in all_mentions:
        if mention.lower() in TECH_VOCAB_SET:
            tech.append(mention)
        elif _is_metric_mention(mention):
            metrics.append(mention)
        else:
            employers.append(mention)
    lines = ["Prior mentions:"]
    if tech:
        lines.append(f"  Tech: {', '.join(tech)}")
    if employers:
        lines.append(f"  Employers: {', '.join(employers)}")
    if metrics:
        lines.append(f"  Metrics: {', '.join(metrics)}")
    return "\n".join(lines) if len(lines) > 1 else None


# pv2.6 verbal-recall detector (handoff §5.4). Fires when an emitted
# acknowledgement verbally references a prior candidate mention — the
# orchestrator latches state.recall_aware_ack_used the first time this returns
# true, and M4 receives the flag as `recallAwareAcknowledgementUsed` so it
# stops biasing toward recall acks once the per-interview quota is met.
RECALL_PATTERNS: tuple["re.Pattern[str]", ...] = tuple(
    js_regex(p, "i")
    for p in (
        r"you mentioned",
        r"you brought up",
        r"that ties back",
        r"you said earlier",
        r"you noted",
        r"circling back to",
        r"coming back to what you said",
        r"that connects",
        r"from your earlier answer",
        r"you described earlier",
    )
)


def acknowledgement_contains_recall(ack: Optional[str]) -> bool:
    if not ack:
        return False
    return any(rx.search(ack) for rx in RECALL_PATTERNS)


# pv2.6 composition safety net (handoff §5.2). M1 pv2.6 §15 forbids
# deterministic progress/count phrases inside primaryQuestion, but plans
# generated under older prompts are persisted per session — a mid-rollout
# interview can still replay "Almost done — one more question. …" from its
# cached plan. Strip LEADING artifacts only (never mid-question text, which
# could mangle a legitimate question), repeatedly, until none match.
#
# Deliberately NOT stripped: "Before we wrap up, …" (allowed on closing per
# M1 §15) and soft transitions like "To place the timeline clearly, …".
LEGACY_PROGRESS_PREFIXES: tuple["re.Pattern[str]", ...] = tuple(
    js_regex(p, "i")
    for p in (
        r"^\s*almost done(?: now)?\s*[—–\-,.!:]*\s*",
        r"^\s*(?:just\s+)?one more(?: quick)?(?: question| thing)?\s*[—–\-,.!:]*\s*",
        r"^\s*two more(?: questions| areas)?[^.?!]*[.!]\s*",
        r"^\s*we'?re about halfway(?: through)?[^.?!]*[.!]\s*",
        r"^\s*halfway (?:there|through)\s*[—–\-,.!:]*\s*",
        r"^\s*moving on\s*[—–\-,.!:]*\s*",
        r"^\s*one quick(?: timeline)? question\s*[—–\-,.!:]*\s*",
        r"^\s*let'?s move to the next (?:section|question|topic)\s*[.!]\s*",
        r"^\s*next[,:]\s+",
    )
)


def strip_legacy_progress_artifacts(text: Optional[str]) -> str:
    original = js_trim(text if text is not None else "")
    result = original
    changed = True
    # Stacked prefixes ("Almost done — one more — one quick timeline
    # question. …") strip one layer per pass.
    while changed and len(result) > 0:
        changed = False
        for rx in LEGACY_PROGRESS_PREFIXES:
            nxt = rx.sub("", result, count=1)
            if nxt != result:
                result = js_trim_start(nxt)
                changed = True
    # Never strip a question down to nothing — if the artifacts WERE the whole
    # text (degenerate cached plan), keep the original rather than emit "".
    return result if len(result) > 0 else original
