"""TechBrain — the live interviewer for the technical_interview track.

Same contract as BrainOrchestrator (`start`, `preload`, `advance`) so the
OrchestratorService runs STT, answer continuation, persistence and audio
exactly as for the other tracks; plus `tick` for the code loop.

Principle (unchanged from Buddy): the LLM proposes, code disposes.

* Code owns the script: sections, phases, time boxes, hints, follow-ups,
  problem selection and every transition.
* Fast paths answer most turns with no LLM call: clarifications from the
  problem's table, hint requests (human-written ladder), "I'm done",
  "repeat that", "how am I doing", section intros, time checks.
* M4-tech is called for free-form speech only. It must pick one action from
  the list code allows; its wording is validated (length, no evaluative
  words, no invented clarifications) and replaced by a template when invalid.
* During coding Buddy stays quiet: a narration returns `silent`, and the
  policy tick (not the LLM) decides when a hint, time check or check-in is due.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import re
import threading
import time
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import desc, select

from buddy.config import get_properties
from buddy.container import Container
from buddy.db import db_session
from buddy.services.buddy.brain.conversation_guard import (
    REPEAT_REDIRECTS,
    find_repeated_answer,
    is_dont_know,
    strip_leading_ack,
)
from buddy.tech import policy, problem_bank
from buddy.tech.clarify import covered_points, detect_intent, edge_case_mention, find_all_clarifications, heuristic_signals, is_question, tokens
from buddy.tech.config import tech_config
from buddy.tech.constants import (
    ACTIONS,
    BEHAVIORAL_KEY_POINTS,
    CODE_SECTIONS,
    EVALUATIVE_WORDS,
    LEVEL_DIFFICULTY,
    PHASE_APPROACH,
    PHASE_CLARIFY,
    PHASE_CODE,
    PHASE_COMPLEXITY,
    PHASE_DISCUSS,
    PHASE_FOLLOWUP,
    PHASE_TEST,
    PHASE_WRAP,
    QUIET_PHASES,
    SECTION_BEHAVIORAL,
    SECTION_CLOSE,
    SECTION_CODING,
    SECTION_DEEP_DIVE,
    SECTION_DESIGN,
    SECTION_DISCUSSION,
    SECTION_INTRO,
    SECTION_QUESTIONS,
    SECTION_WARMUP,
)
from buddy.tech.llm import call_json, clean_text, warm_up
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot, BuddyTechHint, BuddyTechSection
from buddy.tech.plan import load_tech_plan
from buddy.tech.policy import TEMPLATES
from buddy.tech.state import minutes_since, new_state, now_ms, section_state, set_phase, skip_time

logger = logging.getLogger("buddy.tech.brain")

# Seconds a model may spend rewording a hint the policy tick gives on its own
# (BUDDY_TECH_HINT_LLM on); the verbatim ladder text is the fallback.
POLICY_HINT_BUDGET_S = 8.0

_EVAL_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in EVALUATIVE_WORDS) + r"|nice|exactly)\b", re.I)
_MAX_QUESTIONS_TURNS = 4
# Praise the model adds despite the prompt ("That's an interesting approach.").
# Sentences containing these are dropped from model-written lines (X2).
_PRAISE_RE = re.compile(
    r"\b(good|great|interesting|solid|smart|clever|nice|excellent|perfect|impressive|awesome|brilliant|exactly|"
    r"correct|well done|love|fantastic|wonderful|spot on|practical|reasonable|thoughtful|sensible|valid|fair|"
    r"insightful|thorough|strong|impressed)\b",
    re.I,
)
# Any sentence that assesses the answer ("That sounds like…", "That's a … approach").
_ASSESS_RE = re.compile(
    r"^(that|this|it)('s|’s| is| was| sounds| seems| looks)\b|\b(approach|answer|idea|solution|thinking|point)\b[^?]*[.!]$",
    re.I,
)
# Probes that hand over the answer ("Have you considered reading the query plan?").
_LEADING_RE = re.compile(
    r"\b(have you (thought about|considered|tried)|did you (think about|consider)|what about (using|adding|reading)|"
    r"you (could|should|might want to)|consider (using|adding)|why not)\b",
    re.I,
)


# "Sure, let me look" after the offer to fix failing tests: they are fixing it.
_WILL_FIX_RE = re.compile(r"\b(?:yes|yeah|sure|ok(?:ay)?|let me|i'?ll (?:look|fix|check|try)|looking|fixing|one sec)\b", re.I)

_TEST_WORDS_RE = re.compile(
    r"\b(?:tests?|testing|cases?|examples?|inputs?|empty|edge|null|none|zero|negative|duplicates?|large|assert|expect(?:ed)?|boundary)\b",
    re.I,
)


def _is_test_answer(text: str) -> bool:
    """A spoken description of how they would test, not "let me run it"."""
    words = text.split()
    if len(words) < 8:
        return False
    return bool(_TEST_WORDS_RE.search(text))


# Sentences that are themselves the ask ("Walk me through…", "Tell me how…").
_PROMPT_START_RE = re.compile(r"(?:walk me|tell me|describe|explain|talk me|pick|imagine|suppose|say)\b", re.I)


# Lead-ins before a prepared follow-up. Improved mode rotates them (and often
# says nothing) so the candidate does not hear "Okay." before every question.
_FOLLOW_UP_LEADS = ("Okay.", "", "Got it.", "", "Thanks.", "")


def _follow_up_lead(ts: dict) -> str:
    if not get_properties().improved:
        return "Okay."
    n = int(ts.get("followUpLeadTurn") or 0)
    ts["followUpLeadTurn"] = n + 1
    return _FOLLOW_UP_LEADS[n % len(_FOLLOW_UP_LEADS)]


def _strip_praise(text: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [x for x in sentences if x and not _PRAISE_RE.search(x) and not (_ASSESS_RE.search(x) and not x.endswith("?"))]
    return " ".join(kept).strip()

def _m4_schema(allowed: list[str], wanted: list[str], probe_ids: list[str]) -> dict[str, Any]:
    """The smallest output shape this turn needs: utterance first (so it can
    later be streamed), then the action, then only the signals the phase
    reads. Fewer output tokens is the main live-latency lever."""
    props: dict[str, Any] = {
        "utterance": {"type": "string"},
        "action": {"type": "string", "enum": allowed},
    }
    if "answer_clarification" in allowed:
        props["clarificationMatched"] = {"type": "string"}
    if probe_ids:
        props["probePoint"] = {"type": "string", "enum": probe_ids}
    if wanted:
        props["signals"] = {"type": "object", "properties": {k: policy.SIGNAL_SCHEMAS[k] for k in wanted}}
    return {"type": "object", "properties": props, "required": ["utterance", "action"]}


def _gate(text: str) -> str:
    from buddy.services.buddy.brain.tone_gate import apply_tone_gate

    if not text:
        return text
    try:
        return apply_tone_gate(text)["question"]
    except Exception:  # noqa: BLE001
        return text


def _join(*parts: Optional[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def _fmt_value(value: Any, limit: int = 60) -> str:
    import json

    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class TechBrain:
    def __init__(self) -> None:
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._inflight: dict[str, float] = {}
        self._done_at: dict[str, float] = {}

    # ── locking ───────────────────────────────────────────────────────────
    def _lock(self, session_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def _advance_recent(self, session_id: str) -> bool:
        started = self._inflight.get(session_id)
        if started and time.time() - started < 120:
            return True
        return time.time() - self._done_at.get(session_id, 0) < 1.5

    # ── state row ─────────────────────────────────────────────────────────
    @staticmethod
    def _state_row(session_id: str):
        from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator

        return Container.get(BrainOrchestrator)._ensure_state(session_id)

    @staticmethod
    def _write_tech_state(session_id: str, ts: dict[str, Any]) -> None:
        from buddy.models.buddy import BuddyInterviewState

        with db_session() as s:
            row = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)).first()
            if row is not None:
                row.tech_state = dict(ts)

    def skip_time(self, session_id: str, away_ms: int) -> None:
        """The candidate was away: move every clock forward by that much."""
        with self._lock(session_id):
            ts = self._read_tech_state(session_id)
            if ts and ts.get("v"):
                self._write_tech_state(session_id, skip_time(ts, away_ms))

    @staticmethod
    def _read_tech_state(session_id: str) -> Optional[dict[str, Any]]:
        from buddy.models.buddy import BuddyInterviewState

        with db_session() as s:
            row = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)).first()
            return dict(row.tech_state) if row is not None and isinstance(row.tech_state, dict) else None

    @staticmethod
    def _save_plan(session_id: str, plan: dict[str, Any]) -> None:
        from buddy.models.buddy import BuddyInterviewPlan

        with db_session() as s:
            row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
            if row is not None:
                row.plan_json = dict(plan)

    @staticmethod
    def _audit(session_id: str, event: str, payload: dict[str, Any]) -> None:
        from buddy.services.buddy.audit_log_service import AuditLogService

        try:
            Container.get(AuditLogService).append(session_id, "system", None, event, payload)
        except Exception as err:  # noqa: BLE001 - never fail the turn, but do not lose it silently
            logger.warning("[TechBrain] audit event not recorded %s", {"sessionId": session_id, "event": event, "error": repr(err)[:200]})

    @staticmethod
    def _note_live() -> None:
        from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

        client = Container.get(BrainLlmClient)
        if hasattr(client, "note_live_activity"):
            client.note_live_activity()

    # ── public contract ──────────────────────────────────────────────────
    def start(self, session_id: str) -> dict[str, Any]:
        plan = load_tech_plan(session_id)
        row = self._state_row(session_id)
        ts = row.tech_state if isinstance(row.tech_state, dict) and row.tech_state.get("v") else None
        if ts is None:
            ts = new_state()
            section_state(ts, plan["sections"][0]["sectionId"])
            ts["lastAlanText"] = plan["opening"]
            self._write_tech_state(session_id, ts)
            self._upsert_section_row(session_id, plan["sections"][0], started=True)
            first = plan["opening"]
        else:
            # Reconnect: re-pose whatever Buddy last said.
            first = ts.get("lastAlanText") or plan["opening"]
        self._warm(plan, ts, session_id)
        self._note_live()
        sec = plan["sections"][ts.get("sectionIdx", 0)]
        return {"firstQuestion": _gate(first), "stageId": sec["sectionId"]}

    def preload(self, session_id: str) -> dict[str, Any]:
        self._inflight[session_id] = time.time()
        plan = load_tech_plan(session_id)
        state = self._state_row(session_id)
        return {"plan": plan, "state": state}

    def advance(self, args: dict[str, Any]) -> dict[str, Any]:
        session_id = args["sessionId"]
        lock = self._lock(session_id)
        lock.acquire()
        try:
            self._note_live()
            plan = args.get("preloadedPlan") or load_tech_plan(session_id)
            state_row = args.get("preloadedState") or self._state_row(session_id)
            # Re-read under the lock: a policy tick may have written the state
            # between the orchestrator's preload and now, and persisting the
            # preloaded copy would silently undo it.
            latest = self._read_tech_state(session_id)
            source = latest if latest is not None else state_row.tech_state
            ts = dict(source) if isinstance(source, dict) and source.get("v") else new_state()
            candidate_turn = args["candidateTurn"]
            text = (candidate_turn.content_text or "").strip()
            out = self._on_candidate(session_id, args.get("session"), plan, ts, text)
            if out.get("speech"):
                ts["lastAlanAt"] = now_ms()
                ts["lastAlanText"] = out["speech"]
            state_row.tech_state = ts
            sec = plan["sections"][min(ts["sectionIdx"], len(plan["sections"]) - 1)]
            self._audit(session_id, "tech.turn", {
                "sectionId": sec["sectionId"], "phase": ts.get("phase"), "action": out.get("action"),
                "via": out.get("via"), "silent": bool(out.get("silent")), "llmMs": out.get("llmMs"),
            })
            speech = _gate(out.get("speech") or "")
            return {
                "nextQuestion": speech or None,
                "nextStageId": sec["sectionId"],
                "branchFired": out.get("action"),
                "dynamic": out.get("via") == "llm",
                "classification": None,
                "evaluation": None,
                "isWait": False,
                "interviewComplete": bool(out.get("complete")),
                "silent": bool(out.get("silent")) and not speech,
                "persist": {"evalRow": None, "state": state_row, "candidateTurn": candidate_turn},
            }
        finally:
            self._inflight.pop(session_id, None)
            self._done_at[session_id] = time.time()
            lock.release()

    def tick(self, session_id: str, user_id: int, heartbeat: dict[str, Any]) -> dict[str, Any]:
        """Code-loop step. Returns {"turn": view | None, "state": public}."""
        from buddy.services.buddy import reconnect
        from buddy.services.buddy.orchestrator_service import OrchestratorService
        from buddy.services.buddy.types.enums import SessionStatus

        orch = Container.get(OrchestratorService)
        session = orch.session.load_for_candidate(session_id, user_id)
        if session.status != SessionStatus.IN_PROGRESS.value:
            return {"turn": None, "state": self.public_state(session_id)}
        reconnect.resume(session)
        if heartbeat.get("typing") or heartbeat.get("speaking"):
            self._note_live()
        lock = self._lock(session_id)
        if heartbeat.get("speaking") or heartbeat.get("alanSpeaking") or self._advance_recent(session_id):
            return {"turn": None, "state": self.public_state(session_id)}
        if not lock.acquire(blocking=False):
            return {"turn": None, "state": self.public_state(session_id)}
        turn = None
        try:
            plan = load_tech_plan(session_id)
            row = self._state_row(session_id)
            ts = dict(row.tech_state) if isinstance(row.tech_state, dict) and row.tech_state.get("v") else None
            if ts is None or ts.get("done"):
                return {"turn": None, "state": self.public_state(session_id)}
            now = now_ms()
            sec = plan["sections"][ts["sectionIdx"]]
            ss = section_state(ts, sec["sectionId"], sec.get("problemId"))
            activity = load_activity(session_id, sec["sectionId"], ts, heartbeat)
            decision = policy.tick(
                plan=plan, state=ts, section=sec, sec_state=ss, activity=activity, now=now,
                allow_hints=plan.get("policy", {}).get("allowHints", True),
            )
            if decision is None:
                return {"turn": None, "state": self.public_state(session_id, plan=plan, ts=ts)}
            speech, complete = self._apply_tick(session_id, plan, ts, sec, ss, decision, activity)
            if speech:
                ts["lastAlanAt"] = now_ms()
                ts["lastAlanText"] = speech
            self._write_tech_state(session_id, ts)
            if speech:
                cur = plan["sections"][ts["sectionIdx"]]
                turn = orch.emit_interviewer_turn(
                    session, f"brain_{cur['sectionId']}_{decision['action']}", cur["sectionId"], _gate(speech), complete=complete
                )
                self._audit(session_id, "tech.policy", {"sectionId": sec["sectionId"], **{k: v for k, v in decision.items() if k != "template"}})
            return {"turn": turn, "state": self.public_state(session_id, plan=plan, ts=ts)}
        finally:
            lock.release()

    def request_hint(self, session_id: str, user_id: int) -> dict[str, Any]:
        """The candidate pressed "Ask for a hint" (same as saying it)."""
        from buddy.services.buddy.orchestrator_service import OrchestratorService
        from buddy.services.buddy.types.enums import SessionStatus

        orch = Container.get(OrchestratorService)
        session = orch.session.load_for_candidate(session_id, user_id)
        if session.status != SessionStatus.IN_PROGRESS.value:
            return {"turn": None, "state": self.public_state(session_id)}
        lock = self._lock(session_id)
        if not lock.acquire(timeout=20):
            return {"turn": None, "state": self.public_state(session_id)}
        try:
            plan = load_tech_plan(session_id)
            row = self._state_row(session_id)
            ts = dict(row.tech_state) if isinstance(row.tech_state, dict) and row.tech_state.get("v") else None
            if ts is None or ts.get("done"):
                return {"turn": None, "state": self.public_state(session_id)}
            sec = plan["sections"][ts["sectionIdx"]]
            if not sec.get("problemId") or sec["type"] in (SECTION_BEHAVIORAL, SECTION_DISCUSSION, SECTION_DEEP_DIVE):
                return {"turn": None, "state": self.public_state(session_id, plan=plan, ts=ts)}
            ss = section_state(ts, sec["sectionId"], sec.get("problemId"))
            problem = problem_bank.section_problem(sec) or {}
            speech = self._give_hint(session_id, plan, sec, ss, problem, "asked", ts)
            ts["lastAlanAt"], ts["lastAlanText"] = now_ms(), speech
            self._write_tech_state(session_id, ts)
            turn = orch.emit_interviewer_turn(session, f"brain_{sec['sectionId']}_give_hint", sec["sectionId"], _gate(speech))
            return {"turn": turn, "state": self.public_state(session_id, plan=plan, ts=ts)}
        finally:
            self._done_at[session_id] = time.time()
            lock.release()

    def request_done(self, session_id: str, user_id: int) -> dict[str, Any]:
        """The candidate pressed "I'm finished" in the editor (offline_plan 5.4):
        the same as saying "I'm done" while coding, without relying on speech."""
        from buddy.services.buddy.orchestrator_service import OrchestratorService
        from buddy.services.buddy.types.enums import SessionStatus

        orch = Container.get(OrchestratorService)
        session = orch.session.load_for_candidate(session_id, user_id)
        if session.status != SessionStatus.IN_PROGRESS.value:
            return {"turn": None, "state": self.public_state(session_id)}
        lock = self._lock(session_id)
        if not lock.acquire(timeout=20):
            return {"turn": None, "state": self.public_state(session_id)}
        try:
            plan = load_tech_plan(session_id)
            row = self._state_row(session_id)
            ts = dict(row.tech_state) if isinstance(row.tech_state, dict) and row.tech_state.get("v") else None
            if ts is None or ts.get("done"):
                return {"turn": None, "state": self.public_state(session_id)}
            sec = plan["sections"][ts["sectionIdx"]]
            if sec["type"] not in CODE_SECTIONS or ts.get("phase") not in (PHASE_APPROACH, PHASE_CODE, PHASE_TEST):
                return {"turn": None, "state": self.public_state(session_id, plan=plan, ts=ts)}
            ss = section_state(ts, sec["sectionId"], sec.get("problemId"))
            problem = problem_bank.section_problem(sec) or {}
            out = self._after_done(session_id, plan, ts, sec, ss, problem)
            speech = out.get("speech") or ""
            if speech:
                ts["lastAlanAt"], ts["lastAlanText"] = now_ms(), speech
            self._write_tech_state(session_id, ts)
            self._audit(session_id, "tech.done_button", {"sectionId": sec["sectionId"], "action": out.get("action")})
            turn = None
            if speech:
                cur = plan["sections"][min(ts["sectionIdx"], len(plan["sections"]) - 1)]
                turn = orch.emit_interviewer_turn(
                    session, f"brain_{cur['sectionId']}_{out.get('action')}", cur["sectionId"], _gate(speech),
                    complete=bool(out.get("complete")),
                )
            return {"turn": turn, "state": self.public_state(session_id, plan=plan, ts=ts)}
        finally:
            self._done_at[session_id] = time.time()
            lock.release()

    # ── candidate turn ────────────────────────────────────────────────────
    def _on_candidate(self, session_id: str, session: Any, plan: dict, ts: dict, text: str) -> dict[str, Any]:
        sec = plan["sections"][ts["sectionIdx"]]
        stype, phase = sec["type"], ts.get("phase")
        ss = section_state(ts, sec["sectionId"], sec.get("problemId"))
        ss["turns"] += 1
        ts["lastCandidateAt"] = now_ms()
        if ts.get("done"):
            return {"action": "wrap_up", "speech": "", "complete": True, "via": "code"}

        if not text:
            if phase in QUIET_PHASES:
                return {"action": "stay_silent", "silent": True, "via": "code"}
            last = ts.get("lastAlanText") or ""
            if get_properties().improved:
                # Only the open question: the whole previous turn, its "Thanks,
                # that's helpful context" included, used to be read out again.
                if stype in CODE_SECTIONS and phase == PHASE_CLARIFY:
                    last = "Do you have any questions about the problem, or are you ready to start?"
                else:
                    last = self._open_question(last) or last
            return {"action": "repeat", "speech": _join("Sorry, I didn't catch that.", last), "via": "code"}

        intent = detect_intent(text)
        if intent == "repeat":
            return {"action": "repeat", "speech": TEMPLATES["repeat_prefix"] + (ts.get("lastAlanText") or ""), "via": "code"}
        if intent == "progress":
            return {"action": "acknowledge", "speech": TEMPLATES["progress"], "via": "code"}

        if stype == SECTION_INTRO:
            if get_properties().improved:
                # Remembered so a deep-dive answer that only repeats the
                # introduction is recognised as a repeat.
                ts.setdefault("answerMemory", []).append({"s": sec["sectionId"], "t": text[:600]})
            return self._next_section(session_id, plan, ts, lead="Thanks, that's helpful context.", action="acknowledge")
        if stype == SECTION_CLOSE:
            ts["done"] = True
            return {"action": "wrap_up", "speech": "", "complete": True, "via": "code"}
        if stype == SECTION_QUESTIONS:
            return self._on_questions(session_id, plan, ts, sec, ss, text, intent)
        if stype in (SECTION_BEHAVIORAL, SECTION_DEEP_DIVE):
            if intent == "hint":
                return {"action": "acknowledge", "speech": TEMPLATES["discussion_no_hint"], "via": "code"}
            if intent == "question" and len(text.split()) <= 25:
                # "Does it have to be a work project?" — their call; it's their story.
                return {"action": "acknowledge", "speech": TEMPLATES["your_choice"], "via": "code"}
            before = len(ss.get("coveredPoints") or [])
            return self._honest_lead(self._on_behavioral(session_id, plan, ts, sec, ss, text), ss, text, before)
        if stype in (SECTION_DESIGN, SECTION_DISCUSSION):
            before = len(ss.get("coveredPoints") or [])
            return self._honest_lead(self._on_design(session_id, plan, ts, sec, ss, text, intent), ss, text, before)
        return self._on_coding(session_id, plan, ts, sec, ss, text, intent)

    # coding / warmup
    def _on_coding(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, text: str, intent: Optional[str]) -> dict:
        problem = problem_bank.section_problem(sec) or {}
        phase = ts["phase"]

        if intent == "hint":
            speech = self._give_hint(session_id, plan, sec, ss, problem, "asked", ts)
            return {"action": "give_hint", "speech": speech, "via": "code"}

        if intent == "question":
            rows = find_all_clarifications(text, problem.get("clarifications", []))
            if rows:
                for r in rows:
                    if r["q"] not in ss["clarificationsAsked"]:
                        ss["clarificationsAsked"].append(r["q"])
                return {"action": "answer_clarification", "speech": " ".join(r["a"] for r in rows), "via": "fast_path"}

        if intent == "done" and phase in (PHASE_CODE, PHASE_TEST, PHASE_APPROACH):
            return self._after_done(session_id, plan, ts, sec, ss, problem)
        if (
            get_properties().improved
            and "fix_tests" in ss["asked"]
            and phase == PHASE_TEST
            and intent not in ("question", "hint")
            and not _WILL_FIX_RE.search(text)
        ):
            # Local addition: they were offered another look at the failing
            # tests and did not take it — move on rather than ask again.
            return self._after_done(session_id, plan, ts, sec, ss, problem)
        if intent in ("done", "no_more") and phase in (PHASE_COMPLEXITY, PHASE_FOLLOWUP, PHASE_WRAP):
            return self._next_section(session_id, plan, ts, lead="Okay, thanks for walking me through that.", action="wrap_up")

        activity = load_activity(session_id, sec["sectionId"], ts, {})
        heur = heuristic_signals(text)
        # Code is already on the page: the candidate has moved past planning.
        if phase in (PHASE_CLARIFY, PHASE_APPROACH) and int(activity.get("codeChars") or 0) >= 40 and intent != "question":
            self._absorb_signals(ss, heur)
            set_phase(ts, sec["sectionId"], PHASE_CODE)
            phase = PHASE_CODE
        if phase in (PHASE_CLARIFY, PHASE_APPROACH) and intent != "question" and heur["statedApproach"] and heur["statedComplexity"]:
            # Approach and complexity both stated: code can compare the
            # complexity with the problem's optimum, so no model call is needed.
            from buddy.tech.profile import meets_optimal

            self._absorb_signals(ss, {**heur, "approachOptimal": meets_optimal(heur["statedComplexity"], (problem.get("optimalComplexity") or {}).get("time"))})
            if phase == PHASE_CLARIFY:
                set_phase(ts, sec["sectionId"], PHASE_APPROACH)
            return self._approach_next(ts, sec, ss, problem, "", None)
        if (
            get_properties().improved
            and phase == PHASE_TEST
            and "test" in ss["asked"]
            and "test_answered" not in ss["asked"]
            and "fix_tests" not in ss["asked"]
            and intent != "question"
            and _is_test_answer(text)
        ):
            # Local fix (offline_plan 5.1): Buddy asked "how would you test
            # this?" and the candidate answered out loud. The test phase is a
            # quiet phase, so that answer used to get silence; take it as the
            # answer and move on.
            ss["asked"].append("test_answered")
            ss["verbalTestPlan"] = clean_text(text, 60)
            edge = edge_case_mention(text)
            if edge and edge not in ss["edgeCasesRaised"]:
                ss["edgeCasesRaised"].append(edge)
            return self._after_done(session_id, plan, ts, sec, ss, problem)
        if phase in QUIET_PHASES and intent != "question":
            # Thinking aloud while coding: Buddy stays quiet, and that decision
            # needs no model. Questions, hints and "I'm done" were handled
            # above; edge cases mentioned in passing are still recorded.
            edge = edge_case_mention(text)
            if edge and edge not in ss["edgeCasesRaised"]:
                ss["edgeCasesRaised"].append(edge)
            if heur["statedComplexity"]:
                ss["complexityStated"] = ss.get("complexityStated") or heur["statedComplexity"]
            return {"action": "stay_silent", "silent": True, "via": "code"}
        good_answer = None
        if phase == PHASE_FOLLOWUP and ss["followUpIdx"] > 0:
            good_answer = ((sec.get("followUps") or [{}])[ss["followUpIdx"] - 1] or {}).get("expectedAnswer")
        out = self._m4(session_id, plan, ts, sec, ss, problem, text, activity, good_answer=good_answer)
        if out is None:
            self._absorb_signals(ss, heur)
            return self._coding_fallback(session_id, plan, ts, sec, ss, problem, text, intent)
        action, utterance, signals = out["action"], out["utterance"], out["signals"]
        # Fill what the model missed with what code can see for itself.
        if not signals.get("statedComplexity"):
            signals["statedComplexity"] = heur["statedComplexity"]
        if not signals.get("statedApproach") and phase in (PHASE_CLARIFY, PHASE_APPROACH):
            signals["statedApproach"] = heur["statedApproach"]
        self._absorb_signals(ss, signals)

        if action == "give_hint":
            return {"action": action, "speech": self._give_hint(session_id, plan, sec, ss, problem, "asked", ts), "via": "llm", "llmMs": out["ms"]}
        if action == "answer_clarification":
            return {"action": action, "speech": out["clarification"] or TEMPLATES["defer_unknown"], "via": "llm", "llmMs": out["ms"]}
        if action == "defer_unknown":
            ss["deferred"] += 1
            return {"action": action, "speech": utterance or TEMPLATES["defer_unknown"], "via": "llm", "llmMs": out["ms"]}

        if phase == PHASE_CLARIFY:
            if ss.get("approachStated") or action == "ask_approach":
                set_phase(ts, sec["sectionId"], PHASE_APPROACH)
                return self._approach_next(ts, sec, ss, problem, utterance if action != "ask_approach" else utterance or TEMPLATES["ask_approach"], out["ms"])
            return {"action": action, "speech": utterance or TEMPLATES["ack"], "via": "llm", "llmMs": out["ms"]}
        if phase == PHASE_APPROACH:
            return self._approach_next(ts, sec, ss, problem, utterance if action in ("probe", "acknowledge") else "", out["ms"], llm_action=action)
        if phase in (PHASE_CODE, PHASE_TEST):
            if get_properties().improved and utterance and _repeats(utterance, ts.get("lastAlanText") or ""):
                # Local addition: the model echoed Buddy's previous line back as
                # its own; never say the same thing twice in a row.
                return {"action": "stay_silent", "silent": True, "via": "llm", "llmMs": out["ms"]}
            if action == "suggest_test":
                ss["asked"].append("test")
                set_phase(ts, sec["sectionId"], PHASE_TEST)
                return {"action": action, "speech": utterance or TEMPLATES["suggest_test"], "via": "llm", "llmMs": out["ms"]}
            if signals.get("doneWithSection"):
                return self._after_done(session_id, plan, ts, sec, ss, problem)
            if action == "stay_silent" or not signals.get("addressedAlan"):
                return {"action": "stay_silent", "silent": True, "via": "llm", "llmMs": out["ms"]}
            return {"action": action, "speech": utterance or TEMPLATES["ack"], "via": "llm", "llmMs": out["ms"]}
        if phase == PHASE_COMPLEXITY:
            if ss.get("complexityStated"):
                return self._to_followups(session_id, plan, ts, sec, ss, lead="Okay.")
            if "complexity_again" not in ss["asked"]:
                ss["asked"].append("complexity_again")
                return {"action": "ask_complexity", "speech": utterance or TEMPLATES["ask_complexity"], "via": "llm", "llmMs": out["ms"]}
            return self._to_followups(session_id, plan, ts, sec, ss, lead="Okay.")
        if phase == PHASE_FOLLOWUP:
            if action == "probe" and ss["probesUsed"] < 1 and utterance and not any(
                _repeats(utterance, prev) for prev in [ts.get("lastAlanText", ""), *ss.setdefault("probesAsked", [])]
            ):
                ss["probesUsed"] += 1
                ss["probesAsked"].append(utterance)
                return {"action": "probe", "speech": utterance, "via": "llm", "llmMs": out["ms"]}
            return self._to_followups(session_id, plan, ts, sec, ss, lead="Got it.")
        return self._next_section(session_id, plan, ts, lead="Okay, thanks.", action="wrap_up")

    def _coding_fallback(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, problem: dict, text: str, intent: Optional[str]) -> dict:
        """No LLM (unavailable / invalid): deterministic behaviour per phase."""
        phase = ts["phase"]
        if intent == "question":
            return {"action": "defer_unknown", "speech": TEMPLATES["defer_unknown"], "via": "fallback"}
        if phase == PHASE_CLARIFY:
            set_phase(ts, sec["sectionId"], PHASE_APPROACH)
            if ss.get("approachStated"):
                return self._approach_next(ts, sec, ss, problem, "", None)
            ss["asked"].append("approach")
            return {"action": "ask_approach", "speech": TEMPLATES["clarify_overrun"], "via": "fallback"}
        if phase == PHASE_APPROACH:
            if len(text.split()) >= 12 and not ss.get("approachStated"):
                ss["approachStated"] = clean_text(text, 20)
                ss["approachAt"] = now_ms()
            return self._approach_next(ts, sec, ss, problem, "", None)
        if phase in QUIET_PHASES:
            return {"action": "stay_silent", "silent": True, "via": "fallback"}
        if phase == PHASE_COMPLEXITY:
            ss["complexityStated"] = ss.get("complexityStated") or clean_text(text, 15)
            return self._to_followups(session_id, plan, ts, sec, ss, lead="Okay.")
        if phase == PHASE_FOLLOWUP:
            return self._to_followups(session_id, plan, ts, sec, ss, lead="Got it.")
        return self._next_section(session_id, plan, ts, lead="Okay, thanks.", action="wrap_up")

    def _approach_next(self, ts: dict, sec: dict, ss: dict, problem: dict, lead: str, ms: Optional[int], llm_action: Optional[str] = None) -> dict:
        """Approach phase decision, in code: complexity → can-we-do-better → code."""
        via = "llm" if ms is not None else "code"
        if not ss.get("approachStated"):
            if "approach" not in ss["asked"]:
                ss["asked"].append("approach")
                # A probe M4 wrote about what they said beats the generic ask.
                speech = lead if (llm_action == "probe" and lead) else TEMPLATES["ask_approach"]
                return {"action": "ask_approach", "speech": speech, "via": via, "llmMs": ms}
            if llm_action == "probe" and lead and ss["probesUsed"] < 2:
                ss["probesUsed"] += 1
                return {"action": "probe", "speech": lead, "via": via, "llmMs": ms}
            set_phase(ts, sec["sectionId"], PHASE_CODE)
            return {"action": "move_on_phase", "speech": TEMPLATES["approach_overrun"], "via": via, "llmMs": ms}
        if not ss.get("complexityStated") and "complexity" not in ss["asked"] and not _is_sql(problem):
            ss["asked"].append("complexity")
            return {"action": "ask_complexity", "speech": _join("Okay.", "And what would the time and space complexity of that be?"), "via": via, "llmMs": ms}
        if ss.get("approachOptimal") is False and "better" not in ss["asked"] and problem.get("optimalComplexity"):
            ss["asked"].append("better")
            return {"action": "ask_better", "speech": "Okay. Do you think we could do better than that?", "via": via, "llmMs": ms}
        set_phase(ts, sec["sectionId"], PHASE_CODE)
        return {"action": "acknowledge", "speech": TEMPLATES["go_code"], "via": via, "llmMs": ms}

    def _after_done(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, problem: dict) -> dict:
        runs = _section_runs(session_id, sec["sectionId"])
        tested = bool(runs)
        last = runs[-1] if runs else None
        failing = bool(last is not None and (last.total or 0) > 0 and (last.passed or 0) < (last.total or 0))
        if get_properties().improved and failing:
            # Local addition: "I'm done" with failing tests. Say so once and give
            # the candidate the chance to fix it; if they finish again with the
            # tests still failing, skip the extension questions (which assume a
            # working solution) and move on.
            if "fix_tests" not in ss["asked"]:
                ss["asked"].append("fix_tests")
                set_phase(ts, sec["sectionId"], PHASE_TEST)
                return {
                    "action": "suggest_test",
                    "speech": (
                        f"Before we move on: your last run passed {last.passed} of {last.total} visible tests. "
                        "Would you like to take another look at the failing cases?"
                    ),
                    "via": "code",
                }
            ss["endedFailing"] = True
            return self._next_section(
                session_id, plan, ts,
                lead="Okay, let's leave that problem there; the remaining test cases are still failing.",
                action="wrap_up",
            )
        if not tested and "test" not in ss["asked"]:
            ss["asked"].append("test")
            set_phase(ts, sec["sectionId"], PHASE_TEST)
            return {"action": "suggest_test", "speech": _join("Okay.", TEMPLATES["suggest_test"]), "via": "code"}
        if not ss.get("complexityStated") and "complexity_final" not in ss["asked"] and not _is_sql(problem):
            ss["asked"].append("complexity_final")
            set_phase(ts, sec["sectionId"], PHASE_COMPLEXITY)
            return {"action": "ask_complexity", "speech": _join("Okay.", TEMPLATES["ask_complexity"]), "via": "code"}
        return self._to_followups(session_id, plan, ts, sec, ss, lead="Okay.")

    def _to_followups(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, lead: str) -> dict:
        follow_ups = sec.get("followUps") or []
        left = policy.section_minutes_left(sec, ts["sectionStartedAt"], now_ms())
        idx = ss["followUpIdx"]
        if idx < len(follow_ups) and left >= 3.0:
            ss["followUpIdx"] += 1
            ss["followUpsDone"].append(follow_ups[idx].get("id", str(idx)))
            ss["probesUsed"] = 0
            set_phase(ts, sec["sectionId"], PHASE_FOLLOWUP)
            return {"action": "follow_up", "speech": _join(lead, follow_ups[idx]["spoken"]), "via": "code"}
        return self._next_section(session_id, plan, ts, lead="Okay, let's pause that problem there, thanks for working through it.", action="wrap_up")

    # key points ────────────────────────────────────────────────────────────
    @staticmethod
    def _key_points(problem: dict, section_type: str) -> list[dict[str, Any]]:
        points = (problem.get("extra") or {}).get("keyPoints") or []
        if not points and section_type == SECTION_BEHAVIORAL:
            points = BEHAVIORAL_KEY_POINTS
        return points

    @staticmethod
    def _cover(ss: dict, text: str, points: list[dict[str, Any]]) -> None:
        covered = ss.setdefault("coveredPoints", [])
        for pid in covered_points(text, points):
            if pid not in covered:
                covered.append(pid)

    @staticmethod
    def _uncovered(ss: dict, points: list[dict[str, Any]], remaining_follow_ups: list[dict]) -> list[dict[str, Any]]:
        """Points not covered, not probed yet, and not about to be asked by a
        prepared follow-up anyway."""
        done = set(ss.get("coveredPoints") or []) | set(ss.get("probedPoints") or [])
        upcoming = [f.get("spoken", "") for f in remaining_follow_ups]

        def asked_later(p: dict[str, Any]) -> bool:
            return any(
                _overlaps(p.get("probe", ""), q) or _overlaps(p.get("point", ""), q) or covered_points(q, [p])
                for q in upcoming
            )

        return [p for p in points if p["id"] not in done and not asked_later(p)]

    def _probe_turn(
        self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, problem: dict, text: str,
        uncovered: list[dict[str, Any]], next_follow_up: Optional[str] = None,
    ) -> Optional[dict]:
        """One probe aimed at an uncovered key point: worded by m4_tech to build
        on what the candidate said, or the human-written probe when the model
        is unavailable. None when the model decides a probe isn't useful."""
        out = self._m4(session_id, plan, ts, sec, ss, problem, text, {}, next_follow_up=next_follow_up, uncovered=uncovered)
        previous = [ts.get("lastAlanText", ""), *ss.setdefault("probesAsked", [])]
        if next_follow_up:
            # A probe that duplicates the next prepared question wastes a turn.
            previous.append(next_follow_up)
        if out is not None:
            self._absorb_signals(ss, out["signals"])
            if out["action"] == "answer_clarification" and out["clarification"]:
                return {"action": "answer_clarification", "speech": out["clarification"], "via": "llm", "llmMs": out["ms"]}
            if out["action"] == "defer_unknown":
                return {"action": "defer_unknown", "speech": out["utterance"] or TEMPLATES["defer_unknown"], "via": "llm", "llmMs": out["ms"]}
            if out["action"] != "probe":
                return None
            point = out.get("probePoint") or uncovered[0]["id"]
            speech, via, ms = out["utterance"], "llm", out["ms"]
            if not speech or not speech.rstrip().endswith("?") or _LEADING_RE.search(speech) or any(_repeats(speech, q) for q in previous):
                # A probe that isn't a question, leads the candidate, or repeats
                # an earlier line wastes the turn: ask the neutral human-written
                # probe for that point instead.
                human = next((p for p in uncovered if p["id"] == point), uncovered[0])
                point, speech, via = human["id"], human.get("probe", ""), "llm+human"
                if not speech or any(_repeats(speech, q) for q in previous):
                    return None
        else:
            point, speech, via, ms = uncovered[0]["id"], uncovered[0].get("probe", ""), "fallback", None
            if not speech or any(_repeats(speech, q) for q in previous):
                return None
        ss["probesUsed"] += 1
        ss["probesAsked"].append(speech)
        ss.setdefault("probedPoints", []).append(point)
        return {"action": "probe", "speech": speech, "via": via, "llmMs": ms, "probePoint": point}

    # design / technical discussion
    def _on_design(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, text: str, intent: Optional[str]) -> dict:
        problem = problem_bank.section_problem(sec) or {}
        points = self._key_points(problem, sec["type"])
        repeat = self._check_repeat(ts, sec, ss, text) if intent not in ("hint", "question") else None
        if repeat is not None and repeat.get("speech"):
            return repeat
        self._cover(ss, text, points)
        self._skip_covered_follow_ups(ts, sec, ss)
        if intent == "hint":
            if not problem.get("hintLadder"):
                # Verbal screen: no hint ladder — invite reasoning instead.
                return {"action": "acknowledge", "speech": TEMPLATES["discussion_no_hint"], "via": "code"}
            return {"action": "give_hint", "speech": self._give_hint(session_id, plan, sec, ss, problem, "asked", ts), "via": "code"}
        if intent == "question":
            rows = find_all_clarifications(text, problem.get("clarifications", []))
            if rows:
                for r in rows:
                    if r["q"] not in ss["clarificationsAsked"]:
                        ss["clarificationsAsked"].append(r["q"])
                return {"action": "answer_clarification", "speech": " ".join(r["a"] for r in rows), "via": "fast_path"}
        follow_ups = sec.get("followUps") or []
        idx = ss["followUpIdx"]
        left = policy.section_minutes_left(sec, ts["sectionStartedAt"], now_ms())
        probe_cap = 1 if sec["type"] == SECTION_DISCUSSION else 2
        uncovered = self._uncovered(ss, points, follow_ups[idx:])
        # The model is only worth its ~2–6 s when a probe is still allowed and
        # there is something important the candidate hasn't covered (or a
        # question the table couldn't answer). Otherwise the next prepared
        # follow-up goes out immediately.
        can_probe = ss["probesUsed"] < probe_cap and bool(uncovered) and len(text.split()) >= 6 and left >= 2 and repeat is None
        if intent == "question" or can_probe:
            turn = self._probe_turn(session_id, plan, ts, sec, ss, problem, text, uncovered or points[:1], follow_ups[idx]["spoken"] if idx < len(follow_ups) else None)
            if turn is not None:
                return turn
        if idx < len(follow_ups) and left >= 3:
            ss["followUpIdx"] += 1
            ss["probesUsed"] = 0
            ss["followUpsDone"].append(follow_ups[idx].get("id", str(idx)))
            return {"action": "follow_up", "speech": _join(_follow_up_lead(ts), follow_ups[idx]["spoken"]), "via": "code"}
        return self._next_section(session_id, plan, ts, lead="Thanks, that was a useful discussion.", action="wrap_up")

    @staticmethod
    def _honest_lead(out: dict, ss: dict, text: str, covered_before: int) -> dict:
        """Local addition (improved mode): no "Makes sense." / "Okay." in front
        of the next question after a weak answer — one that covered no new key
        point and was short, or an "I don't know"."""
        if not get_properties().improved or not out.get("speech"):
            return out
        covered_now = len(ss.get("coveredPoints") or [])
        weak = is_dont_know(text) or (covered_now == covered_before and len(text.split()) < 20)
        if weak and out.get("action") in ("probe", "follow_up", "acknowledge", "wrap_up"):
            stripped = strip_leading_ack(out["speech"])
            if stripped and stripped != out["speech"]:
                out = {**out, "speech": stripped[0].upper() + stripped[1:]}
        return out

    # ── conversation memory (improved mode) ──────────────────────────────────
    @staticmethod
    def _check_repeat(ts: dict, sec: dict, ss: dict, text: str) -> Optional[dict]:
        """Local addition. Remembers every spoken answer (across sections) and
        handles a recycled one: the first time in a section Buddy says so and
        asks the open question again, more pointedly; after that the answer is
        recorded as a non-answer and the section moves on without probing.
        Returns the redirect turn, {"skipProbe": True}, or None."""
        if not get_properties().improved or not text:
            return None
        memory = ts.setdefault("answerMemory", [])
        earlier = [m.get("t", "") for m in memory]
        memory.append({"s": sec["sectionId"], "t": text[:600]})
        del memory[:-40]
        if is_dont_know(text) or find_repeated_answer(text, [e for e in earlier if not is_dont_know(e)]) is None:
            return None
        ss["repeatedAnswers"] = int(ss.get("repeatedAnswers") or 0) + 1
        open_question = TechBrain._open_question(ts.get("lastAlanText") or "")
        if ss["repeatedAnswers"] == 1 and open_question:
            lead = REPEAT_REDIRECTS[ts.get("sectionIdx", 0) % len(REPEAT_REDIRECTS)]
            return {"action": "repeat_redirect", "speech": _join(lead, open_question), "via": "code"}
        return {"skipProbe": True}

    @staticmethod
    def _open_question(last_buddy_text: str) -> str:
        """The question Buddy last asked, without the lead-in before it."""
        body = strip_leading_ack(last_buddy_text)
        sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", body) if s.strip()]
        idx = next((i for i in range(len(sentences) - 1, -1, -1) if sentences[i].endswith("?")), None)
        if idx is None:
            # "…Walk me through what you do, step by step." is the open ask too.
            last = sentences[-1] if sentences else ""
            return last if _PROMPT_START_RE.match(last) else ""
        # A short question leans on the sentence before it ("Tell me how you
        # approach a slow query. What do you look at first?"): keep both.
        if idx > 0 and len(sentences[idx].split()) < 9 and _PROMPT_START_RE.match(sentences[idx - 1]):
            return f"{sentences[idx - 1]} {sentences[idx]}"
        return sentences[idx]

    @staticmethod
    def _section_answers(ts: dict, sec: dict) -> list[str]:
        return [m.get("t", "") for m in ts.get("answerMemory") or [] if m.get("s") == sec["sectionId"]]

    @staticmethod
    def _follow_up_covered(follow_up: dict, answers: list[str]) -> bool:
        """A prepared follow-up the candidate already answered on their own
        ("for ten times the load I would…" before "what breaks at ten times the
        load?"). Uses the follow-up's `coveredIf` phrases; follow-ups without
        them are always asked."""
        rule = follow_up.get("coveredIf") or {}
        phrases = [p.lower() for p in rule.get("keywords") or []]
        if not phrases:
            return False
        need = max(1, int(rule.get("min") or 1))
        return any(sum(1 for p in phrases if p in a.lower()) >= need for a in answers)

    def _skip_covered_follow_ups(self, ts: dict, sec: dict, ss: dict) -> None:
        if not get_properties().improved:
            return
        follow_ups = sec.get("followUps") or []
        answers = self._section_answers(ts, sec)
        while ss["followUpIdx"] < len(follow_ups) and self._follow_up_covered(follow_ups[ss["followUpIdx"]], answers):
            skipped = follow_ups[ss["followUpIdx"]]
            ss.setdefault("followUpsSkipped", []).append(skipped.get("id", str(ss["followUpIdx"])))
            ss["followUpIdx"] += 1

    # behavioral
    def _on_behavioral(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, text: str) -> dict:
        problem = problem_bank.section_problem(sec) or {}
        points = self._key_points(problem, sec["type"])
        repeat = self._check_repeat(ts, sec, ss, text)
        if repeat is not None and repeat.get("speech"):
            return repeat
        self._cover(ss, text, points)
        self._skip_covered_follow_ups(ts, sec, ss)
        follow_ups = sec.get("followUps") or []
        idx = ss["followUpIdx"]
        left = policy.section_minutes_left(sec, ts["sectionStartedAt"], now_ms())
        uncovered = self._uncovered(ss, points, follow_ups[idx:])
        # One probe per question, aimed at a missing STAR element (their own
        # decision, a measured outcome, reflection) — before the prepared
        # follow-ups, which the probe never consumes.
        # A deep dive digs harder (2 probes) than a behavioral question (1).
        probe_cap = 2 if sec["type"] == SECTION_DEEP_DIVE else 1
        if repeat is not None:
            probe_cap = 0
        if ss["probesUsed"] < probe_cap and uncovered and len(text.split()) >= 12 and left >= 1.5:
            nxt = follow_ups[idx]["spoken"] if idx < len(follow_ups) else None
            turn = self._probe_turn(session_id, plan, ts, sec, ss, problem, text, uncovered, nxt)
            if turn is not None:
                return turn
        if idx < len(follow_ups) and left >= 1.5 and len(text.split()) >= 4:
            ss["followUpIdx"] += 1
            ss["followUpsDone"].append(follow_ups[idx].get("id", str(idx)))
            return {"action": "follow_up", "speech": _join(_follow_up_lead(ts), follow_ups[idx]["spoken"]), "via": "code"}
        return self._next_section(session_id, plan, ts, lead="Thanks.", action="wrap_up")

    # candidate questions
    def _on_questions(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, text: str, intent: Optional[str]) -> dict:
        if intent in ("no_more", "done") or ss["turns"] > _MAX_QUESTIONS_TURNS:
            return self._next_section(session_id, plan, ts, lead="", action="wrap_up")
        answer = _configured_faq_answer(text, plan.get("companyFaq") or [])
        if answer:
            return {"action": "answer_candidate_question", "speech": _join(answer, "Anything else you'd like to ask?"), "via": "code"}
        out = self._m4(session_id, plan, ts, sec, ss, {}, text, {})
        if out is not None and out["action"] == "wrap_up":
            return self._next_section(session_id, plan, ts, lead="", action="wrap_up")
        answer = out["utterance"] if out is not None and out["action"] == "answer_candidate_question" and out["utterance"] else TEMPLATES["faq_unknown"]
        if answer == TEMPLATES["faq_unknown"] and get_properties().improved and intent != "question" and not is_question(text):
            # Local fix (QA 13 Dec 2026): "That's a good question" was said to
            # statements too ("we used Grafana for monitoring").
            answer = TEMPLATES["faq_statement"]
        return {"action": "answer_candidate_question", "speech": _join(answer, "Anything else you'd like to ask?"), "via": "llm" if out else "fallback"}

    # ── sections ──────────────────────────────────────────────────────────
    def _next_section(self, session_id: str, plan: dict, ts: dict, *, lead: str, action: str) -> dict:
        speech, complete = self._advance_section(session_id, plan, ts)
        return {"action": action, "speech": _join(lead, speech), "complete": complete, "via": "code"}

    def _advance_section(self, session_id: str, plan: dict, ts: dict) -> tuple[str, bool]:
        """End the current section and enter the next. Returns (intro speech, complete)."""
        now = now_ms()
        cur = plan["sections"][ts["sectionIdx"]]
        set_phase(ts, cur["sectionId"], PHASE_WRAP, now)
        self._upsert_section_row(session_id, cur, ended=True, phase_times=section_state(ts, cur["sectionId"])["phaseTimes"])
        idx = ts["sectionIdx"] + 1
        # Skip sections there's no time left for (keep questions + close).
        while idx < len(plan["sections"]) - 2 and policy.interview_minutes_left(plan, ts, now) < 4 and plan["sections"][idx]["type"] not in (SECTION_QUESTIONS, SECTION_CLOSE):
            idx += 1
        if idx >= len(plan["sections"]):
            ts["done"] = True
            return plan.get("closing", ""), True
        ts["sectionIdx"] = idx
        ts["sectionStartedAt"] = now
        nxt = plan["sections"][idx]
        if nxt.get("adaptive"):
            self._adapt_problem(session_id, plan, ts, nxt)
        section_state(ts, nxt["sectionId"], nxt.get("problemId"))
        stype = nxt["type"]
        if stype in CODE_SECTIONS:
            ts["phase"] = PHASE_CLARIFY
        else:
            ts["phase"] = PHASE_DISCUSS
        ts["phaseStartedAt"] = now
        self._upsert_section_row(session_id, nxt, started=True)
        if stype == SECTION_CLOSE:
            ts["done"] = True
            return plan.get("closing", ""), True
        if stype == SECTION_QUESTIONS:
            return TEMPLATES["candidate_questions"], False
        self._warm(plan, ts, session_id)
        return nxt.get("problemIntro") or "", False

    def _adapt_problem(self, session_id: str, plan: dict, ts: dict, section: dict) -> None:
        """Warm-up result → main problem difficulty (§9.2). The candidate is
        still scored against the target level."""
        warm = next((s for s in plan["sections"] if s["type"] == SECTION_WARMUP), None)
        if warm is None:
            return
        wss = ts["sections"].get(warm["sectionId"]) or {}
        runs = _section_runs(session_id, warm["sectionId"])
        solved = bool(runs) and runs[-1].passed == runs[-1].total and runs[-1].total > 0
        hints = len(wss.get("hints") or [])
        used = (wss.get("phaseTimes") or {})
        spent = sum(used.values()) / 60 if used else warm["minutes"]
        default, lo, hi, _ = LEVEL_DIFFICULTY.get(plan["targetLevel"], LEVEL_DIFFICULTY["L4"])
        if solved and hints == 0 and spent <= 0.7 * warm["minutes"]:
            want = min(hi, default + 1)
        elif not solved or hints >= 2:
            want = lo
        else:
            return
        current = problem_bank.section_problem(section) or {}
        if current.get("difficulty") == want:
            return
        exclude = {s.get("problemId") for s in plan["sections"] if s.get("problemId")}
        picked = problem_bank.select_problems({"type": SECTION_CODING, "count": 1}, plan["targetLevel"], seed=session_id,
                                              exclude=exclude, difficulty=want, role_families=plan.get("roleFamilies") or [],
                                              coding_topics=plan.get("codingTopics") or [])
        if not picked:
            return
        problem = problem_bank.load_problem(picked[0])
        if problem is None:
            return
        from buddy.tech.plan import _level_follow_ups, deterministic_problem_intro

        section.update(
            problemId=problem["id"],
            pinnedProblem=problem_bank.pinned(problem),
            problemTitle=problem["title"],
            problemIntro=deterministic_problem_intro(section, problem, 0),
            followUps=_level_follow_ups(problem, plan["targetLevel"]),
            probes=[],
            adaptedFrom=current.get("id"),
            adaptedDifficulty=want,
        )
        self._save_plan(session_id, plan)
        problem_bank.bump_exposure([problem["id"]])
        self._audit(session_id, "tech.problem_adapted", {"sectionId": section["sectionId"], "from": current.get("id"), "to": problem["id"], "difficulty": want})

    @staticmethod
    def _upsert_section_row(session_id: str, section: dict, *, started: bool = False, ended: bool = False, phase_times: Optional[dict] = None) -> None:
        with db_session() as s:
            row = s.scalars(
                select(BuddyTechSection).where(BuddyTechSection.session_id == session_id, BuddyTechSection.section_id == section["sectionId"]).limit(1)
            ).first()
            if row is None:
                row = BuddyTechSection(session_id=session_id, section_id=section["sectionId"], kind=section["type"], problem_id=section.get("problemId"))
                s.add(row)
            row.problem_id = section.get("problemId")
            if started and row.started_at is None:
                row.started_at = utc_now()
            if ended:
                row.ended_at = utc_now()
                if phase_times is not None:
                    row.phase_times = dict(phase_times)
                snap = s.scalars(
                    select(BuddyCodeSnapshot)
                    .where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == section["sectionId"])
                    .order_by(desc(BuddyCodeSnapshot.seq)).limit(1)
                ).first()
                if snap is not None:
                    row.final_code = snap.code
                    row.language = snap.language

    # ── hints ─────────────────────────────────────────────────────────────
    def _give_hint(self, session_id: str, plan: dict, sec: dict, ss: dict, problem: dict, trigger: str, ts: dict, level: Optional[int] = None) -> str:
        if not plan.get("policy", {}).get("allowHints", True):
            return TEMPLATES["hint_disabled"]
        level = level or policy.next_hint_level(ss)
        ladder = problem.get("hintLadder") or []
        if level is None or level > len(ladder):
            return TEMPLATES["no_more_hints"]
        text = ladder[level - 1]
        verbatim = True
        if tech_config().hint_llm:
            code = _latest_code(session_id, sec["sectionId"])
            res = call_json(
                prompt_key="tech_hint", call_type="tech_hint",
                payload={"level": level, "ladderText": text, "problemTitle": problem.get("title"), "code": code[-2500:]},
                session_id=session_id, track_challenge_id=None, max_tokens=120,
                schema={"type": "object", "properties": {"utterance": {"type": "string"}, "revealsBeyondLevel": {"type": "boolean"}}, "required": ["utterance", "revealsBeyondLevel"]},
                # A policy hint runs inside the tick, which holds the session lock
                # a candidate's answer needs: past this the written ladder text is
                # said instead. A hint the candidate asked for may take longer.
                budget_s=POLICY_HINT_BUDGET_S if trigger == "policy" else None,
            )
            if res is not None and not res.data.get("revealsBeyondLevel"):
                worded = clean_text(res.data.get("utterance"), 35)
                if worded and not _EVAL_RE.search(worded) and "```" not in worded and not (level <= 2 and _names_technique(worded, problem)):
                    text, verbatim = worded, False
        penalty = float(plan.get("policy", {}).get("hintPenalty", {}).get(str(level), plan.get("policy", {}).get("hintPenalty", {}).get(level, 0)) or 0)
        ss["hints"].append({"level": level, "at": now_ms(), "trigger": trigger})
        with db_session() as s:
            s.add(BuddyTechHint(session_id=session_id, section_id=sec["sectionId"], level=level, trigger=trigger, utterance=text, penalty=penalty, verbatim=verbatim))
        lead = "Sure. " if trigger == "asked" else ("Here's a thought. " if level <= 2 else "Let me give you a pointer. ")
        return lead + text

    # ── policy tick application ───────────────────────────────────────────
    def _apply_tick(self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, d: dict, activity: dict) -> tuple[str, bool]:
        action = d["action"]
        if d.get("mark"):
            ss["timeChecks"].append(d["mark"])
        if d.get("markAsked"):
            ss["asked"].append(d["markAsked"])
        if action == "silent_phase":
            set_phase(ts, sec["sectionId"], d["phase"])
            return "", False
        if action == "move_on":
            lead = TEMPLATES["move_on"] if d.get("template") else ""
            speech, complete = self._advance_section(session_id, plan, ts)
            return _join(lead, speech), complete
        if d.get("phase"):
            set_phase(ts, sec["sectionId"], d["phase"])
        if action == "give_hint":
            problem = problem_bank.section_problem(sec) or {}
            return self._give_hint(session_id, plan, sec, ss, problem, "policy", ts, level=d["level"]), False
        if action == "point_to_failure":
            ss["pointedFailures"].append(d["failingKey"])
            run = activity.get("lastRun") or {}
            if run.get("errorKind") in ("compile_error", "runtime_error") or run.get("caseError"):
                err = clean_text(run.get("error") or run.get("caseError") or "an error", 14)
                return TEMPLATES["point_to_error"].format(error=err), False
            return TEMPLATES["point_to_failure"].format(
                case=_fmt_value(run.get("failingArgs")), actual=_fmt_value(run.get("failingActual")), expected=_fmt_value(run.get("failingExpected"))
            ), False
        template = d.get("template")
        return (TEMPLATES[template] if template else ""), False

    # ── M4-tech ──────────────────────────────────────────────────────────
    def _m4(
        self, session_id: str, plan: dict, ts: dict, sec: dict, ss: dict, problem: dict, text: str, activity: dict,
        next_follow_up: Optional[str] = None, uncovered: Optional[list[dict[str, Any]]] = None, good_answer: Optional[str] = None,
    ) -> Optional[dict]:
        stype, phase = sec["type"], ts.get("phase")
        allowed = policy.allowed_actions(stype, phase, ss, addressed=True)
        wanted = policy.signals_wanted(stype, phase)
        probe_points = (uncovered or [])[:3]
        follow_ups = sec.get("followUps") or []
        nxt = next_follow_up or (follow_ups[ss["followUpIdx"]]["spoken"] if ss["followUpIdx"] < len(follow_ups) else None)
        payload = {
            "section": stype,
            "phase": phase,
            "utterance": text[-1500:],
            "allowedActions": allowed,
            "lastAlanLine": ts.get("lastAlanText", "")[-400:],
            "known": {
                "approach": ss.get("approachStated"),
                "complexity": ss.get("complexityStated"),
                "edgeCases": ss.get("edgeCasesRaised", [])[-5:],
                "hintsUsed": len(ss.get("hints", [])),
            },
            "nextFollowUp": nxt,
            "signalsWanted": wanted,
        }
        if probe_points:
            payload["uncoveredPoints"] = [{"id": p["id"], "point": p["point"]} for p in probe_points]
        elif sec.get("probes"):
            payload["suggestedProbe"] = sec["probes"][min(ss["probesUsed"], len(sec["probes"]) - 1)]
        if good_answer:
            payload["goodAnswerCovers"] = good_answer
        if stype in CODE_SECTIONS:
            code = _latest_code(session_id, sec["sectionId"])
            payload["code"] = "\n".join(code.splitlines()[-80:])
            run = activity.get("lastRun") or {}
            payload["lastRun"] = {k: run.get(k) for k in ("passed", "failed", "total", "errorKind")} if run else None
        if stype == SECTION_QUESTIONS:
            payload["faq"] = plan.get("companyFaq") or []
        prefix = _problem_block(problem) if problem else "PROBLEM: (none in this section)"
        schema = _m4_schema(allowed, wanted, [p["id"] for p in probe_points])
        started = time.time()
        res = call_json(
            prompt_key="m4_tech", call_type="m4_tech", payload=payload, session_id=session_id,
            track_challenge_id=None, max_tokens=140, schema=schema, prefix=prefix, temperature=0.2,
        )
        if res is None:
            return None
        out = self._validate_m4(res.data, allowed, problem, int((time.time() - started) * 1000), text)
        pid = res.data.get("probePoint")
        out["probePoint"] = pid if pid in {p["id"] for p in probe_points} else None
        return out

    @staticmethod
    def _validate_m4(data: dict, allowed: list[str], problem: dict, ms: int, candidate_text: str = "") -> dict:
        action = data.get("action") if data.get("action") in ACTIONS else None
        if action not in allowed:
            action = "stay_silent" if "stay_silent" in allowed else ("acknowledge" if "acknowledge" in allowed else allowed[0])
        utterance = clean_text(data.get("utterance"), 45)
        if action == "stay_silent":
            utterance = ""
        if utterance:
            utterance = _strip_praise(utterance)
        if utterance and (_EVAL_RE.search(utterance) or "```" in utterance or re.search(r"\bdef |function\s*\(|=>|\breturn\b", utterance)):
            utterance = ""
        if utterance and candidate_text and _repeats(utterance, candidate_text) and len(tokens(utterance)) <= len(tokens(candidate_text)) + 2:
            # Echoing the candidate's own question back is not an answer.
            utterance = ""
        clarification = None
        if action == "answer_clarification":
            matched = str(data.get("clarificationMatched") or "")
            row = _closest_clarification(matched, problem.get("clarifications", []))
            if row is None:
                action, utterance = "defer_unknown", ""
            else:
                clarification = row["a"]
        signals = data.get("signals") if isinstance(data.get("signals"), dict) else {}
        clean_signals = {
            "statedApproach": clean_text(signals.get("statedApproach"), 18) or None,
            "statedComplexity": clean_text(signals.get("statedComplexity"), 12) or None,
            "approachOptimal": signals.get("approachOptimal") if isinstance(signals.get("approachOptimal"), bool) else None,
            "raisedEdgeCase": clean_text(signals.get("raisedEdgeCase"), 12) or None,
            "addressedAlan": bool(signals.get("addressedAlan")),
            "doneWithSection": bool(signals.get("doneWithSection")),
        }
        if clean_signals["statedComplexity"] and not re.search(r"o\s*\(|linear|constant|log|quadratic|n\s*\^|n squared", clean_signals["statedComplexity"], re.I):
            clean_signals["statedComplexity"] = None
        return {"action": action, "utterance": utterance, "signals": clean_signals, "clarification": clarification, "ms": ms}

    @staticmethod
    def _absorb_signals(ss: dict, signals: dict) -> None:
        if signals.get("statedApproach") and not ss.get("approachStated"):
            ss["approachStated"] = signals["statedApproach"]
            ss["approachAt"] = now_ms()
        elif signals.get("statedApproach"):
            ss["approachStated"] = signals["statedApproach"]
        if signals.get("statedComplexity"):
            ss["complexityStated"] = signals["statedComplexity"]
        if signals.get("approachOptimal") is not None:
            ss["approachOptimal"] = signals["approachOptimal"]
        edge = signals.get("raisedEdgeCase")
        if edge and edge not in ss["edgeCasesRaised"]:
            ss["edgeCasesRaised"].append(edge)

    def _warm(self, plan: dict, ts: dict, session_id: str) -> None:
        """Prime m4_tech's prefix (system prompt + this section's problem block)."""
        idx = ts.get("sectionIdx", 0)
        nxt = next((s for s in plan["sections"][idx:] if s.get("problemId")), None)
        problem = problem_bank.section_problem(nxt) if nxt else None
        prefix = _problem_block(problem) if problem else ""
        threading.Thread(target=lambda: warm_up("m4_tech", "m4_tech", None, prefix, session_id), daemon=True).start()

    # ── UI state ──────────────────────────────────────────────────────────
    def public_state(self, session_id: str, plan: Optional[dict] = None, ts: Optional[dict] = None) -> dict[str, Any]:
        plan = plan or load_tech_plan(session_id)
        if ts is None:
            from buddy.models.buddy import BuddyInterviewState

            with db_session() as s:
                row = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)).first()
                ts = dict(row.tech_state) if row is not None and isinstance(row.tech_state, dict) else None
        now = now_ms()
        started = ts is not None
        ts = ts or new_state(now)
        idx = min(ts.get("sectionIdx", 0), len(plan["sections"]) - 1)
        sec = plan["sections"][idx]
        ss = (ts.get("sections") or {}).get(sec["sectionId"]) or {}
        problem = problem_bank.section_problem(sec)
        language, code = None, None
        last_run = None
        if sec["type"] in CODE_SECTIONS:
            snap = _latest_snapshot(session_id, sec["sectionId"])
            if snap is not None:
                language, code = snap.language, snap.code
            r = _latest_run(session_id, sec["sectionId"])
            if r is not None:
                last_run = {"passed": r.passed, "failed": r.failed, "total": r.total, "errorKind": r.error_kind}
        return {
            "sessionId": session_id,
            "started": started,
            "done": bool(ts.get("done")),
            "targetLevel": plan["targetLevel"],
            "format": plan["format"],
            "languages": plan["languages"],
            "fillerAck": tech_config().filler_ack,
            "interviewMinutesLeft": round(policy.interview_minutes_left(plan, ts, now), 2) if started else plan["durationMinutes"],
            "sections": [{"sectionId": s["sectionId"], "type": s["type"], "minutes": s["minutes"], "title": s.get("problemTitle")} for s in plan["sections"]],
            "current": {
                "index": idx,
                "sectionId": sec["sectionId"],
                "type": sec["type"],
                "phase": ts.get("phase"),
                "quiet": ts.get("phase") in QUIET_PHASES,
                "minutes": sec["minutes"],
                "minutesLeft": round(policy.section_minutes_left(sec, ts.get("sectionStartedAt"), now), 2) if started else sec["minutes"],
                "editor": sec["type"] in CODE_SECTIONS,
                "problem": problem_bank.public_problem(problem, language) if problem else None,
                # Local addition: the languages this section's problem accepts (SQL problems: SQL only).
                "languages": section_languages(plan, problem),
                "language": language,
                "code": code,
                "hintsUsed": len(ss.get("hints") or []),
                "lastRun": last_run,
            },
        }


