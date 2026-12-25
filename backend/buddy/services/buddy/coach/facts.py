"""The fact list: what Buddy may say about a person, each line with its source.

Plain rules read the resume, the job description and the finished interviews. A resume line is a reason to ask, never a
proof: only an answer that scored well is "shown". `grounded` checks a sentence before Buddy says it. Pure code, no
model and no database (store.py keeps the facts).

A fact: {"kind": skill|project|number|role|story, "text", "source": resume|jd|interview|person, "sourceLine",
"status": written|said|shown|disputed|corrected, "concept"}.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from buddy.services.buddy.blueprint import inputs
from buddy.services.buddy.coach import concepts

Fact = dict[str, Any]
GOOD = 3.5                 # from this score on, an answer shows a skill
MAX_SAID = 2               # sentences kept from one answer
CAN = {"explain": "Can explain", "build": "Can build", "fix": "Can find faults in", "choose": "Can compare options for",
       "run": "Can run in real use", concepts.STORY: "Has a real example of"}


def fact(kind: str, text: str, source: str, line: str, status: str, concept: Optional[str] = None) -> Fact:
    return {"kind": kind, "text": re.sub(r"\s+", " ", text).strip()[:600], "source": source,
            "sourceLine": re.sub(r"\s+", " ", line).strip()[:600], "status": status, "concept": concept or ""}


# ── reading ──────────────────────────────────────────────────────────────────
def from_resume(text: str) -> list[Fact]:
    """Work lines, the numbers in them, and the skills with the line that names them."""
    numbers = set(inputs.claims(text))
    out = [fact("number" if line in numbers else "project", line, "resume", line, "written", concepts.find(line))
           for line in inputs.usable_lines(text)]
    return out + [fact("skill", x["skill"], "resume", x["line"], "written", concepts.find(x["skill"])) for x in inputs.resume_skills(text)]


def from_jd(text: str) -> list[Fact]:
    """What the job asks for. This says nothing about the person, so `grounded` never lets it carry a "you built"."""
    out = [fact("role", title, "jd", title, "written") for title in inputs.jd_titles(text)[:1]] if text else []
    return out + [fact("skill", x["requirement"], "jd", x["line"], "written", concepts.find(x["requirement"])) for x in inputs.requirements(text)]


# "I chose the retry design alone." What somebody only thought, wanted or liked is not something they did.
_DID = re.compile(
    r"^(?:(?:so|and|then|well|yes|okay|but|there|first|later|in the end|at first)\b,?\s+)*"
    r"I\s+(?:(?:also|then|first|personally|mostly|mainly|later|finally|even)\s+)*"
    r"(?P<verb>built|led|wrote|ran|drove|made|taught|grew|cut|sold|set|began|took|shipped|brought|chose|found|rebuilt|rewrote|spoke|told|"
    r"[a-z]{2,}ed)\b", re.I)
_ONLY_FELT = {"wanted", "needed", "liked", "hoped", "wished", "noticed", "realised", "realized", "guessed", "assumed", "learned", "decided",
              "tried", "agreed", "disagreed", "felt", "mentioned", "supposed", "used", "preferred", "expected", "remembered", "enjoyed", "worried"}
# Buddy never keeps anything about health, family, belief or mood.
_PRIVATE = re.compile(
    r"\b(?:health|ill(?:ness)?|sick|hospital|doctor|surgery|depress\w*|anxi\w*|burn(?:ed|t)?[- ]?out|therap\w*|pregnan\w*|wife|husband|partner|"
    r"girlfriend|boyfriend|married|divorc\w*|child(?:ren)?|kids?|baby|mother|father|parents?|brother|sister|family|died|death|funeral|"
    r"relig\w*|church|mosque|temple|pray\w*|politic\w*|visa|salary|crying|cried)\b", re.I)


def own_statements(text: str) -> list[str]:
    """Sentences in which the person says what they did themselves."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text or ""):
        found = _DID.match(sentence.strip())
        if found and found["verb"].lower() not in _ONLY_FELT and 5 <= len(sentence.split()) <= 40 and not _PRIVATE.search(sentence):
            out.append(sentence.strip())
    return out


