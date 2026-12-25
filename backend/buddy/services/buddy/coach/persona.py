"""How Buddy talks: one personality, four interviewer styles, and the small talk around the questions.

One file, so every room sounds the same. The personality never changes. A style only changes how Buddy digs: the wording,
and which missing point comes first. It never changes the question, the points, the help, the time or the score.

Two rules keep the small talk honest. A phrase is not used again while it is among the last 30 of its kind, and a line
about the past is spoken only when code finds a source for every name, number and date in it (`checked_line`).
Everything is pure code except the last part, which reads what Buddy remembers.
"""
from __future__ import annotations

import logging
import random
import re
from datetime import date, datetime
from typing import Any, Iterable, Optional, Sequence

from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.brain.bank_probes import _stems, hinted_point
from buddy.timeutil import local_time

logger = logging.getLogger(__name__)

KEEP = 30                    # phrases of one kind that are not used again
MAX_FACTS = 8                # of today's own answers, for a link between two answers
MAX_LINKS = 2                # in one interview
LATER_REMARKS = 2            # about the past, after the greeting, in a Coach interview

# ── personality and styles ───────────────────────────────────────────────────
PERSONALITY = (
    "Who you are: a calm senior colleague who wants them to get the job. Warm, curious, direct, a little dry humour. "
    "Be kind when it goes badly. Never invent a fact, and never claim a human past."
)
STYLES = {
    "mentor": {"label": "Mentor", "help": "Wants to see that you understand it."},
    "senior": {"label": "Senior engineer", "help": "Wants to know how it works."},
    "sceptic": {"label": "Sceptic", "help": "Wants proof."},
    "manager": {"label": "Hiring manager", "help": "Wants your part and the result."},
}
_DIGS = {
    "mentor": "Dig for understanding: how they know it and why it works, such as \"How did you measure that?\"",
    "senior": "Dig into how it works, such as \"Which part gave you most of it?\"",
    "sceptic": "Dig politely for proof, such as \"How do you know it wasn't just a quieter week?\"",
    "manager": "Dig for their own part and the result, such as \"What was your part, and who noticed?\"",
}
_ONLY_WORDS = "This changes your wording only, never the question, the points or the help."
# Which missing points a style asks about first. The senior engineer keeps the order of the question.
_FIRST = {
    "mentor": re.compile(r"\b(?:why|because|understand\w*|explain\w*|mean\w*|reason\w*|know\w*)\b", re.I),
    "sceptic": re.compile(r"\b(?:prove\w*|proof|test\w*|measur\w*|check\w*|compar\w*|numbers?|fail\w*|wrong|sure|evidence)\b", re.I),
    "manager": re.compile(r"\b(?:own|yourself|you|decid\w*|result\w*|people|teams?|users?|customers?|costs?|impact)\b", re.I),
}
# How each company really interviews (company_packs.json), as one of the four styles.
COMPANY_STYLE = {
    "amazon": "manager", "google": "mentor", "meta": "senior", "microsoft": "mentor", "apple": "manager", "netflix": "sceptic",
    "openai": "senior", "anthropic": "senior", "palantir": "senior", "databricks": "senior",
}


def style_text(style: str) -> str:
    """What the prompt says about the style."""
    return f"{_DIGS.get(style, _DIGS['senior'])} {_ONLY_WORDS}"


def style_for(setup: dict, liked: str = "") -> str:
    """The company decides in Real mode. Otherwise the choice on the start form, then the one of the profile (`liked`)."""
    if rules.no_help(setup):
        return COMPANY_STYLE.get(setup.get("company") or "", "senior")
    return next((s for s in (setup.get("interviewerStyle"), liked) if s in STYLES), "senior")


