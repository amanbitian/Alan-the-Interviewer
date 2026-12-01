"""Shared zod → pydantic v2 plumbing for the brain type modules.

Not a port of any single TS file: it holds the handful of zod semantics the
ported schemas need so each `types/*.py` module stays a faithful 1:1 of its
TS source.

* `ZodModel` — base class. `extra="ignore"` mirrors zod's default unknown-key
  stripping. Two class-level sets reproduce zod's optional semantics:
    - `ZOD_OPTIONAL`: fields declared `.optional()` with no `.default()`. zod
      leaves the key ABSENT from the output when the input omitted it, so the
      serializer drops these keys when their value is None. (Without this a
      plan dumped to `plan_json` would carry `"rationale": null`, which the
      same schema rejects when the plan is re-read on the next turn.)
    - `ZOD_NOT_NULL`: fields whose zod schema does NOT accept an explicit
      `null` even though the key may be omitted (`.optional()` without
      `.nullable()`, partial() wrappers, `.default()` over a non-nullable).
      An explicit None for one of these fails validation exactly as zod does.
    - `ZOD_NULL_TO_ABSENT`: optional fields whose zod preprocessor turns an
      explicit null into `undefined`, so the key is dropped from the output.
  An explicit null on any other optional (i.e. `.nullable().optional()`)
  field is KEPT as null, exactly as zod does.
* `Num` — `z.number()`: int or float, never bool, int stays int on dump.
* `parse` / `safe_parse` — `Schema.parse(x)` / `Schema.safeParse(x)` returning
  plain dicts (PORTING.md rule 6).
"""
from __future__ import annotations

import json
import math
import re
from decimal import Decimal
from typing import Any, ClassVar, Dict, FrozenSet, Type, Union

from typing_extensions import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    StrictFloat,
    StrictInt,
    TypeAdapter,
    ValidationError,
    model_serializer,
    model_validator,
)

# JS `String.prototype.trim` / regex `\s` whitespace set. Python's `str.strip()`
# and `\s` differ: they also strip \x1c-\x1f and \x85, and do NOT strip the
# BOM \ufeff. Use `js_trim` / `JS_S` wherever the TS called `.trim()` or `\s`.
JS_WHITESPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
# Regex character-class body equivalent to JS `\s` (use inside `[...]`).
JS_S = "\\t\\n\\v\\f\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"


def js_trim(value: str) -> str:
    """`value.trim()` with JS whitespace semantics."""
    return value.strip(JS_WHITESPACE)


_JS_DECIMAL_RE = re.compile(r"[+-]?(?:Infinity|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", re.ASCII)
_JS_RADIX_RE = re.compile(r"0[xX][0-9a-fA-F]+|0[oO][0-7]+|0[bB][01]+", re.ASCII)


def js_number_from_string(value: str) -> float:
    """`Number(str)`: JS StringNumericLiteral grammar (ASCII digits only, no
    `_` separators, `Infinity` spelled exactly, unsigned 0x/0o/0b, blank → 0)."""
    t = js_trim(value)
    if t == "":
        return 0.0
    if _JS_RADIX_RE.fullmatch(t):
        return float(int(t, 0))
    if not _JS_DECIMAL_RE.fullmatch(t):
        return math.nan
    if t.lstrip("+-") == "Infinity":
        return -math.inf if t.startswith("-") else math.inf
    return float(t)


