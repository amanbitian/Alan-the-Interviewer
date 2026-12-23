"""Parity: brain/OrchestratorFeatures.ts vs orchestrator_features.py.

Every exported function on fixed-seed random inputs plus edge cases (JS vs
Python whitespace, case folding of non-ASCII employer names, UTF-16 lengths,
the 32-mention guard, the 64 cap, stacked legacy prefixes).
"""
import random

from buddy.services.buddy.brain.orchestrator_features import (
    TECH_VOCAB,
    acknowledgement_contains_recall,
    extract_mentions,
    merge_mentions,
    render_mentions_block,
    strip_legacy_progress_artifacts,
)
from tests.parity.ts_bridge import normalize, requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import ODD, WS, rand_text

EMPLOYERS = [
    "Netflix", "Razorpay", "Société Générale", "SOCIÉTÉ GÉNÉRALE", "Zürich Insurance", "Acme (India) Pvt. Ltd.",
    "roleCredibility", "ab", "", "  Stripe  ", "AT&T", "C++ Labs", "ſtripe", "Kelvin", "Ωmega", "σigma", "Σigma",
    "😀 Labs", "Ab", "x.y", "Node", "big-co", "foo$bar", "[weird]", "naïve", "NAÏVE", "İstanbul Ltd",
]


def _answers(rng: random.Random, n: int) -> list:
    out = [
        "",
        "   ",
        "\ufeff",
        "We cut latency by 40% latency reduction across 12M MAU and 2 million users",
        "I used Node.js, node.js, NODE.JS and unode.jsx and nodejs plus Next.js.",
        "GPT-4 GPT-4o gpt-4-turbo scikit-learn scikit-learner Spring Boot spring  boot",
        "Worked at Société Générale and société générale, then SOCIETE GENERALE",
        "ſtripe Stripe Kafka Kafka",  # long-s / Kelvin sign must NOT fold to ASCII
        " ".join(f"{i}% better" for i in range(60)),  # >32 guard
        "3.5k requests and 99.9%\u00a0uptime gains, 7 billion\u2028downloads",
        "Built it at Netflix; then Razorpay. Also Zürich Insurance in zürich insurance.",
    ]
    for _ in range(n):
        s = rand_text(rng, max_words=40)
        if rng.random() < 0.5:
            s += " " + rng.choice(TECH_VOCAB) + rng.choice(["", ".", "x", "-", " "]) + rand_text(rng, 4)
        if rng.random() < 0.4:
            s += f" {rng.randint(0, 999)}{rng.choice(['', '.5'])}{rng.choice(WS)}{rng.choice(['%', 'M', 'k', ' million'])}"
            s += rng.choice([" users", " MAU", " latency reduction drop", " faster than", ""])
        if rng.random() < 0.3:
            s += " " + rng.choice(EMPLOYERS) + rng.choice(ODD + [""])
        out.append(s)
    return out


@requires_ts
def test_extract_mentions():
    rng = random.Random(101)
    cases = []
    for a in _answers(rng, 600):
        emps = rng.sample(EMPLOYERS, rng.randint(0, 6))
        cases.append([a, emps])
    cases.append([None, []])
    cases.append(["Kafka", []])
    ts = ts_eval_batch("(m, a, e) => m.OrchestratorFeatures.extractMentions(a, e)", cases)
    bad = [(c, extract_mentions(*c), t) for c, t in zip(cases, ts) if normalize(extract_mentions(*c)) != t]
    assert not bad, bad[:3]
    assert len(cases) > 600


@requires_ts
def test_merge_and_render_mentions():
    rng = random.Random(102)
    pool = list(TECH_VOCAB) + ["40% latency reduction", "12M MAU", "Netflix", "netflix", "KAFKA", "Société", "2 million users"]
    merge_cases, render_cases = [], []
    for _ in range(400):
        existing = None if rng.random() < 0.1 else [rng.choice(pool) for _ in range(rng.randint(0, 70))]
        found = [rng.choice(pool) for _ in range(rng.randint(0, 20))]
        merge_cases.append([existing, found])
        render_cases.append([existing])
    render_cases += [[None], [[]], [["Kafka"]], [["99%"]], [["Netflix"]]]
    ts_m = ts_eval_batch("(m, a, b) => m.OrchestratorFeatures.mergeMentions(a, b)", merge_cases)
    ts_r = ts_eval_batch("(m, a) => m.OrchestratorFeatures.renderMentionsBlock(a)", render_cases)
    for c, t in zip(merge_cases, ts_m):
        assert normalize(merge_mentions(*c)) == t, c
    for c, t in zip(render_cases, ts_r):
        assert normalize(render_mentions_block(*c)) == t, c


@requires_ts
def test_recall_and_legacy_prefix_strip():
    rng = random.Random(103)
    prefixes = [
        "Almost done — ", "almost done now, ", "Just one more quick question: ", "One more thing. ",
        "Two more questions left. ", "We're about halfway through! ", "Halfway there — ", "Moving on, ",
        "One quick timeline question: ", "Let's move to the next section. ", "Next: ", "next, ",
        "Before we wrap up, ", "To place the timeline clearly, ", "\ufeffAlmost done — ", "\x1cMoving on — ",
        "\u00a0Next:\u00a0", "Moving on\n", "MOVING ON!!! ",
    ]
    strip_cases, recall_cases = [], []
    for _ in range(500):
        s = "".join(rng.choice(prefixes) for _ in range(rng.randint(0, 3))) + rand_text(rng, 10)
        strip_cases.append([s])
        recall_cases.append([rng.choice([None, "", s, "You MENTIONED Kafka earlier — that connects.", "you noted"])])
    strip_cases += [[""], ["Almost done —"], ["Next: "], [None]]
    ts_s = ts_eval_batch("(m, a) => m.OrchestratorFeatures.stripLegacyProgressArtifacts(a)", strip_cases)
    ts_r = ts_eval_batch("(m, a) => m.OrchestratorFeatures.acknowledgementContainsRecall(a)", recall_cases)
    for c, t in zip(strip_cases, ts_s):
        assert strip_legacy_progress_artifacts(*c) == t, c
    for c, t in zip(recall_cases, ts_r):
        assert acknowledgement_contains_recall(*c) == t, c
