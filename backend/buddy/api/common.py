"""Shared API-layer plumbing — the Python stand-ins for the Express middleware
chain used by every Buddy route:

* `respond(Model, data, status)` ≈ `NewResponseBuilder(DTO, …, statusCode)`
  (server/middleware/new-response-builder.ts): validates the handler's return
  value against the response DTO, strips unknown object keys
  (`stripUnknown: { objects: true }`), and sends `{ success: true, data }`.
  A null return or a validation failure is a `RESPONSE_VALIDATION_ERROR` (500).
* `parse_query(Model, request)` ≈ `JoiRequestValidation({ query })` for GET
  query strings (bodies / params are validated by FastAPI's typed params; both
  paths end in the same 400 handler in `buddy.main`).
* `pick(obj, "camelKey")` reads a field from either a dict (TS object literal
  ported as a dict with TS keys) or an ORM entity (attribute = DB column name),
  so the routes don't care which shape a ported service returns.
* `entity_to_dict(entity)` mimics `res.json(typeormEntity)` — camelCase
  property names — for the raw-JSON debug route.
* `extract_public_ip(...)` = server/services/utils/geoip `extractPublicIp`.
"""
from __future__ import annotations

import enum
import ipaddress
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional, Type

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from buddy.errors import AppError


class ResponseValidationError(AppError):
    """server/domain/errors ResponseValidationError → RESPONSE_VALIDATION_ERROR (500)."""

    status_code = 500
    code = "RESPONSE_VALIDATION_ERROR"


