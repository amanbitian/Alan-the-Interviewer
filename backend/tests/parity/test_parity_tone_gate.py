"""Parity: brain/ToneGate.ts vs tone_gate.py on a spread of interviewer lines.

The rules are module-level `/gi` regexes. `.test()` on a severe rule followed
by `break` leaves that regex's `lastIndex` advanced, so the NEXT call resumes
scanning from that offset (a later "prove" can slip through). Every case below
therefore runs as one ordered sequence in one Node process, and the Python
side resets its emulated `lastIndex` first (a fresh process) and replays the
same order.
"""
import random

from buddy.services.buddy.brain.tone_gate import apply_tone_gate, reset_tone_gate_state
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch
from tests.parity.ts_orchestrator import ts_eval_batch
from tests.parity.ts_orchestrator.gen import rand_text

CASES = [
    "Great answer! So tell me about Kafka?",
    "Thanks for sharing that. How did you measure it?",
    "Can you prove you actually built this?",
    "That's very helpful, really. What was the baseline?",
    "Perfect answer — how do I know this is true?",
    "Walk me through the migration.",
    "",
    "Impressive! Excellent. Could you verify the dates?",
]

# Hand-picked sequence that exercises the carried-over lastIndex: a severe hit
# late in a long line, then shorter lines whose trigger sits before that offset.
STATEFUL = [
    "Before we move on, I'd like you to prove the numbers you gave me.",
    "prove it",  # lastIndex (40) > length → reset, no fire
    "prove it",  # fires now
    "So did you really own the rollout, or did you actually just review it?",
    "Did you really?",
    "Did you really?",
    "Great answer!  ,  — next one",
    "Thank you so much for sharing that!",
    "  ,;: — leftover",
    "\ufeff Great answer \u00a0 what next?\ufeff",
    "\x1c Great answer \x85",
    "PROVE IT 😀 now, how do I know?",
    "how do I know",
    "can you verify 𝒜 dates, can you verify",
    "approve the plan",
]


@requires_ts
def test_tone_gate_matches_typescript():
    reset_tone_gate_state()
    ts = ts_call_batch("server/services/alan/brain/ToneGate", "applyToneGate", [[c] for c in CASES])
    for case, expected in zip(CASES, ts):
        assert normalize(apply_tone_gate(case)) == expected, case
    reset_tone_gate_state()


@requires_ts
def test_tone_gate_sequence_with_regex_state_matches_typescript():
    rng = random.Random(4242)
    seq = list(STATEFUL)
    for _ in range(900):
        seq.append(rand_text(rng, max_words=20))
    ts = ts_eval_batch("(m, x) => m.ToneGate.applyToneGate(x)", [[c] for c in seq])
    reset_tone_gate_state()
    mismatches = []
    for case, expected in zip(seq, ts):
        got = normalize(apply_tone_gate(case))
        if got != expected:
            mismatches.append((case, got, expected))
    reset_tone_gate_state()
    assert not mismatches, mismatches[:5]
    # The stateful quirk really is exercised (TS output, not just ours).
    assert ts[1]["rulesFired"] == [] and ts[2]["rulesFired"] == ["accusatory.prove"]
