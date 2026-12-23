"""Parity: brain/M4V13AckPlanner.ts vs m4_v13_ack_planner.py — every exported
planner / selector / validator / bookkeeping function, on fixed-seed random
inputs plus edge cases, and a long simulated session (plan → post-process →
record → promote) replayed on both sides."""
import copy
import random

from buddy.services.buddy.brain import m4_v13_ack_planner as P
from tests.parity.ts_bridge import normalize, requires_ts
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import rand_text

SHAPES = ["connector", "short_nod", "skip", "bridge", "direct"]
STAGES = ["opening", "Opening", "OPENING", "employment0", "closing", "Closing", "candidateAddendum", "candidateaddendum", "chronology", ""]
ACKS = [
    "Got it — that helps.", "got it.", "Got it.", "Got itself", "Makes sense — ok", "So", "So,", "So that", "Sofia said",
    "I see —", "I seem", "Hmm —", "hmm", "Hmmm", "OK —", "ok", "Okay", "OKAY", "Right —", "right.", "Righteous",
    "Understood.", "That helps.", "", "   ", "\ufeff", "Thanks for that.", "😀 Got it", "Got it😀", "ſo", "OK",
    "Got it —Kafka", "Right——then", "I see... and then",
]
NODS = ["Understood.", "Right.", "Got it.", "That helps.", "Other.", ""]


def _state(rng: random.Random) -> dict:
    return {
        "version": 1,
        "turnCount": rng.randint(0, 30),
        "shapes": [rng.choice(SHAPES) for _ in range(rng.randint(0, 12))],
        "acksSpoken": [rng.choice(ACKS) for _ in range(rng.randint(0, 10))],
        "shortNodsSpoken": [rng.choice(NODS) for _ in range(rng.randint(0, 6))],
    }


def _ts(fn: str, cases: list) -> list:
    return ts_eval_batch(fn, cases)


@requires_ts
def test_constants_match():
    ts = _ts(
        "(m) => { const p = m.M4V13AckPlanner; return [p.M4V13_CONNECTORS, p.M4V13_CONNECTOR_CAP, p.M4V13_CONNECTOR_GAP,"
        " p.M4V13_TARGET_SHAPE_MIX, p.M4V13_SHORT_NOD_PHRASES, p.M4V13_OPENING_VARIANTS, p.emptyM4V13AckState()]; }",
        [[]],
    )[0]
    py = [P.M4V13_CONNECTORS, P.M4V13_CONNECTOR_CAP, P.M4V13_CONNECTOR_GAP, P.M4V13_TARGET_SHAPE_MIX,
          P.M4V13_SHORT_NOD_PHRASES, P.M4V13_OPENING_VARIANTS, P.empty_m4_v13_ack_state()]
    assert normalize(py) == ts


@requires_ts
def test_ack_state_from_json():
    rng = random.Random(201)
    junk = [None, 0, 1, "x", [], [1, 2], True, {}, {"turnCount": -3}, {"turnCount": 3.9}, {"turnCount": "4"},
            {"turnCount": 1e300}, {"turnCount": True}, {"shapes": "skip"}, {"shapes": ["skip", 3, "bogus", None, "direct"]},
            {"acksSpoken": [1, "a", None]}, {"shortNodsSpoken": ["x"] * 300, "shapes": ["skip"] * 300}]
    cases = [[j] for j in junk]
    for _ in range(300):
        s = _state(rng)
        if rng.random() < 0.3:
            s["shapes"].append(rng.choice([1, None, "nope", {}]))
        if rng.random() < 0.2:
            s["turnCount"] = rng.choice([0.5, -1, 7.2, None, "3"])
        if rng.random() < 0.2:
            s["extra"] = 1
        cases.append([s])
    ts = _ts("(m, j) => m.M4V13AckPlanner.m4V13AckStateFromJson(j)", cases)
    for c, t in zip(cases, ts):
        assert normalize(P.m4_v13_ack_state_from_json(copy.deepcopy(c[0]))) == t, c