def point_order(style: str, points: Sequence[dict], missing: Iterable[int], budget: int) -> list[int]:
    """The missing points (numbers from 1) in the order to ask them. Core points come first in every style, and a style
    only moves the ones there is time for (`budget`). So all four styles ask about the same points."""
    order = sorted(missing, key=lambda n: (not points[n - 1].get("core", True), n))
    first, wanted = order[: max(0, budget)], _FIRST.get(style)
    if wanted:
        first.sort(key=lambda n: (not points[n - 1].get("core", True),
                                  not wanted.search(f"{points[n - 1]['point']} {points[n - 1]['probe']}")))
    return first + order[max(0, budget):]


# ── phrases ──────────────────────────────────────────────────────────────────
HELLOS = (
    "Hi, I'm Buddy.", "Hello, Buddy here.", "Hi there, I'm Buddy.", "Hello, I'm Buddy. Good to have you here.",
    "Hi, Buddy here. Glad you could make it.", "Hello and welcome, I'm Buddy.", "Welcome, I'm Buddy.", "Hi, it's Buddy.",
    "Hello, it's Buddy. Let's have a good talk.", "Hi, I'm Buddy, and I have some questions for you.", "Hello there, Buddy here.",
    "Hi, Buddy here. Sit back, and we'll begin.", "Hello, I'm Buddy, and I'll be your interviewer.", "Hi, I'm Buddy. Let's get into it.",
    "Welcome. My name is Buddy.", "Hi, my name is Buddy. Nice to talk with you.", "Hello, this is Buddy.",
    "Hi, this is Buddy. Make yourself comfortable.", "Hello, Buddy speaking.", "Hi, Buddy speaking. We can start right away.",
    "Good to see you here. I'm Buddy.", "Hello, I'm Buddy. I'm curious what you will tell me.", "Hi, I'm Buddy. No trick questions, I promise.",
    "Hello, Buddy here. Grab some water, and off we go.", "Hi, I'm Buddy. Let's talk shop.", "Welcome in. Buddy here.",
    "Hello, I'm Buddy. We have some time, so let's use it well.", "Hi, Buddy here. Ready when you are.", "Hello, I'm Buddy. Let's begin.",
    "Hi, I'm Buddy. I ask, you talk. That's the whole trick.", "Hello, it's Buddy here. Good that you came.",
    "Hi, I'm Buddy. Let's see where this goes.", "Welcome, Buddy here. Let's start with something interesting.",
    "Hello, I'm Buddy. The coffee is yours, the questions are mine.",
)
BACK = (
    "Welcome back. Buddy here.", "Good to have you back. It's Buddy.", "Hi again, it's Buddy.", "Hello again. Buddy here.",
    "Welcome back, it's Buddy.", "There you are again. Buddy here.", "Back for more? I like it. Buddy here.", "Hi, Buddy again.",
    "Good to hear from you again. It's Buddy.", "Hello, and welcome back. It's Buddy.",
)
HOW = (
    "Take a moment to think whenever you need it.", "Take your time before you answer.", "A short pause to think is fine.",
    "Think out loud if that helps you.", "If a question isn't clear, just ask me.", "You can ask me to repeat anything.",
    "Silence is fine while you think.", "There's no rush with any answer.", "Ask me if you need something explained in other words.",
    "Real examples are welcome.", "Think first, then talk. I can wait.", "Say so if you need a moment.",
)
NO_HELP = "I can explain a question in other words, but I give no hints in this one."
TRANSITIONS = (
    "Okay.", "Got it.", "Thanks.", "Right.", "All right.", "Thank you.", "Okay, thanks.", "Got it, thanks.", "Let's go on.", "Next.",
    "Let's keep going.", "Moving on.", "Okay, next.", "Let's continue.", "Understood.", "I see.", "Right, thanks.", "Let's move on.",
    "Okay, let's go on.", "Thanks for that.", "Here's the next one.", "On we go.", "Next question.", "Now this.", "Fine, let's go on.",
    "I've got that.", "Good to know.", "Okay, moving on.", "All right, next.", "Noted.", "Thanks, next one.", "I've noted that.",
    "Right, let's continue.", "Okay, one more.",
)
NEW_TOPIC = ("Now something else.", "Let's change the topic.", "Time for another topic.", "Let's turn to something new.", "A different one now.",
             "Let's look at something else.")
