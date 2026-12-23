"""Auth dependencies — port of `server/middleware/auth.ts` + `adminAuth.ts`
(`AuthService.getMiddleware` / `getAdminAuthenticationMiddleware`).

Token lookup order (first match wins), same as the Express middleware:
  1. `?secret_token=<jwt>` query param (needed by `<audio src>` which cannot
     set headers — see the TTS stream route)
  2. `secret_token: <jwt>` header
  3. `Authorization: Bearer <jwt>`

JWT payload `{ uid, role_id, admin }`, HS256, signed with `JWT_SECRET`;
decoded into the `DecodedJWT` shape `{ userId, roleId, admin }`.

Local mode: when `BUDDY_AUTH_DISABLED=true` (the local default) a request that
carries NO token acts as `{ userId: 1, admin: true }`; a request that does carry
a token is still verified and uses it (so the local login can switch users).
The hosted service-to-service `vetting_engine_api_key` path is not ported.
"""
from __future__ import annotations

import time
from typing import Any, Optional

import jwt
from fastapi import Depends, Request

from buddy.config import get_properties
from buddy.errors import UnauthorizedError

LOCAL_DEFAULT_USER: dict[str, Any] = {"userId": 1, "roleId": None, "admin": True}


def _extract_token(request: Request) -> Optional[str]:
    token = request.query_params.get("secret_token")
    if token:
        return token
    token = request.headers.get("secret_token") or request.headers.get("secret-token")
    if token:
        return token
    authorization = request.headers.get("authorization") or ""
    if authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
        if bearer and bearer not in ("null", "undefined"):
            return bearer
    return None


def decode_token(token: str) -> dict[str, Any]:
    props = get_properties()
    try:
        payload = jwt.decode(token, props.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as err:
        raise UnauthorizedError("Unauthorized") from err
    uid = payload.get("uid")
    return {
        "userId": int(uid) if uid is not None else None,
        "roleId": payload.get("role_id"),
        "admin": bool(payload.get("admin")),
        "iat": payload.get("iat"),
        "rawToken": token,
    }


def generate_token(user_id: int, admin: bool = False, role_id: Optional[int] = None) -> str:
    """`AuthService.generateToken()` — HS256 `{ uid, role_id, admin }`."""
    props = get_properties()
    now = int(time.time())
    payload = {
        "uid": user_id,
        "role_id": role_id,
        "admin": bool(admin),
        "iat": now,
        "exp": now + props.jwt_token_life_hours * 3600,
    }
    return jwt.encode(payload, props.jwt_secret, algorithm="HS256")


def get_current_user(request: Request) -> dict[str, Any]:
    """`auth` middleware → `req.decodedJwt`."""
    token = _extract_token(request)
    if not token:
        if get_properties().auth_disabled:
            return dict(LOCAL_DEFAULT_USER)
        raise UnauthorizedError("Unauthorized")
    return decode_token(token)


def get_optional_user(request: Request) -> Optional[dict[str, Any]]:
    """Like `get_current_user`, but None instead of 401 when there is no token
    (for routes that also accept a server-signed URL)."""
    token = _extract_token(request)
    if not token:
        return dict(LOCAL_DEFAULT_USER) if get_properties().auth_disabled else None
    return decode_token(token)


def _router_path(request: Request) -> str:
    """Express `req.path` inside the `/api`-mounted router (no `/api` prefix)."""
    path = request.url.path
    return path[len("/api"):] if path.startswith("/api/") else path


def require_admin(request: Request, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """`adminAuth` (always after `auth`): rejects non-admin tokens with 401,
    exactly like `getAdminAuthenticationMiddleware`. (The hosted
    ADMIN_TOKEN_VALID_FROM issued-before cutoff is not ported: local tokens are
    minted by `/api/local/login`.)"""
    if not user.get("admin"):
        raise UnauthorizedError(
            f"You are not allowed to perform this action ---> {request.method} on {_router_path(request)}"
        )
    return user


def reject_admin_without_auth(request: Request) -> Optional[dict[str, Any]]:
    """`adminAuth` mounted WITHOUT `auth` (only `GET /buddy/review/_ping`):
    `req.decodedJwt` is never populated, so `getAdminAuthenticationMiddleware`
    rejects every request with 401. Kept as-is in production fidelity mode.

    B17 (improved mode): run the normal `auth` + `require_admin` chain instead,
    so an admin token gets the ping answer."""
    if get_properties().improved:
        return require_admin(request, get_current_user(request))
    raise UnauthorizedError(
        f"You are not allowed to perform this action ---> {request.method} on {_router_path(request)}"
    )