# ── activity (code tables, never the brain state) ───────────────────────────
def _latest_snapshot(session_id: str, section_id: str) -> Optional[BuddyCodeSnapshot]:
    with db_session() as s:
        return s.scalars(
            select(BuddyCodeSnapshot)
            .where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == section_id)
            .order_by(desc(BuddyCodeSnapshot.seq)).limit(1)
        ).first()


def _latest_code(session_id: str, section_id: str) -> str:
    snap = _latest_snapshot(session_id, section_id)
    return snap.code if snap is not None else ""


def _latest_run(session_id: str, section_id: str) -> Optional[BuddyCodeRun]:
    """State polling needs one summary, never the full test-result history."""
    from sqlalchemy.orm import load_only

    with db_session() as s:
        return s.scalars(
            select(BuddyCodeRun)
            .options(load_only(BuddyCodeRun.passed, BuddyCodeRun.failed, BuddyCodeRun.total, BuddyCodeRun.error_kind))
            .where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == section_id, BuddyCodeRun.kind == "visible")
            .order_by(desc(BuddyCodeRun.created_at), desc(BuddyCodeRun.id)).limit(1)
        ).first()


def _section_runs(session_id: str, section_id: str, kind: str = "visible") -> list[BuddyCodeRun]:
    with db_session() as s:
        return list(
            s.scalars(
                select(BuddyCodeRun)
                .where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == section_id, BuddyCodeRun.kind == kind)
                .order_by(BuddyCodeRun.created_at)
            ).all()
        )