def js_number_to_string(x: Any) -> str:
    """`String(n)` for a JS number (Python ints beyond 2**53 print as the
    double JS would hold)."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        if abs(x) < 2**53:
            return str(x)
        x = float(x)
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    d = Decimal(repr(abs(x))).normalize()
    t = d.as_tuple()
    digits = "".join(str(dg) for dg in t.digits)
    k = len(digits)
    n = t.exponent + k  # position of the decimal point
    if k <= n <= 21:
        out = digits + "0" * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        out = (digits if k == 1 else digits[0] + "." + digits[1:]) + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return sign + out


def js_json_stringify(value: Any) -> str:
    """`JSON.stringify(value)` (no indent) for JSON-shaped data: compact
    separators, non-ASCII kept, numbers printed the JS way (`1.0` → `1`)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return "null"
        return js_number_to_string(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(js_json_stringify(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(
            json.dumps(str(k), ensure_ascii=False) + ":" + js_json_stringify(v) for k, v in value.items()
        ) + "}"
    return json.dumps(value, ensure_ascii=False)


def js_utf16_len(value: str) -> int:
    """`str.length` — UTF-16 code units (astral characters count 2)."""
    return len(value) + sum(1 for ch in value if ord(ch) > 0xFFFF)


def _is_array_index(key: str) -> bool:
    return key.isdigit() and key.isascii() and str(int(key)) == key and int(key) < 2**32 - 1


def js_object_keys(obj: Dict[str, Any]) -> list:
    """`Object.keys(obj)` order: array-index keys ascending, then insertion order."""
    keys = list(obj.keys())
    idx = sorted((k for k in keys if isinstance(k, str) and _is_array_index(k)), key=int)
    return idx + [k for k in keys if not (isinstance(k, str) and _is_array_index(k))]


def js_object_values(obj: Dict[str, Any]) -> list:
    """`Object.values(obj)` in JS key order."""
    return [obj[k] for k in js_object_keys(obj)]


# ASCII word boundary — JS `\b` without the `u` flag. Spelled with lookarounds
# so the rest of the pattern can still use unicode-aware IGNORECASE (JS `i`
# folds non-ASCII letters too, which Python's re.ASCII would not).
JS_WORD_BOUNDARY = r"(?:(?<=[A-Za-z0-9_])(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?=[A-Za-z0-9_]))"


def js_replace_expand(replacement: str, match: "re.Match[str]") -> str:
    """Expand a JS `String.prototype.replace` replacement string for a pattern
    without capture groups: `$$` → `$`, `$&` → match, `` $` `` → text before,
    `$'` → text after; anything else (e.g. `$1`) stays literal."""
    if "$" not in replacement:
        return replacement
    out = []
    i = 0
    whole = match.string
    while i < len(replacement):
        ch = replacement[i]
        if ch == "$" and i + 1 < len(replacement):
            nx = replacement[i + 1]
            if nx == "$":
                out.append("$")
                i += 2
                continue
            if nx == "&":
                out.append(match.group(0))
                i += 2
                continue
            if nx == "`":
                out.append(whole[: match.start()])
                i += 2
                continue
            if nx == "'":
                out.append(whole[match.end():])
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


# `z.number()` — accepts ints and floats, rejects bools / numeric strings.
Num = Union[StrictInt, StrictFloat]


def _js_integer(value: Any) -> Any:
    # `z.number().int()` is `Number.isInteger(v)`: an integral double such as
    # 2020.0 passes (JS has one number type). Normalise it to an int so the
    # dumped value prints like JS (`2020`, not `2020.0`).
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError("Expected integer, received float")
        return int(value) if abs(value) < 2**53 else value
    return value


# `z.number().int()` — ints, and floats with no fractional part; never bools.
JsInt = Annotated[Union[StrictInt, StrictFloat], AfterValidator(_js_integer)]


class ZodModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ZOD_OPTIONAL: ClassVar[FrozenSet[str]] = frozenset()
    ZOD_NOT_NULL: ClassVar[FrozenSet[str]] = frozenset()
    # Optional fields whose preprocessor maps an explicit null to `undefined`
    # (key omitted from the output) rather than keeping the null.
    ZOD_NULL_TO_ABSENT: ClassVar[FrozenSet[str]] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def _zod_reject_explicit_null(cls, data: Any) -> Any:
        if isinstance(data, dict) and cls.ZOD_NOT_NULL:
            for name in cls.ZOD_NOT_NULL:
                if name in data and data[name] is None:
                    raise ValueError(f"{name}: Expected a value, received null")
        return data

    @model_serializer(mode="wrap")
    def _zod_serialize(self, handler):  # type: ignore[no-untyped-def]
        data = handler(self)
        if isinstance(data, dict) and self.ZOD_OPTIONAL:
            # zod keeps an explicit `null` on a `.nullable().optional()` key and
            # omits the key only when the input omitted it (or a preprocessor
            # turned the value into `undefined`). A None on a not-null field can
            # only mean "absent" (programmatic construction), so it drops too.
            fields_set = self.model_fields_set
            absent_if_none = self.ZOD_NOT_NULL | self.ZOD_NULL_TO_ABSENT
            for name in self.ZOD_OPTIONAL:
                if name in data and data[name] is None and (
                    name not in fields_set or name in absent_if_none
                ):
                    data.pop(name)
        return data


def parse(model: Union[Type[BaseModel], TypeAdapter], value: Any) -> Any:
    """`Schema.parse(value)` — raises `pydantic.ValidationError` on failure.
    Accepts a ZodModel class (returns a dict) or a `TypeAdapter` (for the
    non-object schemas such as `StageIdSchema`; returns the validated value).
    """
    if isinstance(model, TypeAdapter):
        return model.dump_python(model.validate_python(value), mode="json")
    return model.model_validate(value).model_dump(mode="json", exclude_none=False)


def safe_parse(model: Union[Type[BaseModel], TypeAdapter], value: Any) -> Dict[str, Any]:
    """`Schema.safeParse(value)` →
    `{"success": True, "data": dict}` | `{"success": False, "error": ValidationError}`.
    """
    try:
        return {"success": True, "data": parse(model, value)}
    except ValidationError as err:
        return {"success": False, "error": err}
    except (TypeError, ValueError) as err:  # non-dict input etc.
        return {"success": False, "error": err}
