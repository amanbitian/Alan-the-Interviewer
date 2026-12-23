"""JavaScript-semantics helpers for the in-interview brain modules.

Not a port of a TS file: these reproduce the exact JS built-in behaviour the
TS sources rely on (String.prototype.trim, `\\s`, `i`-flag case folding without
`u`, `/g` regexes that carry `lastIndex` between calls, JSON.stringify,
Number#toString / toFixed), so the Python ports produce byte-identical output.
"""
from __future__ import annotations

import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

# ── whitespace ────────────────────────────────────────────────────────────────

#: WhiteSpace + LineTerminator — what JS `trim()` strips and what `\s` matches.
#: Python's str.strip()/`\s` differ: they also take \x1c-\x1f and \x85 and do
#: NOT take U+FEFF.
JS_WHITESPACE = (
    "\t\n\x0b\x0c\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
#: Body of a character class equivalent to JS `\s` (usable inside `[...]`).
JS_WS_CLASS = (
    r"\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_JS_LINE_TERMINATORS = r"\n\r\u2028\u2029"


def js_trim(s: str) -> str:
    """`String.prototype.trim()`."""
    return s.strip(JS_WHITESPACE)


def js_trim_start(s: str) -> str:
    """`String.prototype.trimStart()`."""
    return s.lstrip(JS_WHITESPACE)


def js_trim_end(s: str) -> str:
    """`String.prototype.trimEnd()`."""
    return s.rstrip(JS_WHITESPACE)


_JS_WS_SPLIT = re.compile(f"[{JS_WS_CLASS}]+")


def js_split_ws(s: str) -> list[str]:
    """`s.split(/\\s+/)` (keeps the leading/trailing '' pieces, like JS)."""
    return _JS_WS_SPLIT.split(s)


# ── regex translation ─────────────────────────────────────────────────────────


def js_regex_source(pattern: str) -> str:
    """Translate a JS regex source (no `u`/`m`/`s` flags) to Python syntax with
    identical matching semantics when compiled with ``re.ASCII``:

    * ``\\s`` / ``\\S`` → the JS whitespace set (Python's differs);
    * ``.`` → any char but the four JS line terminators;
    * ``$`` → ``\\Z`` (Python's ``$`` also matches before a final ``\\n``).

    ``\\w \\d \\b`` are already ASCII under ``re.ASCII``, as in JS without ``u``.
    """
    out: list[str] = []
    i = 0
    in_class = False
    n = len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\" and i + 1 < n:
            nxt = pattern[i + 1]
            if nxt == "s":
                out.append(JS_WS_CLASS if in_class else f"[{JS_WS_CLASS}]")
            elif nxt == "S":
                if in_class:
                    raise NotImplementedError("\\S inside a character class")
                out.append(f"[^{JS_WS_CLASS}]")
            else:
                out.append(c + nxt)
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
            out.append(c)
        elif c == "[":
            in_class = True
            out.append(c)
            # A leading `]` / `^]` is literal in Python but an (empty) class
            # end in JS — none of the ported patterns use it.
        elif c == ".":
            out.append(f"[^{_JS_LINE_TERMINATORS}]")
        elif c == "$":
            out.append(r"\Z")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def js_regex(pattern: str, flags: str = "") -> "re.Pattern[str]":
    """Compile a JS regex literal's source + flags (``i``/``g`` only; ``g`` is a
    no-op here — use :class:`JsGlobalRegex` when ``lastIndex`` state matters)."""
    py_flags = re.ASCII
    for f in flags:
        if f == "i":
            py_flags |= re.IGNORECASE
        elif f == "g":
            pass
        else:
            raise NotImplementedError(f"flag {f!r}")
    return re.compile(js_regex_source(pattern), py_flags)


# JS `i` (no `u`) canonicalisation: Canonicalize(ch) = ch.toUpperCase() unless
# that is not a single code unit, or maps a non-ASCII char onto ASCII.
_CANON_INDEX: Optional[dict[str, list[str]]] = None


def _js_canon(ch: str) -> str:
    u = ch.upper()
    if len(u) != 1:
        return ch
    if ord(ch) >= 128 and ord(u) < 128:
        return ch
    return u


def _canon_index() -> dict[str, list[str]]:
    global _CANON_INDEX
    if _CANON_INDEX is None:
        idx: dict[str, list[str]] = {}
        for cp in range(0x80, 0x10000):
            if 0xD800 <= cp <= 0xDFFF:
                continue
            ch = chr(cp)
            idx.setdefault(_js_canon(ch), []).append(ch)
        _CANON_INDEX = idx
    return _CANON_INDEX


def js_ci_literal(text: str) -> str:
    """Regex source matching ``text`` literally the way a JS ``/…/i`` regex
    (no ``u`` flag) would — compile WITHOUT re.IGNORECASE."""
    parts: list[str] = []
    for ch in text:
        if ch.isascii():
            if ch.isalpha():
                parts.append(f"[{ch.lower()}{ch.upper()}]")
            else:
                parts.append(re.escape(ch))
            continue
        if ord(ch) > 0xFFFF:
            parts.append(re.escape(ch))
            continue
        canon = _js_canon(ch)
        group = sorted(set(_canon_index().get(canon, [])) | {ch})
        # Non-ASCII chars never canonicalise onto ASCII ones, so ASCII is never
        # in the group — but a non-ASCII canon may itself be a member.
        if len(group) == 1:
            parts.append(re.escape(ch))
        else:
            parts.append("[" + "".join(re.escape(g) for g in group) + "]")
    return "".join(parts)


def utf16_len(s: str) -> int:
    """`s.length` (UTF-16 code units)."""
    return len(s) + sum(1 for ch in s if ord(ch) > 0xFFFF)


def _py_index_from_utf16(s: str, u16: int) -> int:
    count = 0
    for i, ch in enumerate(s):
        if count >= u16:
            return i
        count += 2 if ord(ch) > 0xFFFF else 1
    return len(s)


class JsGlobalRegex:
    """A JS ``/…/g`` regex object, including the ``lastIndex`` it keeps between
    ``test()`` calls (a module-level ``/g`` regex used with ``.test()`` resumes
    from where the previous successful match ended — even on a later, unrelated
    input). ``replace()`` follows String.prototype.replace with a global regex:
    every match replaced, ``lastIndex`` left at 0."""

    def __init__(self, pattern: str, flags: str = "g") -> None:
        if "g" not in flags:
            raise ValueError("JsGlobalRegex needs the g flag")
        self.source = pattern
        self.regex = js_regex(pattern, flags)
        self.last_index = 0  # UTF-16 code units

    def test(self, s: str) -> bool:
        if self.last_index > utf16_len(s):
            self.last_index = 0
            return False
        m = self.regex.search(s, _py_index_from_utf16(s, self.last_index))
        if m is None:
            self.last_index = 0
            return False
        self.last_index = utf16_len(s[: m.end()])
        return True

    def replace(self, s: str, replacement: str) -> str:
        self.last_index = 0
        # Replacement strings used by the ports carry no `$` patterns.
        return self.regex.sub(lambda _m: replacement, s)


# ── values ────────────────────────────────────────────────────────────────────


class _Undefined:
    """`undefined` — dropped from objects by js_stringify (null in arrays)."""

    _inst: Optional["_Undefined"] = None

    def __new__(cls) -> "_Undefined":
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "undefined"


UNDEFINED = _Undefined()


def js_truthy(v: Any) -> bool:
    """JS truthiness: [] and {} are truthy; 0, '', NaN, null, undefined falsy."""
    if v is None or v is UNDEFINED or v is False:
        return False
    if isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return not (v == 0 or (isinstance(v, float) and math.isnan(v)))
    if isinstance(v, str):
        return len(v) > 0
    return True


def js_num_str(x: Any) -> str:
    """`String(n)` / template interpolation of a number."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    r = repr(float(x))
    sign = ""
    if r.startswith("-"):
        sign, r = "-", r[1:]
    if "e" in r or "E" in r:
        mant, exp_s = r.lower().split("e")
        exp = int(exp_s)
    else:
        mant, exp = r, 0
    if "." in mant:
        ip, fp = mant.split(".")
    else:
        ip, fp = mant, ""
    if fp == "0":
        fp = ""
    digits = (ip + fp).lstrip("0")
    # decimal exponent n such that value = 0.d1d2... × 10^n
    lead_zeros = len(ip + fp) - len((ip + fp).lstrip("0"))
    n = len(ip) - lead_zeros + exp
    digits = digits.rstrip("0") or "0"
    k = len(digits)
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        es = f"+{e}" if e >= 0 else str(e)
        out = digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + es
    return sign + out


def js_str(v: Any) -> str:
    """`${v}` template interpolation."""
    if v is UNDEFINED:
        return "undefined"
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return js_num_str(v)
    if isinstance(v, str):
        return v
    if isinstance(v, (list, tuple)):
        return ",".join("" if (x is None or x is UNDEFINED) else js_str(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def js_to_fixed(x: float, digits: int) -> str:
    """`Number.prototype.toFixed` — ties on the exact binary value round away
    from zero (Python's format() rounds half-to-even)."""
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return js_num_str(x)
    if abs(x) >= 1e21:
        return js_num_str(x)
    if x < 0:
        # Spec: x < 0 → "-" + toFixed(-x)  (so (-0.001).toFixed(2) === "-0.00").
        return "-" + js_to_fixed(-x, digits)
    if x == 0:
        x = 0  # -0 → "0.00"
    q = Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f"{q:f}"


_INT_KEY = re.compile(r"^(0|[1-9][0-9]*)$")


def js_object_keys(d: dict) -> list:
    """`Object.keys` order: array-index keys ascending, then insertion order."""
    idx = [k for k in d if isinstance(k, str) and _INT_KEY.match(k) and int(k) < 2**32 - 1]
    rest = [k for k in d if k not in set(idx)]
    return sorted(idx, key=int) + rest


def js_object_values(d: dict) -> list:
    return [d[k] for k in js_object_keys(d)]


def _quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _ser(v: Any, indent: str, level: int) -> Optional[str]:
    if v is UNDEFINED or callable(v):
        return None
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return "null"
        return js_num_str(v)
    if isinstance(v, str):
        return _quote(v)
    nl = "\n" + indent * (level + 1) if indent else ""
    end = "\n" + indent * level if indent else ""
    if isinstance(v, (list, tuple)):
        if not v:
            return "[]"
        items = [_ser(x, indent, level + 1) for x in v]
        items = ["null" if x is None else x for x in items]
        sep = "," + nl
        return "[" + nl + sep.join(items) + end + "]"
    if isinstance(v, dict):
        parts = []
        for k in js_object_keys(v):
            s = _ser(v[k], indent, level + 1)
            if s is None:
                continue
            parts.append(_quote(str(k)) + (": " if indent else ":") + s)
        if not parts:
            return "{}"
        sep = "," + nl
        return "{" + nl + sep.join(parts) + end + "}"
    raise TypeError(f"cannot JSON.stringify {type(v).__name__}")


def js_stringify(value: Any, indent: Optional[int] = None) -> Optional[str]:
    """`JSON.stringify(value, null, indent)`."""
    return _ser(value, " " * indent if indent else "", 0)
