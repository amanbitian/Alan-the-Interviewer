This document collects every figure of the Engineering Masterclass in chapter order. Each figure has a title, a caption that explains how to read it, and its source: the code it was drawn from, or the measurement it plots.

- **Boxes** are components. Colour shows the kind: blue = browser, teal = API, green = service, purple = model, amber = storage, red = risk or isolation, grey = external.
- **Solid arrows** are synchronous calls or data flow. **Dashed arrows** are background work, fallbacks or degradations.
- **Sequence diagrams** read top to bottom. Each lifeline is a participant. Grey bands mark a group of steps.
- **Timelines** run left to right in the stated unit. Red dashed lines mark events.
- **Charts** state on each figure whether the values are MEASURED, SIMULATED, ESTIMATE or ILLUSTRATIVE, and where they come from.

All diagrams are vector graphics (SVG) and stay sharp at any zoom. The source is in `docs/masterclass/source/diagrams_*.py` and `charts*.py`.
