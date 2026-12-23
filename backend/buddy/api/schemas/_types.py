"""Shared pydantic building blocks mirroring the joiful validators the TS DTOs
use (`jf.string().guid()`, `.isoDate()`, required non-empty strings, ...).

* `RequestModel`  — request DTOs. Unknown keys are dropped
  (`stripUnknown: { objects: true }`).
* `ResponseModel` — response DTOs. Unknown keys are dropped; `respond()` dumps
  with `exclude_unset=True` so keys the handler never set stay absent, as
  with Joi.
* `NonEmptyStr`   — `jf.string()` without `.allow('')` (Joi rejects '').
* `GuidStr`       — `jf.string().guid()`.
* `IsoDateStr`    — `jf.string().isoDate()`.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_UUID_RE = re.compile(UUID_PATTERN)


def _guid(value: str) -> str:
    if not _UUID_RE.match(value):
        raise ValueError("must be a valid GUID")
    return value


def _iso_date(value: str) -> str:
    candidate = value.strip()
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        datetime.fromisoformat(candidate)
    except ValueError as err:
        raise ValueError("must be in ISO 8601 date format") from err
    return value


NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
GuidStr = Annotated[str, AfterValidator(_guid)]
IsoDateStr = Annotated[str, AfterValidator(_iso_date)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

# `jf.number()` — keep ints as ints on the wire (a bare `float` would turn 5 into 5.0).
Num = Union[int, float]


# ── Joi-faithful primitives ──────────────────────────────────────────────────
# Both `JoiRequestValidation` and `NewResponseBuilder` run joiful with Joi's
# default `convert: true`. These annotated types reproduce what that accepts,
# rejects and converts, so a request/response that Joi would 400/500 on does
# the same here (and vice versa). Optionality is expressed per field:
#   .required()                → `x: T`
#   .required().allow(null)    → `x: Optional[T]`
#   .optional()                → `x: T = None`   (explicit null is REJECTED, as in Joi)
#   .optional().allow(null)    → `x: Optional[T] = None`
import math  # noqa: E402
from datetime import timezone  # noqa: E402
from typing import Any  # noqa: E402

from pydantic import Field, PlainValidator, WithJsonSchema  # noqa: E402,F401

_JOI_NUMBER_RE = re.compile(r"^\s*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?\s*$")


def _joi_number(value: Any) -> Any:
    """`Joi.number()` (convert): numbers and numeric strings; never booleans,
    NaN or ±Infinity. Integral floats come out as ints (JSON.stringify(5.0) → 5)."""
    if isinstance(value, bool):
        raise ValueError("must be a number")
    if isinstance(value, str):
        if not _JOI_NUMBER_RE.match(value):
            raise ValueError("must be a number")
        value = float(value)
    if not isinstance(value, (int, float)):
        raise ValueError("must be a number")
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("must be a number")
        if value.is_integer():
            return int(value)
    return value


def _joi_integer(value: Any) -> int:
    value = _joi_number(value)
    if isinstance(value, float):
        raise ValueError("must be an integer")
    return value


def _joi_boolean(value: Any) -> bool:
    """`Joi.boolean()` (convert): true/false and the strings 'true'/'false'
    (case-insensitive); never 1/0/'yes'."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ValueError("must be a boolean")


def _joi_string(value: Any) -> str:
    """`Joi.string()`: strings only (no number→string conversion); '' is
    rejected unless the field `.allow('')`s it (see `JStrE`)."""
    if not isinstance(value, str):
        raise ValueError("must be a string")
    if value == "":
        raise ValueError("is not allowed to be empty")
    return value


