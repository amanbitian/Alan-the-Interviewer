"""Checks on what Buddy says and on what the candidate answers.

Local addition (improved fidelity mode only). Pure functions: no DB, no model.

Three jobs:

* `clean_spoken_line` — the last check before a line is spoken. It turns
  third-person wording that leaked from a plan or a model ("How does the
  candidate use…") into second person, drops the placeholder prefix synthetic
  résumés carry ("Fictional Cedar Analytics"), and reports a line as unusable
  when it contains plan or prompt internals (stage ids, JSON keys, braces), so
  the caller can fall back to a safe question instead of reading it aloud.
* Answer and question memory — `find_repeated_answer` spots an answer that
  repeats an earlier one, and `count_similar_questions` spots a question Buddy
  has already asked, so the interview never asks the same thing three times
  or treats a recycled answer as a new one.
* Small judgements the orchestrators share: whether a question only asks for
  a duration the candidate already gave, whether a short acknowledgement is a
  canned nod that would be dishonest after a weak answer, and the opening
  sentence that tells the candidate what the interview will cover.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

# ── words ────────────────────────────────────────────────────────────────────

_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")

# Common words that say nothing about the content of an answer or question.
_STOPWORDS = frozenset(
    """
    a an the and or but if then so to of in on at by for with from into onto over under about as is are was
    were be been being am do does did done have has had having i me my mine we us our ours you your yours he she
    it its they them their this that these those there here what which who whom whose when where why how can
    could would should will shall may might must not no yes very just also too than more most some any each
    every all both either neither one ones own same other such only really quite like get got make made use
    used using let lets okay ok well sure right thing things way ways kind sort lot lots bit much many
    tell walk talk me describe explain give example time times first then next after before now again
    """.split()
)


def words(text: Optional[str]) -> list[str]:
    return _WORD_RE.findall((text or "").lower())


def content_words(text: Optional[str]) -> list[str]:
    return [w for w in words(text) if len(w) > 2 and w not in _STOPWORDS]


def _shingles(tokens: list[str], n: int = 3) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


# ── answers ──────────────────────────────────────────────────────────────────

# A repeated answer is one whose word sequences mostly appear in an earlier
# answer. Containment (shared / smaller set) rather than Jaccard, so a repeat
# with a sentence added or dropped still counts.
REPEAT_ANSWER_THRESHOLD = 0.6
REPEAT_ANSWER_MIN_WORDS = 8


def answer_overlap(a: str, b: str) -> float:
    """How much of answer `a` already appears in `b`.

    Improved mode measures it against `a` itself (the new answer): an answer
    is a repeat when most of what it says was said before. Dividing by the
    smaller answer instead flagged any new, longer answer that reused one
    sentence of a short earlier one ("I'd verify the assumptions first."), so
    a fresh answer was skipped as a repeat and never scored."""
    sa, sb = _shingles(words(a)), _shingles(words(b))
    if not sa or not sb:
        return 0.0
    from buddy.config import get_properties

    if get_properties().improved:
        return len(sa & sb) / len(sa)
    return len(sa & sb) / min(len(sa), len(sb))


def find_repeated_answer(
    answer: str,
    earlier_answers: Iterable[str],
    threshold: float = REPEAT_ANSWER_THRESHOLD,
    min_words: int = REPEAT_ANSWER_MIN_WORDS,
) -> Optional[str]:
    """The earlier answer this one repeats, or None. Short answers ("yes",
    "no questions") never count: repeating those is normal."""
    if len(words(answer)) < min_words:
        return None
    best: Optional[str] = None
    best_score = 0.0
    for earlier in earlier_answers:
        if len(words(earlier)) < min_words:
            continue
        score = answer_overlap(answer, earlier)
        if score >= threshold and score > best_score:
            best, best_score = earlier, score
    return best


# ── questions ────────────────────────────────────────────────────────────────

SIMILAR_QUESTION_THRESHOLD = 0.8

# A short acknowledgement or connector Buddy puts in front of a question
# ("Got it — …", "That helps.", "Right — 5 years and…"). Stripped before two
# questions are compared, so the same question behind a different opener still
# counts as the same question.
_LEADING_ACK_RE = re.compile(
    r"^\s*(?:(?:got it|right|makes sense|i see|understood|so|that helps|ok|okay|thanks|thank you|sure|great|"
    r"no problem|fair enough|alright|all right)\b[^.?!—-]{0,90}?(?:[.!]|\s[—-])\s*)+",
    re.IGNORECASE,
)


def strip_leading_ack(text: str) -> str:
    stripped = _LEADING_ACK_RE.sub("", text or "", count=1).strip()
    return stripped or (text or "").strip()


def _question_part(text: str) -> str:
    """The last question in a turn, without the acknowledgement before it."""
    body = strip_leading_ack(text)
    sentences = re.split(r"(?<=[.?!])\s+", body)
    questions = [s for s in sentences if s.strip().endswith("?")]
    return questions[-1] if questions else body


def question_similarity(a: str, b: str) -> float:
    wa, wb = set(content_words(_question_part(a))), set(content_words(_question_part(b)))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def count_similar_questions(
    question: str, asked: Iterable[str], threshold: float = SIMILAR_QUESTION_THRESHOLD
) -> int:
    return sum(1 for previous in asked if question_similarity(question, previous) >= threshold)


# ── facts already given ──────────────────────────────────────────────────────

_DURATION_QUESTION_RE = re.compile(
    r"\b(?:how (?:many|much) (?:years|time)|how long (?:have|did|has|had|were|was)|for how long)\b", re.IGNORECASE
)
_NUMBER_WORDS = r"(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|a few|several|a couple of)"
_DURATION_STATED_RE = re.compile(rf"\b{_NUMBER_WORDS}\s*\+?\s*(?:years?|yrs?)\b", re.IGNORECASE)
# A second clause that asks for something other than the duration keeps the
# question worth asking ("…how long, and what did you build with it?").
_SECOND_ASK_RE = re.compile(r"(?:,|\band\b)\s*(?:what|which|how|why|walk|describe|tell)\b", re.IGNORECASE)


def asks_only_duration(question: str) -> bool:
    q = _question_part(question)
    if not _DURATION_QUESTION_RE.search(q):
        return False
    after = _DURATION_QUESTION_RE.split(q, maxsplit=1)[-1]
    return not _SECOND_ASK_RE.search(after)


def states_duration(text: str) -> bool:
    return bool(_DURATION_STATED_RE.search(text or ""))


def duration_already_given(question: str, earlier_answers: Iterable[str]) -> bool:
    return asks_only_duration(question) and any(states_duration(a) for a in earlier_answers)


# ── acknowledgements ─────────────────────────────────────────────────────────

# Classifications that mean the answer cleared the bar. Anything else (too
# generic, evasive, insufficient, a repeat) gets no canned "That helps".
GOOD_CLASSIFICATIONS = frozenset({"specific", "livenessComplied"})

_CANNED_ACKS = frozenset(
    {
        "that helps",
        "makes sense",
        "got it",
        "understood",
        "right",
        "i see",
        "ok",
        "okay",
        "great",
        "perfect",
        "nice",
        "thanks",
        "thank you",
    }
)


def off_target_reask(answered: Optional[str], classification: Optional[str], already_reasked: bool) -> bool:
    """Whether an answer that missed the question is put back to the candidate.

    `answered` is the evaluator's "does it address the question asked"
    ("yes" | "partly" | "no"). A "specific" answer to a different question is
    never graded as good, so it is always turned into a re-ask. A weak answer
    that missed the question ("no") or only half met it ("partly") is re-asked
    once per stage; after that the weak label stands and the interview moves on."""
    flag = (answered or "").strip().lower()
    good = classification in GOOD_CLASSIFICATIONS
    if flag == "no" and good:
        return True
    if flag in ("no", "partly") and not good:
        return not already_reasked
    return False


def is_canned_ack(ack: str) -> bool:
    core = re.sub(r"[^a-z ]+", " ", (ack or "").lower()).strip()
    core = re.sub(r"\s+", " ", core)
    return core in _CANNED_ACKS or core.startswith("that helps")


def ack_parrots(ack: str, answer: str, run: int = 5, max_words: int = 16) -> bool:
    """Local addition (improved mode): an acknowledgement that reads the answer
    back ("Right — Bayes gives 0.02×0.90/(0.02×0.90+0.98×0.05)…", "OK — Use
    information available by decision time.") instead of a short nod. True when
    it copies a run of `run` words from the answer, or is longer than `max_words`."""
    ack_words, answer_words = words(ack), words(answer)
    if len(ack_words) > max_words:
        return True
    if len(ack_words) < run or len(answer_words) < run:
        return False
    return bool(_shingles(ack_words, run) & _shingles(answer_words, run))


_ACK_NOD_RE = re.compile(r"^\s*(right|got it|understood|okay|ok|makes sense|i see)\b", re.IGNORECASE)
READ_BACK_SHARE = 0.5
PLAIN_ACK_MAX_WORDS = 7


def _stem(word: str) -> str:
    return word[:5]


def plain_ack(ack: str, answer: str) -> str:
    """Local addition (improved mode): the acknowledgement without a summary of
    the answer. "Right — ColumnTransformer with sorted timestamps for leakage
    prevention." becomes "Right."; one with no nod in front is dropped, as is
    the internal label "Direct — …". `ack_parrots` only sees copied runs of words,
    and most read-backs reword the answer, so this compares the content words."""
    text = (ack or "").strip()
    if not text:
        return ""
    if re.match(r"^\s*(direct|connector|bridge|short[_ ]nod|skip)\s*[—–:-]", text, re.IGNORECASE):
        return ""
    nod = _ACK_NOD_RE.match(text)
    body = {_stem(w) for w in content_words(text[nod.end():] if nod else text)}
    if len(body) < 2:
        return text
    heard = {_stem(w) for w in content_words(answer)}
    spoken = words(text[nod.end():] if nod else text)
    if len(spoken) <= PLAIN_ACK_MAX_WORDS and len(body & heard) / len(body) < READ_BACK_SHARE and not ack_parrots(text, answer):
        return text
    return f"{nod.group(1)[0].upper()}{nod.group(1)[1:]}." if nod else ""


_NEW_ASK_RE = re.compile(
    r"\b(check|verify|validate|know|why|trade-?offs?|tools?|metrics?|fails?|wrong|risks?|instead|alternatives?|hardest|"
    r"decide|measure|numbers?|result|if)\b", re.IGNORECASE)
ECHO_SHARE = 0.8


def replace_echo(question: str, answer: str, case: bool) -> str:
    """Local addition (improved mode): a follow-up that only turns the answer
    into a question ("How would you compare answers built from oracle context
    with answers from the live retriever in practice?") gives the candidate
    nothing to add. Ask for what can go wrong instead. A question that brings an
    ask of its own (a tool, a check, a reason) is left alone."""
    body = strip_leading_ack(question)
    asked = {_stem(w) for w in content_words(body)}
    if len(asked) < 4:
        return question
    said = {_stem(w) for w in content_words(answer)}
    new = " ".join(w for w in words(body) if _stem(w) not in said)
    if len(asked & said) / len(asked) < ECHO_SHARE or _NEW_ASK_RE.search(new):
        return question
    return ("What could go wrong with that approach, and how would you notice?" if case
            else "What was the hardest part of that, and how did you handle it?")


def keep_acknowledgement(ack: str, classification: Optional[str], repeated: bool = False) -> bool:
    """Whether an acknowledgement is honest to say before the next question.

    After a strong answer any planned acknowledgement is fine. After a weak,
    off-topic or repeated answer, nodding along ("That helps.") or echoing the
    answer back ("Right — the pipeline…") tells the candidate the answer landed
    when it did not, so none is said and Buddy goes straight to the question."""
    if not ack:
        return False
    if repeated:
        return False
    return classification in GOOD_CLASSIFICATIONS


# ── the spoken line ──────────────────────────────────────────────────────────

# Plan / prompt internals that must never be read aloud. Any of these makes the
# whole line unusable: rewriting around them would still leave the candidate
# hearing half an instruction.
_INTERNAL_TOKENS_RE = re.compile(
    r"[{}]|\b(?:targetClaim|primaryQuestion|followupHint|evidenceObjective|minimumSufficientEvidence|scope_in|"
    r"scope_out|stageId|nextQuestionCategory|responseIfNo|depthRemaining|toolSlots|classification:|"
    r"background_intro|application_experience|learning_new_apps|app_capabilities|input_output|practical_workflow|"
    r"capability_mapping|feature_to_task|multi_step_workflow|verifying_correctness|expected_vs_actual|"
    r"automated_verification|explain_to_engineer|ai_performing_task|edge_cases|candidate_questions|final_approach)\b"
    r"|\[TOOL[^\]]*\]"  # a tool placeholder the plan expansion did not fill
)

# An instruction to the interviewer that was spoken instead of a question:
# "Ask the candidate which feature…" / "Probe whether they…".
_INSTRUCTION_RE = re.compile(
    r"^\s*(?:ask|probe|have|get|prompt|invite)\s+(?:the candidate|them|him|her)\s+(?:to\s+)?", re.IGNORECASE
)

_THIRD_PERSON = (
    # Possessive first, so "does the candidate's team" becomes "does your team".
    (re.compile(r"\bthe candidate's\b", re.IGNORECASE), "your"),
    (re.compile(r"\b(does|do) the candidate\b", re.IGNORECASE), "do you"),
    (re.compile(r"\b(has|have) the candidate\b", re.IGNORECASE), "have you"),
    (re.compile(r"\bis the candidate\b", re.IGNORECASE), "are you"),
    (re.compile(r"\bwas the candidate\b", re.IGNORECASE), "were you"),
    (re.compile(r"\b(can|could|did|would|will|should) the candidate\b", re.IGNORECASE), r"\1 you"),
    (re.compile(r"\bthe candidate has\b", re.IGNORECASE), "you have"),
    (re.compile(r"\bthe candidate is\b", re.IGNORECASE), "you are"),
    (re.compile(r"\bthe candidate was\b", re.IGNORECASE), "you were"),
    (re.compile(r"\bthe candidate does\b", re.IGNORECASE), "you do"),
)
_THIRD_PERSON_VERB_RE = re.compile(r"\bthe candidate (\w+)", re.IGNORECASE)
_THIRD_PERSON_REST_RE = re.compile(r"\bthe candidate\b", re.IGNORECASE)
_NOT_VERBS = frozenset({"always", "sometimes", "perhaps", "previously", "also", "just", "really", "has", "is", "was"})

# Synthetic résumés name employers "Fictional Cedar Analytics"; the prefix is a
# test-data marker, never something to say to a candidate.
_PLACEHOLDER_PREFIX_RE = re.compile(r"\bFictional\s+(?=[A-Z])")


def _second_person_verb(verb: str) -> str:
    low = verb.lower()
    if low in _NOT_VERBS or not low.endswith("s") or low.endswith(("ss", "us", "is")) or len(low) <= 3:
        return verb
    if low.endswith("ies") and len(low) > 4:
        return verb[:-3] + "y"
    if low.endswith(("ches", "shes", "xes", "sses", "zes")):
        return verb[:-2]
    return verb[:-1]


def _capitalise_sentences(text: str) -> str:
    return re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


def clean_spoken_line(text: Optional[str]) -> tuple[str, list[str]]:
    """Returns (cleaned text, list of fixes applied). The cleaned text is ''
    when the line is unusable and the caller must fall back."""
    original = (text or "").strip()
    if not original:
        return "", []
    fixes: list[str] = []
    out = original

    if _INTERNAL_TOKENS_RE.search(out):
        return "", ["internal_text"]

    out, softened = soften_tone(out)
    if softened:
        fixes.append("softened_tone")

    if _PLACEHOLDER_PREFIX_RE.search(out):
        out = _PLACEHOLDER_PREFIX_RE.sub("", out)
        fixes.append("placeholder_prefix")

    m = _INSTRUCTION_RE.match(out)
    if m:
        rest = out[m.end() :].strip()
        if re.match(r"(?:which|what|how|why|when|where|whether|if)\b", rest, re.IGNORECASE):
            rest = re.sub(r"^(?:whether|if)\b", "Could you say whether", rest, flags=re.IGNORECASE)
            out = rest
        else:
            out = "Could you " + rest
        out = out.rstrip(" .") + ("" if out.rstrip().endswith("?") else "?")
        fixes.append("instruction_to_question")

    if _THIRD_PERSON_REST_RE.search(out):
        for pattern, repl in _THIRD_PERSON:
            out = pattern.sub(repl, out)
        out = _THIRD_PERSON_VERB_RE.sub(lambda mm: "you " + _second_person_verb(mm.group(1)), out)
        out = _THIRD_PERSON_REST_RE.sub("you", out)
        out = re.sub(r"\bthey (?=(?:mentioned|said|described|built|used)\b)", "you ", out)
        fixes.append("third_person")

    out = re.sub(r"\s{2,}", " ", out).strip()
    out = re.sub(r"\s+([,.?!])", r"\1", out)
    out = _capitalise_sentences(out)
    return out, fixes


# ── the opening ──────────────────────────────────────────────────────────────

_GREETING_RE = re.compile(
    r"^\s*((?:hi|hey|hello|good (?:morning|afternoon|evening))\b[^.?!]*?(?:thanks|thank you)[^.?!]*[.!]|"
    r"(?:hi|hey|hello)\b[^.?!]{0,40}[.!,—-])\s*",
    re.IGNORECASE,
)

ASK_TO_REPEAT_LINE = "Take your time, and feel free to ask me to repeat anything."


def interview_format_line(track: str, application: Optional[str] = None, domain: Optional[str] = None) -> str:
    """One sentence that tells the candidate what the conversation covers."""
    if track == "domain":
        if application and "," in application:
            head, _, last = application.rpartition(",")
            application = f"{head.strip()} and {last.strip()}"
        subject = f"your hands-on work with {application}" if application else "your hands-on experience"
        if domain and not domain[:2].isupper():
            domain = domain[0].lower() + domain[1:]
        if domain and "," in domain:
            domain = domain.split(",")[0].strip()
        where = f" in {domain}" if domain and application and domain.lower() not in application.lower() else ""
        return (
            f"Here's how this will go: I'll ask about {subject}{where}, walk through a few practical situations, "
            "and keep a few minutes at the end for your questions."
        )
    return (
        "Here's how this will go: we'll talk through your recent experience and a few things from your resume, "
        "and keep a few minutes at the end for your questions."
    )


def with_interview_format(opening: str, format_line: str) -> str:
    """Insert the format line after the greeting, before the first question,
    so the candidate hears greeting → what to expect → first question."""
    text = (opening or "").strip()
    if not text or format_line in text:
        return text
    m = _GREETING_RE.match(text)
    if m and m.end() < len(text):
        greeting = text[: m.end()].strip().rstrip(",—- ")
        if not greeting.endswith((".", "!")):
            greeting += "."
        rest = text[m.end() :].strip()
        return f"{greeting} {format_line} {ASK_TO_REPEAT_LINE} {rest}"
    return f"{format_line} {ASK_TO_REPEAT_LINE} {text}"


# ── plan check ───────────────────────────────────────────────────────────────

_TRIVIA_RE = re.compile(
    r"\b(?:can you name|name (?:a|one|the) (?:specific )?(?:function|class|method|feature|library|module)|"
    r"what does \w+ stand for|define )",
    re.IGNORECASE,
)
_TWO_ASKS_RE = re.compile(r",?\s+and\s+(?:what|which|how|why|when|where)\b", re.IGNORECASE)


_WHICH_ARTIFACT_RE = re.compile(
    r"\b(?:which|what)\s+(?:specific\s+|exact\s+|particular\s+)?(?:[\w-]+\s+){0,2}"
    r"(?:function|method|class|feature|formula|command|visual|setting|library|module|parameter)s?\b",
    re.IGNORECASE,
)
# Ties the question to the candidate's own work, which makes naming a feature
# evidence rather than a quiz.
_OWN_WORK_RE = re.compile(
    r"\b(?:you used|did you use|you relied|did you rely|you chose|did you choose|in your|your own|that project|"
    r"that task|that situation|that dashboard|that model|that report|you built|you set up|you mentioned)\b",
    re.IGNORECASE,
)

def anchor_to_own_work(question: str) -> str:
    """Turns a recall question into one about the candidate's experience:
    "What SQL window function would you use for a rolling calculation?" →
    "From your own work: what SQL window function did you use for a rolling
    calculation?". Questions that are not trivia come back unchanged."""
    q = (question or "").strip()
    if not q or not is_trivia(q):
        return q
    m = re.match(r"^\s*(?:can|could) you name\s+(.+?)\??\s*$", q, flags=re.I)
    if m:
        return f"From your own work, tell me about {m.group(1)}."
    q = re.sub(r"\b(?:would|could|should|do) you (?:use|pick|choose|reach for)\b", "did you use", q, flags=re.I)
    q = re.sub(r"\b(?:is|are) (?:best suited|the best|most suitable|right) for\b", "did you use for", q, flags=re.I)
    q = re.sub(r",? and why is it the right choice\b", ", and why", q, flags=re.I)
    return f"From your own work: {q[0].lower()}{q[1:]}"


def is_trivia(question: str) -> bool:
    """A recall question with no link to the candidate's own work ("What SQL
    window function would you use for a rolling calculation?")."""
    q = question or ""
    if _TRIVIA_RE.search(q):
        return True
    return bool(_WHICH_ARTIFACT_RE.search(q)) and not _OWN_WORK_RE.search(q)


_HYPOTHETICAL_Q_RE = re.compile(r"^\s*(?:imagine|suppose|let'?s say|if you were|pretend)\b", re.IGNORECASE)


def one_ask(question: str) -> str:
    """Keeps the first ask of a two-part follow-up ("What was the baseline, and
    how did you track it?" → "What was the baseline?"). A candidate answering
    out loud usually answers only one half, and the evaluator then marks the
    answer incomplete. Questions with a single ask come back unchanged."""
    q = (question or "").strip()
    m = _TWO_ASKS_RE.search(q)
    if m and m.start() >= 25 and q.endswith("?"):
        return q[: m.start()].rstrip(" ,;") + "?"
    if q.count("?") > 1:
        return q[: q.index("?") + 1]
    return q


# Follow-up types, by the part of the evidence that is missing. Each says what
# kind of question to ask, never the words: the follow-up writer anchors it in
# what the candidate just said.
_FOLLOWUP_TYPES = {
    "evidence_team": "an ownership question: what they did or decided themselves",
    "evidence_hypothetical": "an experience question: one time they actually did this, and what they did",
    "specificity": "an implementation question: how they did it, with the names, steps or numbers",
    "completeness": "an implementation question about the part of the question they did not cover",
    "relevance": "the same question again, more simply",
    "correctness": "a verification question: how they would check that this approach works, or what could make it "
                   "fail (never hint at the right answer)",
    "contradiction": "a neutral clarification of how this fits with what they said earlier",
}
_VERIFY_STAGE_IDS = frozenset({"verifying_correctness", "expected_vs_actual", "automated_verification"})
_TRADEOFF_STAGE_IDS = frozenset({"feature_to_task", "jobSpecificFit", "app_capabilities"})


def followup_type(focus_key: Optional[str], stage_id: str = "") -> str:
    """What kind of follow-up to ask: by the missing part of the answer first,
    then by the stage (verification and trade-off stages get those questions)."""
    if focus_key in _FOLLOWUP_TYPES:
        return _FOLLOWUP_TYPES[focus_key]
    if stage_id in _VERIFY_STAGE_IDS:
        return "a verification question: how they checked the result was right"
    if stage_id in _TRADEOFF_STAGE_IDS:
        return "a trade-off question: what they chose, what they gave up, and why"
    return "an implementation question about their own work: what they did and how"


def followup_directive(hint: Optional[str], focus_key: Optional[str], stage_id: str = "") -> str:
    """The follow-up writer's steer: the evaluator's hint plus the question type,
    and the rule against quiz questions."""
    kind = followup_type(focus_key, stage_id)
    base = (hint or "").strip()
    if _BANK_STAGE_RE.match(stage_id or ""):
        # Local addition: a recruiter question-bank stage asks a case to solve.
        # Probing "your past work" there changes the question (run 2 of the eval:
        # ~70 follow-ups like "...in your past work?" after a case question).
        return (f"{base} " if base else "") + (
            f"Ask {kind}, about the scenario in the question just asked (a \"how would you\" question is right "
            "here). One thing only. Never ask about their past work, a previous role or another project, and "
            "never hint at the answer.")
    return (f"{base} " if base else "") + (
        f"Ask {kind}. Ask about their own past work, one thing only; not a quiz or textbook question, "
        "and not a hypothetical.")


_BANK_STAGE_RE = re.compile(r"^bank\d+\Z")
_PAST_WORK_TAIL_RE = re.compile(
    r",?\s*\b(?:in|from|during)\s+(?:your|a|one of your)\s+(?:own\s+)?(?:actual\s+)?"
    r"(?:past|previous|last|recent|real|prior)\s+(?:work|role|job|project|projects|experience|scenario|team)\b",
    re.IGNORECASE,
)
_FROM_OWN_WORK_RE = re.compile(r"^\s*from your own work[:,]?\s*", re.IGNORECASE)
_PAST_TENSE_YOU_RE = re.compile(r"\b(?:did|have) you\b", re.IGNORECASE)
_PAST_EXAMPLE_RE = re.compile(
    r"\b(?:(?:share|give|describe|tell me about|walk me through)\s+(?:an?\s+|one\s+)?(?:example|time|instance|situation)"
    r"(?:\s+(?:of a time|from your|when|where))?|a time (?:when )?you\b|a project where you)",
    re.IGNORECASE,
)


def stay_on_case(question: str) -> str:
    """Local addition: a follow-up on a question-bank (case) question, kept on
    the case: "How did you check X in your past work?" -> "How would you check
    X?". Questions that do not reach for past work come back unchanged."""
    q = (question or "").strip()
    if not q:
        return q
    if _PAST_EXAMPLE_RE.search(q):
        # "Can you share an example of a time you..." cannot be turned into a
        # case probe; an empty follow-up makes the interview move on instead.
        return ""
    stripped = _FROM_OWN_WORK_RE.sub("", _PAST_WORK_TAIL_RE.sub("", q))
    if stripped == q:
        return q
    stripped = _PAST_TENSE_YOU_RE.sub(lambda m: "would you" if m.group(0)[0].islower() else "Would you", stripped)
    stripped = re.sub(r"\s+([?.!,])", r"\1", stripped).strip()
    return stripped[0].upper() + stripped[1:] if stripped else q


def question_issues(question: str) -> list[str]:
    """Quality problems a plan question has that code cannot fix on its own."""
    q = (question or "").strip()
    issues: list[str] = []
    if q.count("?") > 1 or _TWO_ASKS_RE.search(q):
        issues.append("two_asks")
    if is_trivia(q):
        issues.append("trivia")
    if _HYPOTHETICAL_Q_RE.search(q):
        issues.append("hypothetical")
    if re.search(r"\[TOOL(?:\s*\d+)?\]", q, re.IGNORECASE):
        issues.append("placeholder")
    return issues


# Words the tone filter treats as accusatory. It replaces the WHOLE question
# with a generic "walk me through that in more detail", which on a planned
# question loses the stage. Softening the word keeps the question.
_SOFTEN = (
    (re.compile(r"\bprove\b", re.I), "show"),
    (re.compile(r"\b(do|did) you (?:actually|really)\b", re.I), r"\1 you"),
    (re.compile(r"\bhow do I know\b", re.I), "how would you show"),
    (re.compile(r"\bcan you verify\b", re.I), "can you check"),
)


def soften_tone(text: str) -> tuple[str, bool]:
    out = text or ""
    for pattern, repl in _SOFTEN:
        out = pattern.sub(repl, out)
    return out, out != (text or "")


def _clean_plan_text(text: Any, fixes: list[dict], where: str) -> Any:
    if not isinstance(text, str) or not text.strip():
        return text
    softened, changed = soften_tone(text)
    if changed:
        fixes.append({"where": where, "fixes": ["softened_tone"], "issues": [], "text": text[:200]})
        text = softened
    anchored = anchor_to_own_work(text)
    if anchored != text:
        fixes.append({"where": where, "fixes": ["anchored_to_own_work"], "issues": [], "text": text[:200]})
        text = anchored
    if "${" in text:
        return text
    cleaned, applied = clean_spoken_line(text)
    issues = question_issues(text)
    if applied or issues:
        fixes.append({"where": where, "fixes": applied, "issues": issues, "text": text[:200]})
    # An unusable line is left for the runtime check (which falls back to a
    # planned question); rewriting it here could leave half an instruction.
    return cleaned if cleaned else text


def lint_plan_questions(plan: Any) -> tuple[Any, list[dict]]:
    """Applies `clean_spoken_line` to every planned question and follow-up
    (both plan shapes: the general track's branch list and the domain track's
    nested branch map) and lists quality problems. Returns (plan, findings)."""
    findings: list[dict] = []
    if not isinstance(plan, dict):
        return plan, findings
    for stage in plan.get("stages") or []:
        if not isinstance(stage, dict):
            continue
        sid = stage.get("stageId") or "?"
        stage["primaryQuestion"] = _clean_plan_text(stage.get("primaryQuestion"), findings, f"{sid}.primaryQuestion")
        branches = stage.get("branches")
        if isinstance(branches, list):
            for b in branches:
                if isinstance(b, dict):
                    b["question"] = _clean_plan_text(b.get("question"), findings, f"{sid}.{b.get('key')}")
        elif isinstance(branches, dict):
            for key, value in branches.items():
                if isinstance(value, str):
                    branches[key] = _clean_plan_text(value, findings, f"{sid}.{key}")
                elif isinstance(value, dict):
                    value["question"] = _clean_plan_text(value.get("question"), findings, f"{sid}.{key}")
                    inner = value.get("branches")
                    if isinstance(inner, dict):
                        for k2, v2 in inner.items():
                            inner[k2] = _clean_plan_text(v2, findings, f"{sid}.{key}.{k2}")
    addendum = plan.get("candidateAddendum")
    if isinstance(addendum, dict):
        addendum["primaryQuestion"] = _clean_plan_text(addendum.get("primaryQuestion"), findings, "candidateAddendum")
    return plan, findings


# ── non-answers ──────────────────────────────────────────────────────────────

_DONT_KNOW_RE = re.compile(
    r"\b(?:not sure|don'?t know|do not know|no idea|can'?t remember|don'?t remember|do not remember|"
    r"would have to check|need to check|not familiar|haven'?t (?:done|worked on|used|gone that deep)|"
    r"never (?:done|used|worked with)|can'?t say|not something i(?:'ve| have) done)\b",
    re.IGNORECASE,
)
# Local addition (improved mode): "nothing more to add" and "I don't have a
# concrete method" are the same honest non-answer; unrecognised, a second one
# tripped the repeated-answer check and Buddy re-asked the same follow-up.
_DONT_KNOW_MORE_RE = re.compile(
    r"\b(?:(?:don'?t|do not) have (?:any )?(?:more|further) (?:detail|details|to add|to say)\b|"
    r"(?:don'?t|do not) have a (?:concrete|clear) (?:method|approach|answer)\b|"
    r"nothing (?:more|else) to add|that'?s all i (?:have|know)|i'?ve covered what i know)",
    re.IGNORECASE,
)
_ASKS_FOR_HELP_RE = re.compile(
    r"\b(?:repeat|say that again|rephrase|what do you mean|didn'?t (?:catch|hear|get) (?:that|it|the question)|"
    r"could you clarify|can you clarify|pardon|come again|one (?:moment|second|minute)|give me a (?:moment|second|minute)|"
    r"hold on|wait)\b",
    re.IGNORECASE,
)


def is_dont_know(answer: str) -> bool:
    """A short, honest "I don't know / I haven't done that" answer."""
    from buddy.config import get_properties

    matched = bool(_DONT_KNOW_RE.search(answer or "")) or (
        get_properties().improved and bool(_DONT_KNOW_MORE_RE.search(answer or "")))
    return matched and len(words(answer)) <= 25


def asks_for_help(answer: str) -> bool:
    """The candidate explicitly asked Buddy to repeat, clarify or wait."""
    text = answer or ""
    return bool(_ASKS_FOR_HELP_RE.search(text)) or (text.strip().endswith("?") and len(words(text)) <= 25)


_LOCATIVE_RE = re.compile(
    r"\b(?:based (?:in|out of)|live in|living in|located in|joining (?:you )?from|calling from|i'?m in|"
    r"i am in|currently in|from|out of|in)\s+(?:the\s+)?[A-Z][a-zA-ZÀ-ſ-]{2,}"
)
_SHORT_PLACE_RE = re.compile(r"^\s*[A-Z][a-zA-ZÀ-ſ-]{2,}(?:[ ,]+[A-Z][a-zA-ZÀ-ſ-]{2,}){0,2}\s*[.!]?\s*$")


def mentions_location(answer: str) -> bool:
    """The opening answer names where the candidate is ("I'm based in Pune",
    "Bengaluru."). A background answer that only names an employer does not."""
    text = answer or ""
    return bool(_LOCATIVE_RE.search(text) or _SHORT_PLACE_RE.match(text))


CITY_REASK = "Thanks. And before we go on, which city are you joining from today?"

NEUTRAL_CLOSING = (
    "Thanks for your time today. Our team will review the conversation and follow up with you in the coming days."
)


# ── candidate questions ──────────────────────────────────────────────────────

_QUESTION_START_RE = re.compile(
    r"^\s*(?:so\s+|and\s+|also\s+|um\s+|uh\s+)?(?:what|which|how|why|when|where|who|is|are|does|do|can|could|will|"
    r"would|should)\b",
    re.IGNORECASE,
)
_NO_QUESTIONS_RE = re.compile(
    r"\b(?:no(?:pe)?(?:,)? (?:more )?questions?|nothing (?:else|more|from me)|that'?s (?:all|it)|i'?m good|"
    r"no,? thanks?|no,? thank you|all good)\b",
    re.IGNORECASE,
)


def asks_a_question(text: str) -> bool:
    t = (text or "").strip()
    if not t or _NO_QUESTIONS_RE.search(t):
        return False
    return "?" in t or bool(_QUESTION_START_RE.match(t))


def declines_questions(text: str) -> bool:
    return bool(_NO_QUESTIONS_RE.search(text or ""))


_ROLE_QUESTION_RE = re.compile(r"\b(?:team|role|day to day|day-to-day|work on|responsib|own|scope|focus)\b", re.I)


def answer_from_role_info(question: str, faq: Iterable[str], job_description: Optional[str]) -> Optional[str]:
    """An answer to a candidate's question taken only from what the challenge
    says: a configured FAQ entry ("Q: … A: …") whose question shares most of
    its words with theirs, else the job description's own wording for a
    question about the role or team. None when neither covers it — Buddy then
    promises a follow-up instead of guessing."""
    q_words = set(content_words(question))
    best, best_score = None, 0.0
    for entry in faq or []:
        m = re.fullmatch(r"\s*Q:\s*(.*?)\s+A:\s*(.+?)\s*", entry or "", re.IGNORECASE | re.DOTALL)
        if not m:
            continue
        f_words = set(content_words(m[1]))
        if not f_words or not q_words:
            continue
        score = len(q_words & f_words) / len(f_words)
        if score > best_score:
            best, best_score = m[2].strip(), score
    if best and best_score >= 0.5:
        return best
    jd = (job_description or "").strip()
    if jd and _ROLE_QUESTION_RE.search(question or ""):
        from buddy.config import get_properties

        if get_properties().improved:
            summary = _jd_prose_for(question or "", jd)
            return f"Here's what the role description says: {summary}" if summary else None
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", jd) if s.strip()]
        summary = " ".join(sentences[:2])
        if summary:
            return f"Here's what the role description says: {summary}"
    return None


_JD_HEADING_RE = re.compile(r"^[A-Z0-9 &/,'()-]{4,}$")


def _jd_prose_for(question: str, jd: str, max_sentences: int = 2) -> str:
    """Local fix: two spoken sentences of job-description prose for a candidate's
    question, from the section it is about ("team" -> the about-the-team section,
    "day to day" -> responsibilities). The old reply read the JD's first two
    "sentences" aloud, which on a typical JD is the header line and a heading
    ("Data Analyst | Acme | Mid ABOUT THE TEAM An analytics group...")."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in jd.splitlines():
        s = line.strip()
        if not s:
            continue
        if _JD_HEADING_RE.match(s) and not s.endswith("."):
            sections.append((s.lower(), []))
        elif "|" in s or (len(s.split()) <= 8 and not re.search(r"[.!?]$", s)):
            continue  # a title / company / level line, a bullet label
        else:
            sections[-1][1].append(s)
    q = question.lower()
    wanted = (("team", "about"), ) if re.search(r"\bteam\b", q) else \
        (("responsib", "assignment", "day"), ) if re.search(r"day to day|day-to-day|work on|responsib|scope|focus|own", q) else ()
    chosen = None
    for keys in wanted:
        chosen = next((body for head, body in sections if body and any(k in head for k in keys)), None)
    if chosen is None:
        chosen = next((body for _, body in sections if body), [])
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", " ".join(chosen)) if x.strip()]
    return " ".join(sentences[:max_sentences])


def candidate_question_reply(answer: Optional[str], first: bool) -> str:
    if answer:
        tail = "The recruiting team can go into more detail. Is there anything else you'd like to ask?"
        return f"{answer.rstrip()} {tail}"
    if first:
        return CANDIDATE_QUESTION_REPLY
    return "I'll pass that one on to the recruiting team as well. Anything else?"


CANDIDATE_QUESTION_REPLY = (
    "That's a good question. I don't have those details, so I'll pass it to the recruiting team and they'll "
    "follow up with you. Is there anything else you'd like to ask?"
)

# Said before re-asking the current question when the answer repeats an earlier
# one. The question that follows is the same one, so these say so (QA 13 Dec
# 2026: "let me be more specific" / "something different" followed by the
# identical question read as a mistake).
REPEAT_REDIRECTS = (
    "That sounds close to what you told me earlier. I'm after something more specific for this one.",
    "You covered that a little earlier, but this question is asking about something else.",
)