_DENIED = re.compile(r"\bI (?:never|didn['’]?t|did not) (?:actually |really )?(?:do|did|build|built|make|made|work(?:ed)? on|use|used) (?:that|this|it|those)\b", re.I)


def denies(text: str) -> bool:
    """ "I never did that." Only a short, clear sentence counts, because the fact is then removed."""
    return any(_DENIED.search(sentence) and len(sentence.split()) <= 12 for sentence in re.split(r"(?<=[.!?])\s+", text or ""))


def from_interview(answers: Iterable[dict[str, Any]]) -> list[Fact]:
    """`answers` = the scored questions as `store.answers_of` gives them."""
    out: list[Fact] = []
    for item in answers:
        if item["section"] in ("projects", "behaviour"):
            said = [line for text in item["texts"] for line in own_statements(text)]
            out += [fact("project", line, "interview", line, "said", item["concept"]) for line in said[:MAX_SAID]]
            if said and sum(len(text.split()) for text in item["texts"]) >= 25:
                # The same project told again has the same text, so it is one story told twice.
                out.append(fact("story", item["resumeLine"] or said[0], "interview", item["asked"], "said", item["concept"]))
        good = item["score"] is not None and item["score"] >= GOOD and item["hints"] <= 1 and not item["explained"]
        if good and item["concept"] and item["quote"] and item["mode"] != "learn" and not _PRIVATE.search(item["quote"]):
            family = CAN.get(item["family"], CAN["explain"])
            out.append(fact("skill", f"{family}: {concepts.label(item['concept'])}", "interview", item["quote"], "shown", item["concept"]))
    return out


# ── checking a sentence ──────────────────────────────────────────────────────
_ABOUT_THEM = re.compile(
    r"\byou(?:['’]ve| have)? (?:also |once |recently |first )?(?:built|led|wrote|ran|made|chose|worked|designed|created|managed|launched|shipped|"
    r"used|moved|cut|set up|started|owned|taught|told me|said|mentioned|explained|showed|developed|improved|reduced|increased|migrated)\b"
    r"|\b(?:when|while) you (?:were|worked)\b"
    r"|\byour (?:\w+ ){0,3}(?:model|service|system|app|project|team|resume|tool|platform|pipeline|dashboard|product|bot|work at|time at|job at|company)\b", re.I)
# "Suppose your churn model gets ten times more data" says nothing about the past.
_SUPPOSE = re.compile(r"\b(?:suppose|imagine|let['’]?s say|say that|assume|pretend|what if|if you)\b", re.I)


def grounded(text: str, facts: Iterable[Any]) -> bool:
    """True when every name and number in `text` has a source, and every "you built" is about something in the list.
    `facts` = facts of this module, or plain lines."""
    from buddy.services.buddy.blueprint import checks, report

    known, own = [], []
    for item in facts:
        if isinstance(item, str):
            known.append(item)
            own.append(item)
        elif item.get("status") != "old":
            line = f"{item.get('text', '')}. {item.get('sourceLine', '')}"
            known.append(line)
            if item.get("source") != "jd":
                own.append(line)
    everything = "\n".join(known)
    for sentence in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        if not sentence:
            continue
        # The words a "Suppose..." question starts with are not names.
        if report._unknown_name(sentence, f"{everything}\nsuppose imagine pretend assume picture"):
            return False
        if _SUPPOSE.search(sentence):
            continue  # "Suppose you get ten times more data" may bring its own numbers, but no names
        if not report._amounts(sentence) - {"1", "0"} <= report._amounts(everything):
            return False
        if _ABOUT_THEM.search(sentence):
            about = checks.rare_words(sentence) - checks.rare_words("explained told resume")
            if not any(about & checks.rare_words(line) for line in own):
                return False
    return True
