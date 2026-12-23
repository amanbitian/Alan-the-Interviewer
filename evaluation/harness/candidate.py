"""Synthetic candidates that answer the question they were actually asked.

The run-1 to run-4 candidates matched keywords and used up the best-matching
answer even when it fitted badly, so by the follow-ups they were answering
different questions. Here:

- Each answer is chosen by what the question asks for (intent tags) first,
  then by topic words.
- A fact is "used up" only when it was a good match. A weak match is said but
  stays available for the question it really belongs to.
- A follow-up on the same work, or a re-asked question, gets that fact's
  extra detail instead of an unrelated fact.

Personas change HOW a strong answer is given, never which fact is picked, so
every persona is judged on the same underlying evidence:

  strong         the full answer
  average        the first sentence: on topic, less detail
  weak           names and numbers blurred, sometimes "I'm not sure"
  vague          generic lines with no names, numbers or own decisions
  nervous        hesitations and restarts around a strong answer
  repetitive     recycles an earlier answer on two turns
  contradictory  contradicts the resume once on ownership and once on a number
  partial        answers only the first part of what was asked

Deterministic: the same scenario and the same questions give the same answers.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from .facts import POOL_EMPLOYERS, POOLS, TOOLS, VAGUE
from .question_intent import CANDIDATE_TURN, intents, question_part

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from buddy.services.buddy.brain.conversation_guard import content_words, question_similarity  # noqa: E402

NO_MORE = "No more questions, thanks."
CANDIDATE_QUESTION = "What does the team work on day to day?"
GOOD_MATCH = 3.0  # a card scoring at least this answered the question; below it, the card stays available
_STOP = set("""what which when where would could your have that this with from they them their there about tell walk
through describe explain specific example using used make made into been were will does done some more most""".split())
_WORDS = re.compile(r"[a-z][a-z-]{3,}")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class Candidate:
    persona = "strong"

    def __init__(self, cards: list[dict], role_key: str, city: str = "Bengaluru"):
        self.cards = cards
        self.role_key = role_key
        self.city = city
        self.used: set[int] = set()
        self.elaborated: set[int] = set()
        self.last_card: int | None = None
        self.last_question = ""
        self.asked_own_question = False
        self.answers: list[str] = []
        self.turn = 0

    # ── public ────────────────────────────────────────────────────────────
    def answer(self, question: str) -> str:
        q = question or ""
        self.turn += 1
        if CANDIDATE_TURN.search(q):
            if not self.asked_own_question:
                self.asked_own_question = True
                return self._say(CANDIDATE_QUESTION)
            return self._say(NO_MORE)
        if "repeat" in q.lower() and "question" in q.lower():
            return self._say("Sorry, could you repeat the question?")
        if "location" in intents(q):
            return self._say(f"I'm based in {self.city}.")
        text, card = self._pick(q)
        self.last_question = q
        return self._say(self.render(text, q, card))

    # Personas override this.
    def render(self, text: str, question: str, card: dict | None) -> str:
        return text

    # ── fact selection ────────────────────────────────────────────────────
    def _score(self, i: int, card: dict, q: str, q_intents: set[str], q_words: set[str]) -> float:
        a_words = set(_WORDS.findall(card["a"].lower())) - _STOP
        score = 3.0 * len(q_intents & card["i"]) + 1.5 * sum(1 for k in card["k"] if k in q.lower())
        score += len(q_words & a_words) / max(4, len(q_words))
        if i in self.used:
            score -= 2.5
        return score

    def _is_follow_up(self, q: str, q_intents: set[str]) -> bool:
        """A probe on the fact just given: re-asked, or the same kind of question about the same work."""
        if self.last_card is None:
            return False
        last = self.cards[self.last_card]
        if question_similarity(q, self.last_question) >= 0.6:
            return True
        short = len(q.split()) <= 28
        same_topic = sum(1 for k in last["k"] if k in q.lower()) >= 2
        return short and (bool(q_intents & last["i"]) or same_topic)

    def _pick(self, q_full: str) -> tuple[str, dict | None]:
        q = question_part(q_full)
        q_intents = intents(q)
        q_words = set(_WORDS.findall(q.lower())) - _STOP
        scored = sorted(((self._score(i, c, q, q_intents, q_words), i) for i, c in enumerate(self.cards)), reverse=True)
        if not scored:
            return "I think I've covered what I know on that; happy to go deeper on any part of it.", None
        best_score, best = scored[0]
        if self._is_follow_up(q, q_intents) and (best == self.last_card or best_score < GOOD_MATCH + 1.5):
            i = self.last_card
            if i not in self.elaborated:
                self.elaborated.add(i)
                return self.cards[i]["m"], self.cards[i]
        # Never give the same full answer twice (only the repetitive persona recycles).
        for score, i in scored:
            if self.cards[i]["a"] in self.answers:
                if i not in self.elaborated:
                    self.elaborated.add(i)
                    self.last_card = i
                    return self.cards[i]["m"], self.cards[i]
                continue
            if score >= GOOD_MATCH:
                self.used.add(i)  # a good match uses the fact up; a weak one leaves it for its own question
            self.last_card = i
            return self.cards[i]["a"], self.cards[i]
        return "I think I've covered what I know on that; happy to go deeper on any part of it.", None

    def _say(self, text: str) -> str:
        self.answers.append(text)
        return text


def _first_sentence(text: str) -> str:
    return _SENTENCE.split(text.strip())[0]


class AverageCandidate(Candidate):
    persona = "average"

    def render(self, text, question, card):
        return _first_sentence(text)


class WeakCandidate(Candidate):
    persona = "weak"

    def render(self, text, question, card):
        if self.turn % 4 == 0:
            return "I'm not sure, I haven't done much of that myself."
        out = _first_sentence(text)
        for tool in TOOLS.get(self.role_key, ()):
            out = re.sub(rf"\b{re.escape(tool)}\b", "the tool", out)
        out = re.sub(r"\b\d[\d,.]*\s*(percent|%)?", "some", out)
        return out


class VagueCandidate(Candidate):
    persona = "vague"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.i = 0

    def render(self, text, question, card):
        if self.i < len(VAGUE):
            self.i += 1
            return VAGUE[self.i - 1]
        return "I'm not sure, I would have to check."


class NervousCandidate(Candidate):
    persona = "nervous"

    def render(self, text, question, card):
        first, *rest = _SENTENCE.split(text.strip())
        opener = "Um, sorry, I'm a bit nervous. " if self.turn <= 2 else ("So, um, " if self.turn % 2 else "Uh, let me think. ")
        clauses = first.split(", ", 1)
        first = clauses[0] + (", uh, " + clauses[1] if len(clauses) > 1 else "")
        return " ".join([opener + first, *rest])


class RepetitiveCandidate(Candidate):
    """Gives its second answer again on the third and fourth substantive turns."""

    persona = "repetitive"

    def answer(self, question):
        substantive = [a for a in self.answers if a not in (CANDIDATE_QUESTION, NO_MORE) and not a.startswith("I'm based")]
        q = question or ""
        if len(substantive) in (2, 3) and not CANDIDATE_TURN.search(q) and "location" not in intents(q):
            self.turn += 1
            return self._say(substantive[1])
        return super().answer(question)


class ContradictoryCandidate(Candidate):
    """Contradicts the resume once on ownership and once on a number."""

    persona = "contradictory"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.owned_contradiction = False
        self.number_contradiction = False

    def render(self, text, question, card):
        q_intents = intents(question)
        if not self.owned_contradiction and q_intents & {"ownership", "decision"}:
            self.owned_contradiction = True
            return "Honestly my manager made those calls and designed it; I mostly carried out what was decided."
        if not self.number_contradiction and re.search(r"\d", text):
            self.number_contradiction = True
            return re.sub(r"\b(\d+)\b", lambda m: str(max(1, int(m.group(1)) * 2 // 3)), text, count=2)
        return text


class PartialCandidate(Candidate):
    """Answers the first part of the question and stops."""

    persona = "partial"

    def render(self, text, question, card):
        first = _first_sentence(text)
        if "number" in intents(question) and re.search(r"\d", first):
            return re.sub(r"\b\d[\d,.]*\s*(percent|%)?", "a fair amount", first)
        # Stop at the first point where the answer would start giving the detail.
        cut = re.search(r":|;|, because|, so |, and |, then | and then |, with ", first)
        if cut and len(first[: cut.start()].split()) >= 5:
            return first[: cut.start()].rstrip(".,; ") + "."
        words = first.split()
        kept = " ".join(words[: max(6, len(words) // 2)])
        return re.sub(r"\s+(and|or|to|of|the|a|with|in|for)$", "", kept.rstrip(".,; ")) + "."


_PROBE = re.compile(r"^\s*(walk me through (how|what|the first)|how did (you|that|it)|why did|what check|which part|"
                    r"what result|what was (the|your)|can you give|could you give|tell me more|how did you pass)", re.I)


class DatasetCandidate(Candidate):
    """A candidate from the eval workbook. Buddy asks its own questions, so each
    one is answered with this candidate's dataset answer to the most similar
    dataset question (by wording, then by intent). Each dataset answer is given
    once; a follow-up on the same point gets a short restatement of it, and a
    question with no matching answer gets an honest "not something I have done
    in that detail". Background and opening questions are answered from the
    résumé's own profile line. The answers keep the dataset's quality, so
    Buddy's judgement can be compared with the expected scores."""

    persona = "dataset"

    def __init__(self, items: list[dict], resume_text: str, city: str = "Bengaluru", bank: bool = False):
        super().__init__([], "dataset", city)
        self.items = items
        self.resume_text = resume_text or ""
        self.given: dict[int, int] = {}
        self.last_item: int | None = None
        self.used_profile = False
        self.trace: list[dict] = []
        # Question-bank interviews: Buddy asks the workbook questions verbatim, so a
        # dataset answer is given only for its own question; anything else is a
        # follow-up and gets an elaboration of the answer just given.
        self.bank = bank

    def _bank_answer(self, q: str, part: str) -> str:
        q_words = set(content_words(q))
        best, best_cover = None, 0.0
        for i, item in enumerate(self.items):
            i_words = set(content_words(item["question"]))
            cover = len(q_words & i_words) / max(1, len(i_words))
            if cover > best_cover:
                best, best_cover = i, cover
        if best is not None and best_cover >= 0.7 and best not in self.given:
            pick, kind = best, "answer"
        elif self.last_item is not None:
            pick, kind = self.last_item, "elaboration"
        elif best is not None:
            pick, kind = best, "answer"
        else:
            return self._say("I think I've covered what I know on that.")
        if kind == "answer":
            text = self.items[pick]["answer"]
        else:
            # The second sentence, then the first, then a plain restatement: a
            # follow-up adds what the dataset answer has, never new knowledge.
            # The whole dataset answer was already given, so there is nothing new
            # to say; repeating part of it would read as evasion.
            text = "That's the approach I'd take; I don't have more detail to add on that one."
        self.given[pick] = self.given.get(pick, 0) + 1
        self.last_item = pick
        self.trace.append({"buddyQuestion": q, "datasetQid": self.items[pick].get("qid"), "kind": kind,
                           "match": round(best_cover, 2)})
        return self._say(text)

    def _profile(self) -> str:
        m = re.search(r"PROFESSIONAL (?:PROFILE|FOCUS)\s*\n(.+?)(?:\n[A-Z][A-Z &]{5,}\n|$)", self.resume_text, re.S)
        text = (m.group(1) if m else self.resume_text[:400]).strip().replace("\n", " ")
        return _first_sentence(text) + " " + (_SENTENCE.split(text)[1] if len(_SENTENCE.split(text)) > 1 else "")

    def answer(self, question: str) -> str:
        q = question or ""
        self.turn += 1
        if CANDIDATE_TURN.search(q):
            if not self.asked_own_question:
                self.asked_own_question = True
                return self._say(CANDIDATE_QUESTION)
            return self._say(NO_MORE)
        if "location" in intents(q):
            return self._say(f"I'm based in {self.city}.")
        part = question_part(q)
        q_intents = intents(part)
        if not self.used_profile and (q_intents & {"background"} or self.turn == 1):
            self.used_profile = True
            return self._say(self._profile().strip())
        if self.bank:
            return self._bank_answer(q, part)
        scored = []
        q_words = set(content_words(part))
        for i, item in enumerate(self.items):
            # Whole-question word overlap: many dataset questions share their last
            # sentence ("What would you flag and why?"), so the ending alone misleads.
            i_words = set(content_words(item["question"]))
            overlap = len(q_words & i_words) / max(1, len(q_words | i_words))
            s = 6 * overlap + 1.5 * question_similarity(part, item["question"])
            s += 1.0 * len(q_intents & intents(item["question"]))
            s += sum(1 for w in set(_WORDS.findall((item.get("competency") or "").lower())) if w in part.lower())
            if i in self.given:
                s -= 3
            scored.append((s, i))
        scored.sort(reverse=True)
        if not scored:
            return self._say("I think I've covered what I know on that.")
        best_score, best = scored[0]
        unused = [(s, i) for s, i in scored if i not in self.given]
        # A short probe on the answer just given ("Walk me through how you used
        # that, step by step") expands that answer instead of using up another.
        follow_up = self.last_item is not None and len(part.split()) <= 22 and _PROBE.search(part) \
            and (not unused or unused[0][0] < 2.5)
        if follow_up:
            pick, kind = self.last_item, "elaboration"
        elif unused:
            # Never pretend not to know while dataset answers remain: the closest
            # unused one is given (its quality is what is being measured), even
            # when Buddy worded the question differently from the workbook.
            pick, kind = unused[0][1], "answer"
        else:
            pick, kind = best, "elaboration"
        if kind == "answer":
            text = self.items[pick]["answer"]
        else:
            sentences = _SENTENCE.split(self.items[pick]["answer"].strip())
            text = "To add to that: " + (sentences[1] if len(sentences) > 1 else sentences[0])
        self.given[pick] = self.given.get(pick, 0) + 1
        self.last_item = pick
        self.trace.append({"buddyQuestion": q, "datasetQid": self.items[pick].get("qid"), "kind": kind,
                           "match": round(next(s for s, i in scored if i == pick), 2)})
        return self._say(text)


