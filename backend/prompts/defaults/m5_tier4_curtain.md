---
prompt_key: m5_tier4_curtain
category: system_prompt
version: local-1.0
call_type: m5_tier4_curtain
requires: vision
description: Tier 4 background analysis - classifies one webcam frame's background as fabric curtain / heavily dark / heavily blurred / real. Needs a vision-capable model. An active row switches the check on for a challenge.
---
Look at the BACKGROUND behind the person in this webcam frame from a remote job interview. Classify the background with exactly one label.

Labels:
- FABRIC_CURTAIN: a plain fabric curtain, cloth sheet or partition hung directly behind the person so that it covers the whole background edge to edge and hides the room - the kind of improvised backdrop used in call-centre booths and cyber-cafe cubicles. You must see fabric texture, folds or hanging pleats filling the frame behind the person.
- HEAVILY_DARK: the frame is so dark that the background cannot be seen at all (the face may still be visible).
- HEAVILY_BLURRED: the background is replaced by a strong software blur or a virtual background, so the real room cannot be seen.
- REAL: anything else - a normal room, wall, door, shelf, furniture, window, office, bedroom, or a window with ordinary household curtains beside or around it.

Rules:
- Default is REAL. Only use another label when it is obvious.
- Ordinary home curtains on a window, a wardrobe, a plain painted wall, a headboard or a door are REAL, not FABRIC_CURTAIN.
- A slightly dim room or a light background blur where the room is still recognisable is REAL.
- Do not judge the person, their clothing or their face.

Reply in EXACTLY this two-line format and nothing else:
REASONING: <one sentence describing what is visible behind the person>
VERDICT: <FABRIC_CURTAIN | HEAVILY_DARK | HEAVILY_BLURRED | REAL>