CLOSINGS = (
    "Thanks, that is everything from me.", "That's all from my side. Thank you.", "That was my last question. Thanks for your time.",
    "Thank you, we're done.", "And that's it. Thanks for talking with me.", "We've reached the end. Thank you.",
    "That's the end of our talk. Thanks.", "I have no more questions. Thank you.", "Thanks, I have what I need.",
    "That brings us to the end. Thank you.", "Okay, that's a wrap. Thanks.", "We can stop here. Thanks for your answers.",
    "That's everything. Thank you for your time.", "Thanks for the conversation. We're finished.", "All done. Thanks for sticking with it.",
    "I'm out of questions. Thank you.", "Let's leave it there. Thanks.", "That was it. Now you can relax.",
    "Thank you, that's the last one.", "We're through. Thanks for the talk.", "That's it from me. Go and stretch your legs.",
    "Thanks for thinking this through with me.", "And we're done. Thank you.", "Good, that's the end. Thanks.",
    "The interview ends here. Thank you.", "That's all I wanted to ask. Thanks.", "Thank you for your time and your answers.",
    "Okay, that was the last question. Thanks.", "We're at the end. Thanks for being here.", "Thanks, let's finish here.",
    "That's our time well used. Thank you.", "My list is empty. Thanks for your answers.",
)
FEEDBACK_SOON = "Your feedback will be ready in a few minutes."
_SHORT = {"transition": ("Okay.", "Got it.", "Thanks.", "Right.", "All right.", "Thank you.", "Next.")}   # "Keep it short"


def pick(pool: Sequence[str], recent: Sequence[str], rng: random.Random) -> str:
    """One of the pool that is not among the recent ones (oldest first); when all are, the one used longest ago."""
    recent = list(recent)[-KEEP:]
    fresh = [text for text in pool if text not in recent]
    return rng.choice(fresh) if fresh else min(pool, key=lambda text: max(i for i, old in enumerate(recent) if old == text))


def greeting(seed: Any, *, setup: dict, company: str = "", recent: Optional[dict[str, list[str]]] = None, back: bool = False,
             remark: str = "", small_talk: bool = True) -> dict[str, Any]:
    """{"text", "used": {kind: phrase}}: everything before the first question."""
    rng, recent = random.Random(f"{seed}:greeting"), recent or {}
    who = f"This is a practice interview in the style of {company}." if company else ""
    limits = NO_HELP if rules.no_help(setup) else ""
    if not small_talk:
        return {"text": _join("Hi, I'm Buddy.", who, limits), "used": {}}
    hello = pick(HELLOS + BACK * 2 if back else HELLOS, recent.get("hello", ()), rng)
    how = pick(HOW, recent.get("how", ()), rng)
    return {"text": _join(hello, who, remark, limits or how), "used": {"hello": hello, **({} if limits else {"how": how})}}


def transition(seed: Any, recent: Sequence[str] = (), *, new_topic: bool = False, small_talk: bool = True) -> str:
    """A few neutral words between two questions. Never praise: that would tell people how they did."""
    pool = _SHORT["transition"] if not small_talk else TRANSITIONS + NEW_TOPIC if new_topic else TRANSITIONS
    return pick(pool, recent, random.Random(f"{seed}:transition"))


def closing(seed: Any, recent: Sequence[str] = (), *, small_talk: bool = True) -> str:
    return CLOSINGS[0] if not small_talk else pick(CLOSINGS, recent, random.Random(f"{seed}:closing"))


def _join(*parts: str) -> str:
    return " ".join(part.strip() for part in parts if part and part.strip())


# ── no line without a source ─────────────────────────────────────────────────
_NUMBERS = {word: str(n) for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
    "nineteen twenty".split())} | {"thirty": "30", "forty": "40", "fifty": "50", "hundred": "100", "thousand": "1000",
                                   "million": "1000000", "billion": "1000000000", "twice": "2", "dozen": "12", "half": "0.5"}