def _ms(dt: Optional[datetime]) -> Optional[int]:
    if dt is None:
        return None
    from calendar import timegm

    return timegm(dt.utctimetuple()) * 1000 + dt.microsecond // 1000


def load_activity(session_id: str, section_id: str, ts: dict, heartbeat: dict) -> dict[str, Any]:
    with db_session() as s:
        snaps = list(
            s.execute(
                select(BuddyCodeSnapshot.id, BuddyCodeSnapshot.seq, BuddyCodeSnapshot.created_at,
                       BuddyCodeSnapshot.chars_added, BuddyCodeSnapshot.observer)
                .where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == section_id)
                .order_by(desc(BuddyCodeSnapshot.seq)).limit(40)
            ).all()
        )
        # Keep exact policy history, but don't deserialize every test payload.
        runs = list(s.execute(
            select(BuddyCodeRun.id, BuddyCodeRun.passed, BuddyCodeRun.failed,
                   BuddyCodeRun.total, BuddyCodeRun.error_kind, BuddyCodeRun.error, BuddyCodeRun.created_at)
            .where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == section_id, BuddyCodeRun.kind == "visible")
            .order_by(BuddyCodeRun.created_at, BuddyCodeRun.id)
        ).all())
        last_results = s.scalar(select(BuddyCodeRun.results).where(BuddyCodeRun.id == runs[-1].id)) if runs else []
        latest_code = s.scalar(
            select(BuddyCodeSnapshot.code).where(BuddyCodeSnapshot.id == snaps[0].id)
        ) if snaps else ""
    meaningful = next((x for x in snaps if x.chars_added >= 8), None)
    last_run = runs[-1] if runs else None
    streak = 0
    for r in reversed(runs):
        if r.failed or r.error_kind:
            streak += 1
        else:
            break
    progress_at = None
    best = -1
    for r in runs:
        if r.passed > best:
            best = r.passed
            progress_at = _ms(r.created_at)
    lr: dict[str, Any] = {}
    if last_run is not None:
        lr = {
            "passed": last_run.passed, "failed": last_run.failed, "total": last_run.total,
            "errorKind": last_run.error_kind, "error": last_run.error, "at": _ms(last_run.created_at),
        }
        fail = next((c for c in (last_results or []) if not c.get("passed")), None)
        if fail is not None:
            lr.update(
                failingArgs=fail.get("args"), failingActual=fail.get("actual"), failingExpected=fail.get("expected"),
                caseError=fail.get("error"), failingKey=f"{fail.get('idx')}:{_fmt_value(fail.get('actual'), 40)}:{last_run.error_kind}",
            )
        elif last_run.error_kind:
            lr["failingKey"] = f"err:{last_run.error_kind}:{(last_run.error or '')[:40]}"
    typing_at = heartbeat.get("lastTypingAt") or (_ms(snaps[0].created_at) if snaps else None)
    # Back from a disconnect: being away is neither "stuck" nor "idle".
    resumed_at = ts.get("resumedAt")
    if resumed_at:
        typing_at = max(typing_at or 0, resumed_at)
        progress_at = max(progress_at or 0, resumed_at)
    return {
        "codeChars": len((latest_code or "").strip()),
        "lastMeaningfulChangeAt": _ms(meaningful.created_at) if meaningful else None,
        "lastTypingAt": typing_at,
        "lastSpeechAt": heartbeat.get("lastSpeechAt") or ts.get("lastCandidateAt"),
        "lastRun": lr,
        "failingRunStreak": streak,
        "lastProgressRunAt": progress_at,
        "observer": next((x.observer for x in snaps if x.observer), None),
        "phaseStartedAt": ts.get("phaseStartedAt"),
    }


