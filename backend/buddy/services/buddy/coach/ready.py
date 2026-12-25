"""Are you ready? Six measures from what really happened, one assessment and the next step (section 9 of the coach plan).
Pure code: no database, no model. One good interview proves little, and so does one bad day.

A measure is fine, not fine, or grey when there was not enough to measure it. Grey is never red.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.coach import concepts

Event = dict[str, Any]
Real = dict[str, Any]

TOO_EARLY, READY, NEARLY, NOT_YET = "Too early to say", "Ready", "Nearly ready", "Not yet"
MUST_READY, FAMILIES_SHOWN, UNSEEN_GOOD, STILL_KNOWN = 85, 80, 70, 75       # percent
LEAST_UNSEEN, LEAST_REVIEWS, REVIEW_GAP = 10, 8, 7
AVERAGE, NEARLY_AVERAGE = 3.5, 3.1
ASKED = 60                                                                  # percent of the must-haves asked at least once
FRESH_DAYS = 45
WEAKNESS_MINUTES, FAMILY_MINUTES = 20, 10
NOTE = "This is about practice at this level. It can't promise how a real interview goes."


# ── interviews that say something about this job ─────────────────────────────
def comparable(reals: Iterable[Real], role: str, level: str, now: datetime) -> list[Real]:
    """Real interviews for the same job, the same level or a harder one, oldest first. Two halves on two days count as one."""
    whole: dict[str, list[Real]] = {}
    for real in sorted(reals, key=lambda r: r["at"]):
        whole.setdefault(real.get("whole") or real["id"], []).append(real)
    levels, needed = list(rules.LEVELS), {*_sections(role), "skills"}
    out = []
    for parts in whole.values():
        real = _joined(parts)
        if (real["mode"] == "real" and real["role"] == role and real["level"] in levels and levels.index(real["level"]) >= levels.index(level)
                and not (level == "senior" and real["difficulty"] == "easy") and len(needed & set(real["sections"])) >= 2 and real["minutes"] >= 30
                and real["performance"] is not None and now - real["at"] <= timedelta(days=FRESH_DAYS)):
            out.append(real)
    return out


def _joined(parts: list[Real]) -> Real:
    if len(parts) == 1:
        return parts[0]
    minutes = sum(p["minutes"] for p in parts)
    # The average counts by time. A half without a score says nothing about the whole.
    score = None if any(p["performance"] is None for p in parts) else round(sum(p["performance"] * p["minutes"] for p in parts) / minutes + 1e-9, 2)
    return {**parts[-1], "minutes": minutes, "sections": list(dict.fromkeys(s for p in parts for s in p["sections"])), "performance": score,
            "verdict": "not_yet" if score is not None and score < NEARLY_AVERAGE else ""}


def _sections(role: str) -> set[str]:
    from buddy.services.buddy.blueprint import packs

    return {r["section"] for r in packs.usual_rounds(role)} | set(rules.USUAL_SECTIONS.get(role, ()))


# ── the six measures ─────────────────────────────────────────────────────────
def _percent(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def _measure(key: str, label: str, need: str, *, value: Any, text: str, ok: Optional[bool], count: Optional[int] = None) -> dict[str, Any]:
    return {"id": key, "label": label, "value": value, "text": text, "need": need, "ok": ok, "state": "grey" if ok is None else "fine" if ok else "open",
            **({} if count is None else {"count": count})}


def _proof(events: Iterable[Event], floor: str) -> list[tuple[Event, str]]:
    from buddy.services.buddy.coach import skills

    return [(e, result) for e in sorted(events, key=lambda e: e["at"]) if (result := skills.result_of(e, floor))]


def _wrong_core(proof: list[tuple[Event, str]]) -> set[str]:
    """Concepts whose main idea was wrong and was not put right in a later answer."""
    still: dict[str, datetime] = {}
    for event, result in proof:
        if event.get("wrong_core"):
            still[event["concept"]] = event["at"]
        elif result == "good" and event["concept"] in still and event["at"] > still[event["concept"]]:
            del still[event["concept"]]
    return set(still)


def assess(events: list[Event], states: dict[str, dict], reals: Iterable[Real], role: str, level: str, now: datetime) -> dict[str, Any]:
    """{"assessment", "note", "measures": six, "weaknesses", "next": {"text", "minutes", "concepts"}}. `states` must be made for the same job."""
    needs = concepts.job_needs(role, level)
    mine = {c: states.get(c) or {"state": "new", "openFamilies": f, "missesInRow": 0} for c, f in needs.items()}
    proof = _proof(events, concepts.LEVEL_OF.get(level, "medium"))
    ready = [c for c, s in mine.items() if s["state"] == "job_ready"]
    new = [c for c, s in mine.items() if s["state"] == "new"]
    needed = sum(map(len, needs.values()))
    shown = needed - sum(len([f for f in needs[c] if f in s["openFamilies"]]) for c, s in mine.items())

    good_ones = comparable(reals, role, level, now)
    last = good_ones[-3:]
    average = round(sum(r["performance"] for r in last) / len(last), 2) if last else None
    enough = len(good_ones) >= 2

    seen, unseen = set(), []
    before: dict[str, datetime] = {}
    later = []
    for event, result in proof:
        question = event.get("question") or f"event:{event.get('id')}"
        if question not in seen:
            unseen.append(result == "good")
        seen.add(question)
        previous = before.get(event["concept"])
        if previous and (event["at"].date() - previous.date()).days >= REVIEW_GAP:
            later.append(result == "good")
        before[event["concept"]] = event["at"]

    wrong = _wrong_core(proof)
    weak = [c for c, s in mine.items() if (s.get("missesInRow") or 0) >= 2 or c in wrong]
    measures = [
        _measure("must", "Must-haves ready for the job", f"{MUST_READY}% or more, and none is new", value=_percent(len(ready), len(needs)), count=len(ready),
                 text=f"{len(ready)} of {len(needs)}", ok=None if len(new) == len(needs) else _percent(len(ready), len(needs)) >= MUST_READY and not new),
        _measure("families", "Kinds of questions shown", f"{FAMILIES_SHOWN}% or more", value=_percent(shown, needed), text=f"{_percent(shown, needed)}%",
                 ok=None if len(new) == len(needs) else _percent(shown, needed) >= FAMILIES_SHOWN),
        _measure("interviews", "Real interviews for this job", f"At least two, one of 45 minutes. The last three average {AVERAGE}", value=average, count=len(good_ones),
                 text=", ".join(f"{r['performance']:.1f}" for r in last) if last else "None yet",
                 ok=None if not enough else average >= AVERAGE and any(r["minutes"] >= 45 for r in good_ones) and all(r["verdict"] != "not_yet" for r in last)),
        _measure("unseen", "New questions", f"{UNSEEN_GOOD}% good, from at least {LEAST_UNSEEN}", value=_percent(sum(unseen), len(unseen)), count=len(unseen),
                 text=f"{_percent(sum(unseen), len(unseen))}% good" if unseen else "None yet",
                 ok=None if len(unseen) < LEAST_UNSEEN else _percent(sum(unseen), len(unseen)) >= UNSEEN_GOOD),
        _measure("memory", "Still knows it a week later", f"{STILL_KNOWN}% good, from at least {LEAST_REVIEWS} reviews", value=_percent(sum(later), len(later)), count=len(later),
                 text=f"{_percent(sum(later), len(later))}% good" if len(later) >= LEAST_REVIEWS else "Not tested yet",
                 ok=None if len(later) < LEAST_REVIEWS else _percent(sum(later), len(later)) >= STILL_KNOWN),
        _measure("weaknesses", "Critical weaknesses", "None", value=len(weak), text=str(len(weak)) if proof else "Not tested yet", ok=not weak if proof else None),
    ]

    fine = sum(m["ok"] is True for m in measures)
    asked = _percent(len(needs) - len(new), len(needs))
    if not enough or asked < ASKED:
        result = TOO_EARLY
    elif fine == len(measures):
        result = READY
    elif fine >= 4 and len(weak) <= 2 and average >= NEARLY_AVERAGE:
        result = NEARLY
    else:
        result = NOT_YET
    grey = [m for m in measures if m["ok"] is None]
    note = NOTE
    if result == NEARLY and [m["id"] for m in grey] == ["memory"] and fine == 5:
        note = f"Long-term memory was not tested, because the time was short. {NOTE}"
    elif result == NEARLY and grey:
        note = f"Not tested yet: {rules.join_words(m['label'].lower() for m in grey)}. {NOTE}"
    return {"assessment": result, "note": note, "measures": measures, "weaknesses": [{"concept": c, "label": concepts.label(c)} for c in weak],
            "next": _next(result, needs, mine, weak, new, good_ones, {m["id"]: m for m in measures}, asked)}


def _next(result: str, needs: dict[str, list[str]], mine: dict[str, dict], weak: list[str], new: list[str], reals: list[Real], measures: dict[str, dict],
          asked: int) -> dict[str, Any]:
    """The one thing that helps most now, and how long it takes."""
    def step(what: str, minutes: int, about: Iterable[str] = ()) -> dict[str, Any]:
        return {"text": f"{what} That needs about {minutes} minutes.", "minutes": minutes, "concepts": list(about)}

    names = lambda found: rules.join_words([concepts.label(c) for c in found[:3]] + ([f"{len(found) - 3} more"] if len(found) > 3 else []))  # noqa: E731
    if weak:
        count = {1: "one weakness", 2: "two weaknesses"}.get(len(weak), f"{len(weak)} weaknesses")
        return step(f"Close the {count}: {names(weak)}.", WEAKNESS_MINUTES * len(weak), weak)
    if asked < ASKED:
        ask = new[:6]
        return step(f"{len(new)} must-haves were never asked. Start with {names(ask)}.", 5 * len(ask), ask)
    if measures["interviews"]["ok"] is not True:
        if len(reals) >= 2 and measures["interviews"]["value"] < AVERAGE:
            return step("Read what the last report wants you to fix, then take one more Real interview of 45 minutes.", 60)
        return step("Take a Real interview of 45 minutes with two rounds of your job.", 50)
    if new:
        return step(f"Still new: {names(new)}.", 15 * min(len(new), 4), new[:4])
    if measures["must"]["ok"] is not True or measures["families"]["ok"] is not True:
        close = sorted((c for c, s in mine.items() if s["state"] != "job_ready"), key=lambda c: (len(mine[c]["openFamilies"]) or 9, list(needs).index(c)))[:3]
        open_ = sum(max(1, len(mine[c]["openFamilies"])) for c in close)
        return step(f"Show the open kinds of questions for {names(close)}.", FAMILY_MINUTES * open_, close)
    if measures["unseen"]["ok"] is not True:
        return step("Answer five questions you have not seen before.", 50)
    if measures["memory"]["ok"] is not True:
        return step("Repeat eight things you learned more than a week ago.", 40)
    return step("Keep it fresh with a few short reviews, or try one level harder.", 15)


# ── the report for the last day ──────────────────────────────────────────────
def report(events: list[Event], states: dict[str, dict], role: str, level: str, now: datetime, *, stories: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """What is strong, what not to bring up yourself, three sentences to remember and the two best stories. Every line comes from
    what the person showed or said. When there is little, the report is short."""
    needs = concepts.job_needs(role, level)
    mine = {c: states[c] for c in needs if c in states and states[c].get("state", "new") != "new"}
    proof = _proof(events, concepts.LEVEL_OF.get(level, "medium"))
    quotes: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for event, result in proof:
        if result == "good" and event.get("quote"):
            quotes[event["concept"]].append((event.get("score") or 0, event["quote"]))
    wrong = _wrong_core(proof)
    weak = [c for c, s in mine.items() if (s.get("missesInRow") or 0) >= 1 or c in wrong or "check_again" in (s.get("marks") or []) or (s.get("latest") or 5) < 3]
    strong = sorted((c for c, s in mine.items() if s["state"] in ("job_ready", "solid") and c not in weak and not concepts.is_people(c)),
                    key=lambda c: (mine[c]["state"] != "job_ready", -(mine[c].get("latest") or 0), list(needs).index(c)))[:6]
    never = [c for c in needs if c not in mine]

    # First the points that were missed and are still open, then the person's own best words.
    sentences, used = [], set()
    for c in sorted(mine, key=lambda c: (c not in weak, list(needs).index(c))):
        for mistake in mine[c].get("mistakes") or []:
            if c not in used and mistake["text"] and len(sentences) < 2:
                used.add(c)
                sentences.append({"text": mistake["text"], "about": concepts.label(c), "from": "You missed this point before."})
    for c in strong:
        best = max(quotes.get(c) or [], default=None)
        if best and len(sentences) < 3:
            sentences.append({"text": best[1], "about": concepts.label(c), "from": "Your own words from a good answer."})

    told = sorted(((e.get("score") or 0, e["quote"], e["concept"]) for e, r in proof if r == "good" and concepts.is_people(e["concept"]) and e.get("quote")), key=lambda x: -x[0])
    best_stories, texts = [], set()
    for score, quote, concept in told:
        if quote not in texts and concept not in {s["concept"] for s in best_stories}:
            texts.add(quote)
            best_stories.append({"text": quote, "concept": concept, "about": concepts.label(concept), "score": score})
    for story in stories:
        if story["text"] not in texts:
            best_stories.append({"text": story["text"], "concept": story.get("concept") or "", "about": "From your history", "score": None})
    return {
        "strong": [{"concept": c, "label": concepts.label(c), "text": max(quotes[c])[1] if quotes.get(c) else ""} for c in strong],
        "avoid": [{"concept": c, "label": concepts.label(c), "tip": "Don't bring it up yourself. If it comes up, say what you know and how you would find out the rest."} for c in weak[:5]],
        "notShown": [concepts.label(c) for c in never],
        "sentences": sentences[:3], "stories": best_stories[:2],
        "message": "Read this once, then stop. A good night helps more than one more hour." if mine else "There are no answers yet, so this report is empty. Tell one story out loud and go to bed early.",
    }