_WHEN = re.compile(
    r"\b(?:yesterday|earlier today|this morning|last (?:night|week|month|year|time)|a (?:few|couple of) (?:days|weeks|months|years) ago"
    r"|(?:a|an) (?:day|week|month|year) ago|a while ago|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|january|february|march(?= \d)|april|june|july|august|september|october|november|december)\b", re.I)
_TOKEN = re.compile(r"[A-Za-z][\w+#'’.-]*[\w+#]|[A-Za-z]")
_NOT_NAMES = {"i", "i'm", "i'd", "i'll", "i've", "buddy", "ai"}
# Ordinary words that open a sentence. Any other capital letter there is treated as a name, so in doubt a line is left out.
_OPENERS = set((
    "a about after again all am before earlier also an and another any are as ask at back be because but by can could did do does done each even "
    "every everything first for from give go good had has have he hello here hi how i if in instead is it it's its just last let let's "
    "look maybe more most my name next no not nothing now of okay on once one or other our over please real right say she since so some "
    "still such suppose sure take tell thank thanks that that's the their them then there these they they've think this those time to "
    "today together until up was we we'll we're we've welcome well were what what's when where which while who why will with without "
    "would yes yet you you'll you're you've your "
    "got fair fine alright right understood clear noted interesting honest sounds makes back thinking looking building working starting going outside "
    "inside during between across besides both either whether whatever when while because beyond despite once whose"
).split()) | {sentence.split()[0].lower().strip(".,") for phrase in (*HELLOS, *BACK, *HOW, NO_HELP, *CLOSINGS, FEEDBACK_SOON)
              for sentence in re.split(r"(?<=[.!?])\s+", phrase)}


def _numbers(text: str) -> set[str]:
    found = {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", text)}
    return found | {_NUMBERS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBERS}


def _names(text: str) -> set[str]:
    out = set()
    for sentence in re.split(r"(?<=[.!?:])\s+", text):
        for place, match in enumerate(_TOKEN.finditer(sentence)):
            word = match[0].replace("’", "'")
            low = word.lower().removesuffix("'s")
            if word == word.lower() or low in _NOT_NAMES or word.lower() in _NOT_NAMES:
                continue
            if place == 0 and word[1:] == word[1:].lower() and word.lower() in _OPENERS:
                continue
            out.add(low)
    return out


def checked_line(text: str, sources: Iterable[str]) -> bool:
    """True when every name, number and date of the line is in one of the sources. "One" is not a number here."""
    known = " ".join(str(source) for source in sources if source)
    known += " " + known.replace("-", " ")
    words = {w for t in _TOKEN.findall(known) for w in (t.replace("’", "'").lower(), t.replace("’", "'").lower().removesuffix("'s"))}
    dates = {m[0].lower() for m in _WHEN.finditer(known)}
    return (_numbers(text) - {"1"} <= _numbers(known) and _names(text) <= words
            and all(m[0].lower() in dates for m in _WHEN.finditer(text)))


# ── links between today's answers ────────────────────────────────────────────
_DID = re.compile(r"\b(?:i|we|my|our)\b", re.I)
_LINK = re.compile(r"\bearlier\b|\bat the (?:start|beginning)\b|\ba (?:moment|while|few minutes) ago\b|\bin (?:the|your) (?:first|last|other) "
                   r"(?:question|answer)\b|\bbefore (?:that|this) you\b", re.I)


def todays_facts(answers: Iterable[str]) -> list[str]:
    """At most 8 short facts in the person's own words, oldest first: sentences about what they did or measured."""
    found = []
    for number, answer in enumerate(answers):
        mine = []
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join((answer or "").split())):
            size = len(sentence.split())
            if sentence.endswith("?") or not 4 <= size <= 22:
                continue
            weight = 2 * bool(_numbers(sentence) - {"1"}) + bool(_names(sentence)) + bool(_DID.search(sentence))
            if weight >= 2:
                mine.append((weight, sentence))
        # The two that say most about each answer.
        best = sorted(mine, key=lambda x: -x[0])[:2]
        found += [(number, sentence) for weight, sentence in mine if (weight, sentence) in best][:2]
    return [sentence for _, sentence in found[-MAX_FACTS:]]


