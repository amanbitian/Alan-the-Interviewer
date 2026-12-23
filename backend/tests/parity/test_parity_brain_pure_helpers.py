"""Parity: DomainAckPlanner.ts, DomainEvaluatorPayload.ts and the three
prompts/seed user-message builders vs their Python ports. Prompt strings are
compared byte for byte (they are what the LLM sees)."""
import random

from buddy.services.buddy.brain.domain_ack_planner import plan_domain_ack, render_domain_ack_directives
from buddy.services.buddy.brain.domain_evaluator_payload import adapt_domain_evaluator_payload
from buddy.services.buddy.brain.prompts.seed.dynamic_followup_prompt import dynamic_followup_user_message
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_prompt import m4_user_message
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_v13_prompt import m4_v13_user_message
from tests.parity.ts_bridge import normalize, requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import WS, maybe, rand_text

DOMAIN_STAGES = ["background_intro", "application_experience", "practical_workflow", "final_approach", "opening", ""]


@requires_ts
def test_domain_ack_planner():
    rng = random.Random(301)
    cases = []
    for _ in range(500):
        a = {"stageId": rng.choice(DOMAIN_STAGES)}
        if rng.random() < 0.9:
            a["stageIdx"] = rng.randint(-5, 40)
        if rng.random() < 0.9:
            a["globalFollowupCount"] = rng.randint(-3, 20)
        cases.append([a])
    ts = ts_eval_batch(
        "(m, a) => { const d = m.DomainAckPlanner.planDomainAck(a); return [d, m.DomainAckPlanner.renderDomainAckDirectives(d)]; }",
        cases,
    )
    for c, t in zip(cases, ts):
        d = plan_domain_ack(c[0])
        assert normalize([d, render_domain_ack_directives(d)]) == t, c


@requires_ts
def test_adapt_domain_evaluator_payload():
    rng = random.Random(302)
    cases = [[None], [1], ["x"], [[1, 2]], [{}], [True]]
    for _ in range(400):
        o = {"classification": "specific"}
        if rng.random() < 0.8:
            o["ack"] = rng.choice([None, 3, "", "  ", "\ufeff", "\x85", rand_text(rng, 6)])
        if rng.random() < 0.4:
            o["acknowledgement"] = rng.choice([None, "", "Got it.", 0])
        if rng.random() < 0.3:
            o["chosenShape"] = "connector"
        cases.append([o])
    ts = ts_eval_batch("(m, v) => m.DomainEvaluatorPayload.adaptDomainEvaluatorPayload(v)", cases)
    for c, t in zip(cases, ts):
        assert normalize(adapt_domain_evaluator_payload(c[0])) == t, c


@requires_ts
def test_dynamic_followup_user_message_bytes():
    rng = random.Random(303)
    cases = []
    for _ in range(500):
        a = {
            "conversationTail": rand_text(rng, 30),
            "classification": rng.choice(["tooGeneric", "evasive", "unclear", ""]),
            "claimJson": '{"stageId":"employment0","targetClaim":"Led é😀"}',
        }
        if rng.random() < 0.6:
            a["followupHint"] = maybe(rng, rng.choice(["", "  ", "\ufeff", rand_text(rng, 8)]))
        if rng.random() < 0.6:
            a["classificationChain"] = maybe(rng, [rng.choice(["tooGeneric", "evasive", "specific"]) for _ in range(rng.randint(0, 4))])
        if rng.random() < 0.6:
            a["stageQuestionsSoFar"] = maybe(rng, [rng.choice(WS) + rand_text(rng, 8) + rng.choice(WS) for _ in range(rng.randint(0, 4))])
        cases.append([a])
    cases.append([{}])  # every field undefined
    ts = ts_eval_batch("(m, a) => m.DynamicFollowupPrompt.dynamicFollowupUserMessage(a)", cases)
    for c, t in zip(cases, ts):
        assert dynamic_followup_user_message(c[0]) == t, c


@requires_ts
def test_m4_user_messages_bytes():
    rng = random.Random(304)
    plain = [[rand_text(rng, 20), rand_text(rng, 10), rand_text(rng, 30)] for _ in range(300)]
    ts = ts_eval_batch("(m, a, b, c) => m.M4EvaluatorPrompt.m4UserMessage(a, b, c)", plain)
    for c, t in zip(plain, ts):
        assert m4_user_message(*c) == t

    payloads = []
    for _ in range(400):
        p = {
            "currentQuestion": rand_text(rng, 12),
            "currentAnswer": rand_text(rng, 25),
            "targetClaim": rand_text(rng, 6),
            "evidenceObjective": rand_text(rng, 6),
            "minimumSufficientEvidence": rand_text(rng, 6),
            "activeStageId": rng.choice(["employment0", "opening", "closing"]),
            "depthRemaining": rng.choice([0, 1, 2, 4, 2.0, 3.5]),
            "nextPrimaryQuestion": rng.choice(["", rand_text(rng, 10)]),
            "preferredAckShape": rng.choice(["connector", "skip", "short_nod"]),
            "availableConnectors": rng.sample(["Got it —", "So", "Right —", "Hmm —"], rng.randint(0, 4)),
            "preferredShortNodPhrase": rng.choice([None, "Right."]),
            "preferredOpeningVariant": rng.choice([None, "Understood — thanks for that."]),
            "consecutiveMetaCount": rng.randint(0, 3),
            "consecutiveProtectedTopicCount": rng.randint(0, 3),
            "conversationTail": [{"role": rng.choice(["Buddy", "Candidate"]), "text": rand_text(rng, 8)} for _ in range(rng.randint(0, 4))],
        }
        payloads.append([p])
    ts = ts_eval_batch("(m, p) => m.M4EvaluatorV13Prompt.m4V13UserMessage(p)", payloads)
    for c, t in zip(payloads, ts):
        assert m4_v13_user_message(c[0]) == t
