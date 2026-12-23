"""Parity: SessionService.ts state machine (`FORWARD_TRANSITIONS`,
`assertTransition`, `isTerminal`) vs session_service.py.

SessionService.ts cannot be bundled by the shared bridge (it imports directory
index modules such as `server/domain/errors`), so this test lifts the
`SessionStatus` enum, the `FORWARD_TRANSITIONS` literal and the two method
bodies straight out of the ORIGINAL TypeScript source, strips the type
annotations and evaluates them under Node. Every (from, to) pair over the ten
statuses plus unknown values is compared.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from buddy.errors import UnprocessableEntityError
from buddy.services.buddy.types.enums import SessionStatus
from tests.parity.ts_bridge import VE_ROOT

SRC = VE_ROOT / "server/services/alan/SessionService.ts"
ENUMS = VE_ROOT / "server/services/alan/types/enums.ts"

requires_src = pytest.mark.skipif(
    not (shutil.which("node") and SRC.exists() and ENUMS.exists()), reason="node or vetting_engine source missing"
)


def _extract_js() -> str:
    enums = ENUMS.read_text()
    enum_body = re.search(r"export enum SessionStatus \{(.*?)\n\}", enums, re.S).group(1)
    enum_body = re.sub(r"/\*.*?\*/", "", enum_body, flags=re.S)
    members = re.findall(r"(\w+)\s*=\s*'([^']*)'", enum_body)
    enum_js = "const SessionStatus = {" + ",".join(f"{k}:{json.dumps(v)}" for k, v in members) + "};"

    src = SRC.read_text()
    table = re.search(r"const FORWARD_TRANSITIONS[^=]*=\s*(\{.*?\n\});", src, re.S).group(1)
    table = re.sub(r"/\*.*?\*/", "", table, flags=re.S)

    def method(name: str) -> str:
        m = re.search(rf"\n  {name}\((.*?)\)(?::[^{{]*)?\{{(.*?)\n  \}}", src, re.S)
        params = re.sub(r":\s*\w+", "", m.group(1))
        body = re.sub(r"//[^\n]*", "", m.group(2))
        return f"function {name}({params}) {{{body}\n}}"

    return (
        enum_js
        + f"const FORWARD_TRANSITIONS = {table};"
        + "class UnprocressableEntityError extends Error {}"
        + method("assertTransition")
        + method("isTerminal")
    )


VALUES = [s.value for s in SessionStatus] + ["bogus", "", "IN_PROGRESS"]


@requires_src
def test_assert_transition_and_is_terminal_match_typescript():
    pairs = [[a, b] for a in VALUES for b in VALUES]
    script = _extract_js() + r"""
const pairs = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = pairs.map(([a, b]) => {
  try { assertTransition(a, b); return null; } catch (e) { return String(e.message); }
});
const term = [...new Set(pairs.map(p => p[0]))].map(s => [s, isTerminal(s)]);
process.stdout.write(JSON.stringify({ out, term }));
"""
    proc = subprocess.run(["node", "-e", script], input=json.dumps(pairs), capture_output=True, text=True, check=True)
    ts = json.loads(proc.stdout)

    from buddy.services.buddy.session_service import SessionService

    svc = SessionService.__new__(SessionService)  # pure methods: no collaborators needed
    for (a, b), expected in zip(pairs, ts["out"]):
        try:
            svc.assert_transition(a, b)
            got = None
        except UnprocessableEntityError as err:
            got = err.message
        assert got == expected, (a, b)
    for status, expected in ts["term"]:
        assert svc.is_terminal(status) is expected, status
    assert len(pairs) == 169
