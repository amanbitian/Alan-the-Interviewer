"""Local addition — assessment V2-lite (see log.md round 15).

A thin, cross-track layer around the existing interview and scoring engines:

* `manifest`  — what each interview ran with (models, prompts, plan, problems,
  scoring policy, speech), recorded at start and completed at scoring.
* `outcome`   — completeness (required parts never answered are "not assessed",
  never a low score), reliability notes, and one ordered, versioned
  recommendation policy applied on top of each track's own decision.
* `readiness` — the checks run before an interview may start, and the strict
  offline guard.
"""
