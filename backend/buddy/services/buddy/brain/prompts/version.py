"""Port of brain/prompts/version.ts — compiled-in default versions stamped on sessions."""
PROMPT_VERSION = "2.3"
# SC-6.0 — the brain team's M5 v4 "fraud stack" (Nov 10 2026 handoff,
# `handoff/buddy-fraud-stack-tier4-m5v2.7-2026-11-10`). The M5 v3 tiered
# verdict is unchanged; three post-scorer layers now run on top of it when
# their prompt rows are active for the challenge: Tier 4 deep-media checks
# (face verification, background analysis, screen-recording analysis;
# voice analysis stubbed until Reality Defender is wired), the Location v2
# five-problem classifier (replaces the legacy résumé-vs-phone rule as the
# LL1 / Tier 2 location input), and the M5 v2.9 reviewer scorecard. R13
# (media FRAUD → FAKE) and R14 (location problem → UNCERTAIN floor) are
# applied in code (`fraud_stack_rules`), not by the summariser. Descriptive
# only, as before — the layers are gated by prompt rows, not by this string.
SCORER_PROMPT_VERSION = "SC-6.0"