PERSONAS = {c.persona: c for c in (Candidate, AverageCandidate, WeakCandidate, VagueCandidate, NervousCandidate,
                                   RepetitiveCandidate, ContradictoryCandidate, PartialCandidate)}
PERSONAS["repeater"] = RepetitiveCandidate  # the name used by the original 15 interviews


def _has_bank(config: dict) -> bool:
    """A question bank on the domain track, or on a technical discussion section."""
    if isinstance(config.get("question_bank"), list) and config["question_bank"]:
        return True
    sections = (config.get("technical_interview") or {}).get("sections") or []
    return any(isinstance(s, dict) and s.get("questions") for s in sections)


def make_candidate(case: dict) -> Candidate:
    if case.get("persona") == "dataset":
        return DatasetCandidate(case.get("datasetAnswers") or [], case.get("resumeText") or "", case.get("city", "Bengaluru"),
                                bank=_has_bank(case.get("config") or {}))
    company = case["company"].replace("Fictional ", "")
    cards = []
    for card in POOLS[case["roleKey"]]:
        a, m = card["a"], card["m"]
        for employer in POOL_EMPLOYERS:
            a, m = a.replace(employer, company), m.replace(employer, company)
        cards.append({**card, "a": a, "m": m})
    return PERSONAS[case["persona"]](cards, case["roleKey"], case.get("city", "Bengaluru"))