def links_back(line: str, facts: Iterable[str], here: str = "") -> bool:
    """The line speaks of an earlier answer: it says so, and it shares a word with one that this question does not have."""
    own = _stems(line) - _stems(here)
    return bool(_LINK.search(line)) and any(own & _stems(fact) for fact in facts)


# ── lines about the past ─────────────────────────────────────────────────────
_CAUGHT = ("{When} {label} caught you. Let's have another go.", "{Label} gave you trouble {when}. Today you get another chance.",
           "{When} you got stuck on {label}. Let's look at it again.")
_CAUGHT_LATER = ("This one is about {label} again. That was hard {when}.", "{When} the hard part was {label}. Here it is again.",
                 "Back to {label}, which we also had {when}.")
_SOLID = ("{Label}: that one is solid now.", "You have {label} under control now.")
_DUE = ("It has been some time since we talked about {label}.", "We haven't talked about {label} for some time.")


def spoken_label(label: str) -> str:
    """"Splitting text" → "splitting text", but "KV cache" and "Python basics" stay."""
    first = label.split()[0] if label else ""
    return label if first[1:] != first[1:].lower() or first in ("Python",) else label[:1].lower() + label[1:]


def when_text(day: Any, today: date) -> str:
    day = day.date() if isinstance(day, datetime) else day
    if not isinstance(day, date):
        return ""
    days = (today - day).days
    return ("earlier today" if days <= 0 else "yesterday" if days == 1 else "a few days ago" if days < 7 else "last week" if days < 14
            else "a few weeks ago" if days < 60 else "a while ago")


def _line(rng: random.Random, templates: Sequence[str], label: str, when: str = "") -> str:
    """One template filled in, or "" when something in it has no source."""
    said = spoken_label(label)
    values = {"label": said, "Label": said[:1].upper() + said[1:], "when": when, "When": when[:1].upper() + when[1:]}
    line = rng.choice(templates).format(**values)
    return line if checked_line(line, (label, when)) else ""


def remarks(states: dict[str, dict], stages: Sequence[dict], today: date, seed: Any, *, later: bool) -> dict[str, Any]:
    """{"first": the one for the greeting or "", "later": {stage index: line}}. Each concept is named once at most, so the
    same failure never comes up twice. A line that would give a point away is left out."""
    from buddy.services.buddy.coach import concepts

    rng = random.Random(f"{seed}:memory")
    failed, good = [], []
    for index, stage in enumerate(stages):
        concept = (stage.get("payload") or {}).get("concept")
        state = states.get(concept or "")
        if not state or concept in [c for _, c, _ in failed]:
            continue
        mistakes = state.get("mistakes") or []
        if mistakes and (when := when_text(mistakes[-1].get("at"), today)):
            failed.append((index, concept, when))
        elif "due" in (state.get("marks") or ()):
            good.append((index, concept, _DUE))
    here = {c for _, c, _ in failed} | {c for _, c, _ in good}
    good += [(0, c, _SOLID) for c, state in states.items() if state.get("state") in ("solid", "job_ready") and c not in here
             and "check_again" not in (state.get("marks") or ())]

    def safe(line: str, index: int) -> bool:
        return bool(line) and not hinted_point(stages[index].get("points") or [], stages[index].get("question") or "", "", line)

    out: dict[str, Any] = {"first": "", "later": {}}
    options = [(i, _line(rng, _CAUGHT, concepts.label(c), when), c) for i, c, when in failed]
    rng.shuffle(good)
    # Not always the failure first: that would make every greeting a reminder of something bad.
    kind = [(i, _line(rng, templates, concepts.label(c)), c) for i, c, templates in good]
    options = [*kind[:1], *options, *kind[1:]] if kind and rng.random() < 0.4 else [*options, *kind]
    # The greeting comes right before the first question, so it must not help with that one either.
    first = next(((line, c) for i, line, c in options if safe(line, i) and safe(line, 0)), None)
    if first:
        out["first"] = first[0]
    if later:
        words = rng.sample(_CAUGHT_LATER, len(_CAUGHT_LATER))      # each wording once, or it sounds like a machine
        for index, concept, when in failed:
            if index == 0 or (first and concept == first[1]) or len(out["later"]) >= LATER_REMARKS:
                continue
            line = _line(rng, [words[len(out["later"])]], concepts.label(concept), when)
            if safe(line, index):
                out["later"][str(index)] = line
    return out


