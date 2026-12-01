"""Fixed-seed input generators for the in-interview brain parity tests.

Texts deliberately mix the traps that separate JS from Python string handling:
JS-only whitespace (U+FEFF), Python-only whitespace (\\x1c-\\x1f, \\x85),
NBSP / U+2028 / ideographic space, astral characters (UTF-16 length 2), non-ASCII
letters that JS's `i` flag folds (é/É, σ/ς/Σ) and ones it must not (ſ, K),
em/en dashes, quotes and the trigger phrases each module looks for.
"""
from __future__ import annotations

import random

WS = [" ", " ", " ", "  ", "\t", "\n", "\u00a0", "\u2028", "\u3000", "\ufeff", "\x1c", "\x85", "\u2003"]
PUNCT = [",", ".", "!", "?", "—", "–", "-", ":", ";", "'", '"', "…", "(", ")", "[", "]"]
ODD = ["é", "É", "ß", "ſ", "K", "İ", "ı", "σ", "ς", "Σ", "😀", "𝒜", "Ö", "ö", "ﬁ", "Ⅻ", "ǅ"]

WORDS = (
    "the a I we you it my our team was is and so but then to of in on for with by at from "
    "built led owned shipped designed migrated scaled reduced improved launched managed "
    "Kafka React Node.js node.js nodejs Next.js GPT-4 gpt-4 scikit-learn Spring Boot "
    "AWS aws GCP Redis redis PostgreSQL Power BI Excel VBA dbt DBT REST rest gRPC Vue.js "
    "Netflix Razorpay Société Générale Zürich München Bogotá São Paulo Paris London Pune "
    "latency throughput users customers requests MAU DAU QPS RPS downloads million k M "
    "40% 35% 2.5% 12M 3.5k 2 million 10 users 99.9% 1,000 "
    "repeat confused hmm um uh uhm come again sorry can you give me a moment espera ruko "
    "[inaudible] (inaudible) [music] [noise] wait hold on please "
    "great answer perfect answer thank you for sharing thanks you so much for sharing that "
    "that's very helpful that is very helpful prove approve proved Prove PROVE "
    "do you actually did you actually how do I know can you verify did you really do you really "
    "you mentioned you brought up that ties back circling back to that connects "
    "almost done one more question just one more thing two more questions moving on next "
    "halfway there we're about halfway let's move to the next section one quick question "
    "Got it OK Ok ok Right right So so Hmm I see Makes sense Understood That helps "
    "Okay Sure Yes yeah Hello Hi Thanks currently home office remote "
    "{{name}} [placeholder text here] [short] "
).split()


def rand_text(rng: random.Random, max_words: int = 14, ws: bool = True, odd: bool = True) -> str:
    n = rng.randint(0, max_words)
    parts: list[str] = []
    for i in range(n):
        r = rng.random()
        if r < 0.08 and odd:
            tok = rng.choice(ODD)
        elif r < 0.18:
            tok = rng.choice(PUNCT)
        else:
            tok = rng.choice(WORDS)
            c = rng.random()
            if c < 0.1:
                tok = tok.upper()
            elif c < 0.2:
                tok = tok.capitalize()
        parts.append(tok)
        if i < n - 1:
            parts.append(rng.choice(WS) if (ws and rng.random() < 0.25) else " ")
    s = "".join(parts)
    if ws and rng.random() < 0.3:
        s = rng.choice(WS) + s
    if ws and rng.random() < 0.3:
        s = s + rng.choice(WS)
    return s


def maybe(rng: random.Random, value, p_none: float = 0.15):
    return None if rng.random() < p_none else value