@requires_ts
def test_heuristic_choose_connectors_nods_opening():
    rng = random.Random(202)
    answers = ["", "repeat please", "Can you REPEAT that?", "I'm confused", "un momento", "[inaudible]",
               "uh uh", "Ruko", "\ufeffrepeat\ufeff", "repeat " + "word " * 13, "repeat " + "word " * 14,
               "repeat\u00a0" + "w\u00a0" * 14, "repeat\x1c" + "w\x1c" * 14, "İstanbul repeat"]
    answers += [rand_text(rng, 25) for _ in range(400)]
    ts_h = _ts("(m, a) => m.M4V13AckPlanner.m4V13HeuristicState(a)", [[a] for a in answers])
    for a, t in zip(answers, ts_h):
        assert P.m4_v13_heuristic_state(a) == t, repr(a)

    choose = []
    for _ in range(500):
        choose.append([{
            "heuristicState": rng.choice(["substantive", "meta"]),
            "stageId": rng.choice(STAGES),
            "priorShapes": [rng.choice(SHAPES) for _ in range(rng.randint(0, 40))],
            "turnIdx": rng.randint(0, 60),
        }])
    ts_c = _ts("(m, a) => m.M4V13AckPlanner.chooseM4V13Shape(a)", choose)
    for c, t in zip(choose, ts_c):
        assert P.choose_m4_v13_shape(c[0]) == t, c

    conns = [[[rng.choice(ACKS) for _ in range(rng.randint(0, 14))]] for _ in range(500)]
    ts_a = _ts("(m, a) => m.M4V13AckPlanner.m4V13AvailableConnectors(a)", conns)
    for c, t in zip(conns, ts_a):
        assert P.m4_v13_available_connectors(c[0]) == t, c

    nods = [[[rng.choice(NODS) for _ in range(rng.randint(0, 8))]] for _ in range(400)]
    ts_n = _ts("(m, a) => m.M4V13AckPlanner.nextM4V13ShortNodPhrase(a)", nods)
    for c, t in zip(nods, ts_n):
        assert P.next_m4_v13_short_nod_phrase(c[0]) == t, c

    sids = [[f"{rng.getrandbits(128):032x}"] for _ in range(300)] + [[""], ["é😀"], ["session-1"]]
    ts_o = _ts("(m, a) => m.M4V13AckPlanner.m4V13OpeningVariantFor(a)", sids)
    for c, t in zip(sids, ts_o):
        assert P.m4_v13_opening_variant_for(c[0]) == t, c


@requires_ts
def test_plan_derive_validate_post_process():
    rng = random.Random(203)
    plans = []
    for _ in range(500):
        plans.append([{
            "answer": rng.choice(["repeat that", "", "  "]) if rng.random() < 0.2 else rand_text(rng, 20),
            "stageId": rng.choice(STAGES),
            "state": _state(rng),
            "sessionId": f"s-{rng.randint(0, 10**6)}",
        }])
    ts_p = _ts("(m, a) => m.M4V13AckPlanner.planM4V13Ack(a)", plans)
    for c, t in zip(plans, ts_p):
        assert normalize(P.plan_m4_v13_ack(copy.deepcopy(c[0]))) == t, c

    replies = [None, "", "Of course, take your time.", "Please respond in English.", "Let's get back to the question.",
               "I can't discuss that.", "OF COURSE", "Take Your Time"]
    evs = []
    for _ in range(400):
        ev = {}
        for k, vals in (("nextQuestionCategory", ["yes", "no", None, "No"]), ("responseIfNo", replies),
                        ("isWait", [True, False, None, 0, 1, "", "x", [], {}]),
                        ("classification", ["specific", "tooGeneric", None, "Specific"])):
            if rng.random() < 0.85:
                ev[k] = rng.choice(vals)
        evs.append([ev])
    ts_d = _ts("(m, a) => m.M4V13AckPlanner.deriveM4V13TurnState(a)", evs)
    for c, t in zip(evs, ts_d):
        assert P.derive_m4_v13_turn_state(c[0]) == t, c

    vals = []
    for _ in range(600):
        conns = rng.sample(list(P.M4V13_CONNECTORS), rng.randint(0, 7))
        vals.append([
            rng.choice(ACKS + [rand_text(rng, 8)]),
            rng.choice(SHAPES),
            conns,
            rng.choice(NODS + [None]),
            rng.choice([None, None, "", "Got it — thanks for confirming."]),
        ])
    ts_v = _ts("(m, ...a) => m.M4V13AckPlanner.validateM4V13Ack(...a)", vals)
    for c, t in zip(vals, ts_v):
        assert P.validate_m4_v13_ack(*c) == t, c

    posts = []
    for i in range(500):
        d = P.plan_m4_v13_ack({"answer": rand_text(rng, 12), "stageId": rng.choice(STAGES), "state": _state(rng),
                               "sessionId": str(i)})
        if rng.random() < 0.3:
            d["preferredAckShape"] = rng.choice(SHAPES)
        args = {"directives": d, "evaluation": evs[i % len(evs)][0]}
        r = rng.random()
        if r < 0.15:
            args["rawAck"] = None
        elif r < 0.2:
            pass  # rawAck missing → undefined in TS
        else:
            args["rawAck"] = rng.choice(ACKS + [rand_text(rng, 6)])
        posts.append([args])
    ts_pp = _ts("(m, a) => m.M4V13AckPlanner.postProcessM4V13Ack(a)", posts)
    for c, t in zip(posts, ts_pp):
        assert normalize(P.post_process_m4_v13_ack(copy.deepcopy(c[0]))) == t, c