def _problem_block(problem: dict) -> str:
    lines = [f"PROBLEM: {problem.get('title')}", problem.get("statement", "")]
    if problem.get("constraints"):
        lines.append("Constraints: " + "; ".join(problem["constraints"]))
    if problem.get("optimalComplexity"):
        oc = problem["optimalComplexity"]
        lines.append(f"Optimal complexity (never say this to the candidate): {oc.get('time')} time, {oc.get('space')} space")
    if problem.get("pitfalls"):
        lines.append("Common weak approaches (never say these): " + "; ".join(problem["pitfalls"]))
    table = problem.get("clarifications") or []
    if table:
        lines.append("CLARIFICATION TABLE (answer only from here):")
        lines += [f"- Q: {r['q']} A: {r['a']}" for r in table]
    return "\n".join(lines)


def _closest_clarification(question: str, table: list[dict]) -> Optional[dict]:
    if not question or not table:
        return None
    q = set(tokens(question))
    best, score = None, 0.0
    for row in table:
        rt = set(tokens(row.get("q", "")))
        s = len(q & rt) / max(1, len(rt | q))
        if s > score:
            best, score = row, s
    return best if score >= 0.5 else None


def _configured_faq_answer(text: str, entries: list[str]) -> Optional[str]:
    question = re.findall(r"\w+", text.casefold())
    for entry in entries:
        match = re.fullmatch(r"\s*Q:\s*(.*?)\s+A:\s*(.+?)\s*", entry, re.IGNORECASE | re.DOTALL)
        if question and match and question == re.findall(r"\w+", match[1].casefold()):
            return match[2]
    return None


