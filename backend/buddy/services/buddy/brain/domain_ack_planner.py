"""Port of brain/DomainAckPlanner.ts — acknowledgement planner for the
domain-expertise track.

The M4 domain prompt does NOT choose how Buddy acknowledges an answer — it
writes the words for a shape the orchestrator has already picked
("The orchestrator has ALREADY DECIDED for you: preferredAckShape,
availableConnectors, preferredShortNodPhrase, preferredOpeningVariant").
Without those inputs the model picks a shape per turn on its own, and the
observable result is Buddy opening three or four answers in a row with the
same connector — the exact tic the shape rotation exists to prevent.

The rotation is DERIVED, not stored: `stageIdx + globalFollowupCount` already
increments by one on every orchestrator turn (a turn either advances a stage
or spends a follow-up, never both), so it is a monotonic turn counter that
costs no new column on `alan_interview_states`.

Pure functions — no DI, no DB, no LLM.
"""
from __future__ import annotations

from typing import Literal, TypedDict

DomainAckShape = Literal["connector", "short_nod", "skip", "bridge", "direct"]

# One cycle of shapes, tuned to the density in the brain team's reference
# transcripts (roughly half connectors, a quarter short nods, a fifth skipped,
# the rest bridges/direct). `skip` matters as much as the rest: an interviewer
# who acknowledges every single answer sounds like a form being filled in.
SHAPE_CYCLE: tuple[str, ...] = (
    "connector",
    "short_nod",
    "skip",
    "connector",
    "connector",
    "short_nod",
    "skip",
    "connector",
    "bridge",
    "connector",
    "short_nod",
    "direct",
)

# Openers the connector shape may start with. Handed to the model as a
# filtered window rather than the whole list, so it cannot re-pick the opener
# it used on the previous turn.
CONNECTORS: tuple[str, ...] = (
    "Got it —",
    "Right —",
    "Makes sense —",
    "I see —",
    "Understood —",
    "So,",
    "That helps —",
    "OK —",
)

# Exactly one of these is handed over on a `short_nod` turn.
SHORT_NOD_PHRASES: tuple[str, ...] = (
    "Got it.",
    "Right.",
    "Understood.",
    "Makes sense.",
    "I see.",
    "That helps.",
)

# How many connectors to offer per turn.
CONNECTOR_WINDOW = 3

# Local addition (improved fidelity mode). The cycle above echoes the answer
# back ("Right — 5 years and a delayed label risk classifier…") on half the
# turns, which reads as parroting over a whole interview. This one says less:
# a quarter connectors, more plain nods and more turns that go straight to the
# question. "That helps" is dropped: it is an evaluation, and the orchestrator
# only keeps an acknowledgement after an answer that cleared the bar.
SHAPE_CYCLE_IMPROVED: tuple[str, ...] = (
    "skip",
    "connector",
    "short_nod",
    "skip",
    "direct",
    "skip",
    "connector",
    "short_nod",
)
CONNECTORS_IMPROVED: tuple[str, ...] = tuple(c for c in CONNECTORS if not c.startswith("That helps"))
SHORT_NOD_PHRASES_IMPROVED: tuple[str, ...] = tuple(p for p in SHORT_NOD_PHRASES if p != "That helps.")


class DomainAckDirectives(TypedDict):
    preferredAckShape: str
    availableConnectors: list[str]
    preferredShortNodPhrase: str


class DomainAckPlanArgs(TypedDict, total=False):
    # Stage the answer being evaluated belongs to.
    stageId: str
    # `BuddyInterviewState.stage_idx` as of this turn (pre-mutation).
    stageIdx: int
    # `BuddyInterviewState.global_followup_count` as of this turn (pre-mutation).
    globalFollowupCount: int


def plan_domain_ack(args: DomainAckPlanArgs, improved: bool = False) -> DomainAckDirectives:
    """Pick the ack directives for one turn.

    `background_intro` is special-cased to `connector`, and no
    `preferredOpeningVariant` is ever sent. The domain prompt contains two rules
    that cannot both hold on that stage: "use exactly that variant" when an
    opening variant is supplied, and the background_intro rule that the ack MUST
    be a dynamic connector anchored on one concrete detail from the answer and
    must NOT be a canned opening phrase. Withholding the variant resolves it in
    favour of the more specific rule — the candidate's first answer is the one
    place a canned "Thanks for that" reads worst.
    """
    turn = max(0, (args.get("stageIdx") or 0) + (args.get("globalFollowupCount") or 0))

    cycle = SHAPE_CYCLE_IMPROVED if improved else SHAPE_CYCLE
    connectors = CONNECTORS_IMPROVED if improved else CONNECTORS
    nods = SHORT_NOD_PHRASES_IMPROVED if improved else SHORT_NOD_PHRASES

    shape = "connector" if args.get("stageId") == "background_intro" else cycle[turn % len(cycle)]

    start = turn % len(connectors)
    available_connectors = [connectors[(start + offset) % len(connectors)] for offset in range(CONNECTOR_WINDOW)]

    return {
        "preferredAckShape": shape,
        "availableConnectors": available_connectors,
        "preferredShortNodPhrase": nods[turn % len(nods)],
    }


def render_domain_ack_directives(directives: DomainAckDirectives) -> str:
    """Render the directives as the input lines the M4 domain prompt reads."""
    return "\n".join(
        [
            f"preferredAckShape: {directives['preferredAckShape']}",
            f"availableConnectors: {' | '.join(directives['availableConnectors'])}",
            f"preferredShortNodPhrase: {directives['preferredShortNodPhrase']}",
            "preferredOpeningVariant: n/a",
        ]
    )
