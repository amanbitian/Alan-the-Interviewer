"""Run every Python code block in the handbook questions that prints expected output (lines '# <expected>')."""
import re
import sys
from pathlib import Path

import yaml

bad = 0
ran = 0
for f in sorted(Path("content/questions").glob("*.yaml")):
    for q in yaml.safe_load(f.read_text(encoding="utf-8")) or []:
        code = q.get("code") or ""
        for block in re.findall(r"```python\n(.*?)```", code, re.S):
            if "print(" not in block or "# " not in block.split("print(")[-1]:
                continue
            expected = [m.group(1).strip() for m in re.finditer(r"^# (.+)$", block, re.M) if not m.group(1).startswith(("Illustrative", "What", "Broken", "Fixed", "acquire", "fenced", "Token", "Alembic", "0.02 agreement"))]
            import io, contextlib
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    exec(compile(block, q["id"], "exec"), {})
            except Exception as e:
                print(q["id"], "ERROR", type(e).__name__, e); bad += 1; continue
            out = [l.strip() for l in buf.getvalue().splitlines()]
            ran += 1
            for e in expected:
                if e not in out:
                    print(q["id"], "MISMATCH expected", e, "got", out); bad += 1
print("ran", ran, "problems", bad)
sys.exit(1 if bad else 0)