def _overlaps(a: str, b: str) -> bool:
    """Looser than `_repeats`: two lines about the same thing."""
    ta, tb = set(tokens(a)), set(tokens(b))
    return bool(ta) and bool(tb) and len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def _repeats(candidate: str, previous: str) -> bool:
    """A probe that mostly re-asks Buddy's previous line adds nothing."""
    a, b = set(tokens(candidate)), set(tokens(previous))
    return bool(a) and len(a & b) / len(a) >= 0.6


def _names_technique(text: str, problem: dict) -> bool:
    approach = ((problem.get("referenceSolution") or {}).get("approach") or "").lower()
    terms = ["hash map", "hashmap", "dictionary", "heap", "deque", "stack", "queue", "bfs", "dfs", "two pointer", "sliding window", "sort", "union find", "topological"]
    return any(t in text.lower() and t in approach for t in terms)


def section_languages(plan: dict[str, Any], problem: Optional[dict[str, Any]]) -> list[str]:
    """Editor languages for a section: a SQL problem takes SQL only; any other
    problem the interview's languages (never SQL)."""
    allowed = problem_bank.problem_languages(problem)
    if allowed == ["sql"]:
        return allowed
    return [lang for lang in plan.get("languages") or allowed if lang in allowed] or allowed


def _is_sql(problem: Optional[dict[str, Any]]) -> bool:
    """SQL problems have no time/space complexity question (their follow-ups ask about scale and indexes)."""
    return problem_bank.problem_languages(problem) == ["sql"]