def _joi_string_allow_empty(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a string")
    return value


def _joi_string_trim(value: Any) -> str:
    """`Joi.string().trim()` (convert): trimmed, then the empty check applies."""
    if not isinstance(value, str):
        raise ValueError("must be a string")
    value = value.strip()
    if value == "":
        raise ValueError("is not allowed to be empty")
    return value


def _joi_iso_date(value: Any) -> str:
    """`Joi.string().isoDate()` (convert): validated and normalised to
    `new Date(value).toISOString()`."""
    value = _joi_string(value)
    candidate = value.strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}", candidate):
        raise ValueError("must be in ISO 8601 date format")
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as err:
        raise ValueError("must be in ISO 8601 date format") from err
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.") + f"{parsed.microsecond // 1000:03d}Z"


def _joi_guid(value: Any) -> str:
    return _guid(_joi_string(value))


_URI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[^\s]+$")


def _joi_uri(value: Any) -> str:
    value = _joi_string(value)
    if not _URI_RE.match(value):
        raise ValueError("must be a valid uri")
    return value


def _joi_date(value: Any) -> str:
    """`Joi.date()` (convert) → a Date, which `res.json` emits as an ISO string."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, bool):
        raise ValueError("must be a valid date")
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    elif isinstance(value, str):
        candidate = value.strip()
        if candidate.endswith(("Z", "z")):
            candidate = candidate[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError as err:
            raise ValueError("must be a valid date") from err
    else:
        raise ValueError("must be a valid date")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    if dt.microsecond % 1000:
        # datetime(3) semantics: sub-ms digits are rounded half-up (as MySQL stores them).
        from datetime import timedelta

        dt = dt + timedelta(microseconds=500)
        dt = dt.replace(microsecond=(dt.microsecond // 1000) * 1000)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


JNum = Annotated[Any, PlainValidator(_joi_number), WithJsonSchema({"type": "number"})]
JInt = Annotated[Any, PlainValidator(_joi_integer), WithJsonSchema({"type": "integer"})]
JBool = Annotated[Any, PlainValidator(_joi_boolean), WithJsonSchema({"type": "boolean"})]
JStr = Annotated[Any, PlainValidator(_joi_string), WithJsonSchema({"type": "string", "minLength": 1})]
JStrE = Annotated[Any, PlainValidator(_joi_string_allow_empty), WithJsonSchema({"type": "string"})]
JStrTrim = Annotated[Any, PlainValidator(_joi_string_trim), WithJsonSchema({"type": "string", "minLength": 1})]
JIsoDate = Annotated[Any, PlainValidator(_joi_iso_date), WithJsonSchema({"type": "string", "format": "date-time"})]
JGuid = Annotated[Any, PlainValidator(_joi_guid), WithJsonSchema({"type": "string", "format": "uuid"})]
JUri = Annotated[Any, PlainValidator(_joi_uri), WithJsonSchema({"type": "string", "format": "uri"})]
JDate = Annotated[Any, PlainValidator(_joi_date), WithJsonSchema({"type": "string", "format": "date-time"})]


def joi_string(
    *,
    allow_empty: bool = False,
    trim: bool = False,
    min: int | None = None,  # noqa: A002 - joi option name
    max: int | None = None,  # noqa: A002
    valid: tuple | None = None,
    guid: bool = False,
    iso_date: bool = False,
    uri: bool = False,
):
    """`jf.string()[.trim()][.min(n)][.max(n)][.valid([...])][.guid()|.isoDate()|.uri()][.allow('')]`."""

    def check(value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("must be a string")
        if trim:
            value = value.strip()
        if value == "" and allow_empty:
            return value
        if valid is not None:
            if value not in valid:
                raise ValueError(f"must be one of {list(valid)}")
            return value
        if value == "":
            raise ValueError("is not allowed to be empty")
        if min is not None and len(value) < min:
            raise ValueError(f"length must be at least {min} characters long")
        if max is not None and len(value) > max:
            raise ValueError(f"length must be less than or equal to {max} characters long")
        if guid:
            value = _guid(value)
        if iso_date:
            value = _joi_iso_date(value)
        if uri:
            value = _joi_uri(value)
        return value

    schema: dict[str, Any] = {"type": "string"}
    if valid is not None:
        schema["enum"] = list(valid)
    return Annotated[Any, PlainValidator(check), WithJsonSchema(schema)]


def joi_number(
    *,
    integer: bool = False,
    positive: bool = False,
    min: float | None = None,  # noqa: A002
    max: float | None = None,  # noqa: A002
):
    """`jf.number()[.integer()][.positive()][.min(n)][.max(n)]`."""

    def check(value: Any) -> Any:
        value = _joi_integer(value) if integer else _joi_number(value)
        if positive and not value > 0:
            raise ValueError("must be a positive number")
        if min is not None and value < min:
            raise ValueError(f"must be greater than or equal to {min}")
        if max is not None and value > max:
            raise ValueError(f"must be less than or equal to {max}")
        return value

    return Annotated[Any, PlainValidator(check), WithJsonSchema({"type": "integer" if integer else "number"})]


def joi_array(item: Any = Any, *, min: int | None = None, max: int | None = None):  # noqa: A002
    """`jf.array([{ elementClass }])[.items(...)][.min(n)][.max(n)]` — a JSON array
    (never an object) whose items validate as `item`."""
    return Annotated[list[item], Field(min_length=min, max_length=max)]
