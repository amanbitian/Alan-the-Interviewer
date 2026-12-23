"""HTTP-mapped errors — port of `server/domain/errors` + `ErrorCodeMap`.

Raise these from services; the FastAPI exception handler in `buddy.main` turns
them into `{ success: false, error: { code, message } }` with the mapped status.
Anything else becomes a 500, same as the Express error handler.
"""
from __future__ import annotations


class AppError(Exception):
    status_code = 500
    code = "INTERNAL_SERVER_ERROR"

    def __init__(self, message: str = "", details: object | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code
        self.details = details


class BadRequestError(AppError):
    status_code = 400
    code = "BAD_REQUEST"


class UnauthorizedError(AppError):
    status_code = 401
    code = "UNAUTHORIZED"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class PreconditionFailedError(AppError):
    status_code = 412
    code = "PRECONDITION_FAILED_ERROR"


class UnprocessableEntityError(AppError):
    status_code = 422
    code = "UNPROCESSABLE_ENTITY"


class TooManyRequestsError(AppError):
    status_code = 429
    code = "TOO_MANY_REQUESTS"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"