# ── value normalisation ──────────────────────────────────────────────────────
def round_to_db_ms(value: datetime) -> datetime:
    """MySQL `datetime(3)` rounds fractional seconds (half up) to milliseconds
    on write, so a JS Date read back never carries sub-ms digits. SQLite keeps
    microseconds; round the same way before serialising."""
    from datetime import timedelta

    if value.microsecond % 1000 == 0:
        return value
    bumped = value + timedelta(microseconds=500)
    return bumped.replace(microsecond=(bumped.microsecond // 1000) * 1000)


def iso(value: Any) -> Any:
    """JS `Date.prototype.toISOString()` for naive-UTC datetimes."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        value = round_to_db_ms(value)
        return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"
    if isinstance(value, date):
        return value.isoformat()
    return value


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(p[:1].upper() + p[1:] for p in rest)


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def is_entity(value: Any) -> bool:
    return hasattr(value, "__table__") and hasattr(value, "__mapper__")


def entity_to_dict(entity: Any, relations: tuple[str, ...] = ()) -> Optional[dict[str, Any]]:
    """Serialize an ORM entity the way `JSON.stringify(typeormEntity)` would:
    every column under its camelCase property name, plus the requested loaded
    relations (also camelCased)."""
    if entity is None:
        return None
    from sqlalchemy import inspect as sa_inspect

    mapper = sa_inspect(entity).mapper
    out: dict[str, Any] = {}
    for attr in mapper.column_attrs:
        out[_camel(attr.key)] = to_jsonable(getattr(entity, attr.key))
    for rel in relations:
        try:
            value = getattr(entity, rel)
        except Exception:  # noqa: BLE001 - detached/unloadable relation
            value = None
        if isinstance(value, list):
            out[_camel(rel)] = [entity_to_dict(v) for v in value]
        else:
            out[_camel(rel)] = entity_to_dict(value) if value is not None else None
    return out


def to_jsonable(value: Any) -> Any:
    """Recursively turn service output into JSON-ready data (what Express'
    `res.json` would emit): datetimes → ISO strings, enums → values,
    entities → camelCase dicts, Decimals → floats."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return iso(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, BaseModel):
        return to_jsonable(value.model_dump(mode="python", exclude_unset=True))
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    if is_entity(value):
        return entity_to_dict(value)
    if hasattr(value, "__dataclass_fields__"):
        return {k: to_jsonable(getattr(value, k)) for k in value.__dataclass_fields__}
    return value


def pick(obj: Any, key: str, default: Any = None) -> Any:
    """`obj.key` / `obj?.key` for a dict with TS keys OR an ORM entity whose
    attribute is the snake_case column name."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        snake = _snake(key)
        return obj.get(snake, default)
    if hasattr(obj, key):
        return getattr(obj, key)
    snake = _snake(key)
    if hasattr(obj, snake):
        return getattr(obj, snake)
    return default


# ── response builder ─────────────────────────────────────────────────────────
def respond(model: Type[BaseModel], data: Any, status_code: int = 200, request: Request | None = None) -> JSONResponse:
    where = request.url.path if request is not None else "response"
    if data is None:
        raise ResponseValidationError(f"Could not validate response data for {where}", {"data": None})
    payload = to_jsonable(data)
    try:
        validated = model.model_validate(payload)
    except ValidationError as err:
        raise ResponseValidationError(
            f"Could not validate response data for {where}",
            {"data": err.errors(include_url=False, include_context=False, include_input=False)},
        ) from err
    return JSONResponse(
        status_code=status_code,
        content={"success": True, "data": validated.model_dump(mode="json", exclude_unset=True, by_alias=True)},
    )


def respond_raw(data: Any, status_code: int = 200) -> JSONResponse:
    """`res.json({ success: true, data })` without DTO validation (debug route)."""
    return JSONResponse(status_code=status_code, content={"success": True, "data": to_jsonable(data)})


# ── request validation ───────────────────────────────────────────────────────
def parse_query(model: Type[BaseModel], request: Request) -> BaseModel:
    raw = {k: v for k, v in request.query_params.items() if k != "secret_token"}
    try:
        return model.model_validate(raw)
    except ValidationError as err:
        raise RequestValidationError(err.errors(include_url=False)) from err


# ── geoip ────────────────────────────────────────────────────────────────────
_PRIVATE_IP_PATTERNS = [
    re.compile(r"^127\."),
    re.compile(r"^10\."),
    re.compile(r"^172\.(1[6-9]|2\d|3[01])\."),
    re.compile(r"^192\.168\."),
    re.compile(r"^169\.254\."),
    re.compile(r"^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\."),
    re.compile(r"^0\."),
    re.compile(r"^::1$"),
    re.compile(r"^f[cd]", re.I),
    re.compile(r"^fe[89ab]", re.I),
]


def _normalize_ip(ip: Optional[str]) -> Optional[str]:
    if not ip:
        return None
    cleaned = re.sub(r"^::ffff:", "", ip.strip(), flags=re.I)
    return cleaned or None


def extract_public_ip(candidates: list[Optional[str]]) -> Optional[str]:
    """First publicly-routable address (X-Forwarded-For chain, then socket),
    or None when every hop is private — internal IPs are never stored."""
    for candidate in candidates:
        ip = _normalize_ip(candidate)
        if ip and not any(p.search(ip) for p in _PRIVATE_IP_PATTERNS):
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                continue
            return ip
    return None


def request_ip_candidates(request: Request) -> list[Optional[str]]:
    """`[...req.ips, req.ip, req.socket.remoteAddress]` with `trust proxy` on."""
    forwarded = request.headers.get("x-forwarded-for") or ""
    chain = [h.strip() for h in forwarded.split(",") if h.strip()]
    client = request.client.host if request.client else None
    return [*chain, client]


def require_user_id(user: dict[str, Any], message: str = "Missing candidate identity on token") -> int:
    from buddy.errors import UnauthorizedError

    user_id = user.get("userId")
    if not user_id:
        raise UnauthorizedError(message)
    return int(user_id)


# ── rate limiting ────────────────────────────────────────────────────────────
class RateLimiterMemory:
    """`server/middleware/rate-limiter` (rate-limiter-flexible `RateLimiterMemory`):
    `points` per `duration` seconds per key, fixed window that starts at the
    key's first consume. Over the limit → 429 `{error_code: 'RATE_LIMIT_EXCEEDED',
    message: 'Too Many Requests'}` (sent directly by the middleware, not via the
    error handler)."""

    def __init__(self, points: int, duration_seconds: int) -> None:
        import threading

        self.points = points
        self.duration = duration_seconds
        self._buckets: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def consume(self, key: str) -> bool:
        import time as _time

        now = _time.monotonic()
        with self._lock:
            started, used = self._buckets.get(key, (now, 0))
            if now - started >= self.duration:
                started, used = now, 0
            used += 1
            self._buckets[key] = (started, used)
            return used <= self.points


def too_many_requests() -> JSONResponse:
    return JSONResponse(status_code=429, content={"error_code": "RATE_LIMIT_EXCEEDED", "message": "Too Many Requests"})