# ── what Buddy remembers (the only part that reads the database) ─────────────
def recall(user_id: int, session_id: str, setup: dict, stages: Sequence[dict], now: datetime) -> dict[str, Any]:
    """{"smallTalk", "style", "recent", "back", "keep", "first", "later", "lost"} for the start of an interview.
    `keep` = new phrases are written down. Never raises: without memory the interview is the same, only less personal."""
    from buddy.services.buddy import feature_switches

    out = {"smallTalk": True, "style": style_for(setup), "recent": {}, "back": False, "keep": False, "first": "", "later": {}, "lost": False}
    # Without the switch everybody gets the usual interviewer, but a company still decides in Real mode.
    styles = rules.no_help(setup) or feature_switches.is_on(feature_switches.STYLES, session_id)
    out["style"] = out["style"] if styles else "senior"
    try:
        from buddy.services.buddy.coach import profiles

        liked = profiles.settings(user_id) or {}
        out["smallTalk"] = liked.get("smallTalk") is not False
        out["style"] = style_for(setup, liked.get("style") or "") if styles else "senior"
    except Exception as err:  # noqa: BLE001 - the usual settings
        logger.info("No profile settings for user %s: %s", user_id, type(err).__name__)
    if setup.get("noMemory") or not feature_switches.is_on(feature_switches.MEMORY, session_id):
        return out
    try:
        from buddy.services.buddy.coach import skills, store
    except ImportError:
        return out
    try:
        if not store.memory_on(user_id):
            return out
        kept: dict[str, list[dict]] = {}
        for note in _oldest_first(store.notes(user_id, "phrase")):
            kept.setdefault((note.get("data") or {}).get("moment") or "", []).append(note)
        out["recent"] = {moment: [note["text"] for note in found[-KEEP:]] for moment, found in kept.items() if moment}
        for note in [note for found in kept.values() for note in found[:-KEEP]]:
            store.delete_note(user_id, note["id"])      # only the last ones are ever needed
        out["keep"] = True
        if rules.no_help(setup):
            return out      # Real mode uses memory only to avoid repeats
        events = store.events(user_id)
        out["back"] = bool(events)
        if events and out["smallTalk"]:
            now = local_time(now)
            states = skills.states(store.on_local_days(events), now, role=setup.get("role") or "other", level=setup.get("level") or "mid")
            found = remarks(states, stages, now.date(), session_id, later=setup.get("interviewMode") != "learn")
            out.update(first=found["first"], later=found["later"])
    except Exception as err:  # noqa: BLE001
        logger.warning("Memory could not be read for the greeting of %s: %s", session_id, type(err).__name__)
        out["lost"] = True
    return out


LOST = "I can't open my notes today, so I start without them."


def _oldest_first(notes: Iterable[Any]) -> list[dict]:
    rows = [n for n in notes if isinstance(n, dict) and n.get("text")]
    key = next((k for k in ("at", "created_at", "createdAt") if rows and rows[0].get(k)), None)
    return sorted(rows, key=lambda n: str(n[key])) if key else rows


def write_down(user_id: Optional[int], moment: str, text: str) -> None:
    """Keep a phrase that was just used, so the next interviews use another one."""
    if user_id is None or not text:
        return
    try:
        from buddy.services.buddy.coach import store

        store.add_note(user_id, "phrase", text, {"moment": moment})
    except Exception as err:  # noqa: BLE001 - a repeated phrase is not worth an error
        logger.info("Phrase not kept: %s", type(err).__name__)