@requires_ts
def test_record_and_promote_session_simulation():
    """A long session: each turn plans, post-processes a canned ack, records the
    provisional skip, and (sometimes) promotes — state threaded through, plus
    direct record/promote calls on random states (incl. the 256 trim)."""
    rng = random.Random(204)
    turns = []
    for i in range(400):
        turns.append({
            "answer": rng.choice(["repeat please", "ok"]) if rng.random() < 0.15 else rand_text(rng, 18),
            "stageId": rng.choice(STAGES),
            "ev": {"nextQuestionCategory": rng.choice(["yes", "yes", "no"]), "responseIfNo": rng.choice([None, "Of course."]),
                   "isWait": rng.random() < 0.1, "classification": rng.choice(["specific", "tooGeneric"])},
            "rawAck": rng.choice([None] + ACKS + ["You mentioned Kafka — nice."]),
            "speak": rng.random() < 0.7,
        })
    js = r"""(m, sid, turns) => {
      const P = m.M4V13AckPlanner; let st = P.m4V13AckStateFromJson(null); const out = [];
      for (const t of turns) {
        const d = P.planM4V13Ack({answer: t.answer, stageId: t.stageId, state: st, sessionId: sid});
        const post = P.postProcessM4V13Ack({directives: d, evaluation: t.ev, rawAck: t.rawAck});
        P.recordM4V13AckTurn(st, {shape: 'skip', ack: ''});
        let promoted = null;
        if (t.speak && post.ack) promoted = P.promoteM4V13AckRecord(st, {shape: post.shape, ack: post.ack});
        out.push({d, post, promoted, st: JSON.parse(JSON.stringify(st))});
        st = P.m4V13AckStateFromJson(JSON.parse(JSON.stringify(st)));
      }
      return out;
    }"""
    ts = ts_eval_batch(js, [["sess-xyz", turns]])[0]
    st = P.m4_v13_ack_state_from_json(None)
    for t, exp in zip(turns, ts):
        d = P.plan_m4_v13_ack({"answer": t["answer"], "stageId": t["stageId"], "state": st, "sessionId": "sess-xyz"})
        post = P.post_process_m4_v13_ack({"directives": d, "evaluation": t["ev"], "rawAck": t["rawAck"]})
        P.record_m4_v13_ack_turn(st, {"shape": "skip", "ack": ""})
        promoted = None
        if t["speak"] and post["ack"]:
            promoted = P.promote_m4_v13_ack_record(st, {"shape": post["shape"], "ack": post["ack"]})
        assert normalize({"d": d, "post": post, "promoted": promoted, "st": st}) == exp
        st = P.m4_v13_ack_state_from_json(normalize(st))

    direct = []
    for _ in range(300):
        s = _state(rng)
        if rng.random() < 0.2:
            s["shapes"] = [rng.choice(SHAPES) for _ in range(256)]
            s["acksSpoken"] = ["Got it."] * 256
            s["shortNodsSpoken"] = ["Right."] * 256
        direct.append([s, {"shape": rng.choice(SHAPES), "ack": rng.choice(ACKS)}])
    ts_d = ts_eval_batch(
        "(m, s, r) => { const a = JSON.parse(JSON.stringify(s)); m.M4V13AckPlanner.recordM4V13AckTurn(a, r);"
        " const b = JSON.parse(JSON.stringify(s)); const p = m.M4V13AckPlanner.promoteM4V13AckRecord(b, r); return [a, p, b]; }",
        direct,
    )
    for (s, r), t in zip(direct, ts_d):
        a = copy.deepcopy(s)
        P.record_m4_v13_ack_turn(a, r)
        b = copy.deepcopy(s)
        p = P.promote_m4_v13_ack_record(b, r)
        assert normalize([a, p, b]) == t
