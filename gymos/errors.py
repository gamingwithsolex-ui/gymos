"""API error types and the JSON error envelope.

Every error leaves the API as:
    {"error": {"code": "...", "message": "...", "fields": {...}?, "request_id": "..."}}
"""
from __future__ import annotations


class ApiError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str = "", *, code: str | None = None,
                 fields: dict | None = None, status: int | None = None, extra: dict | None = None):
        super().__init__(message or self.code)
        self.message = message or self.code.replace("_", " ").capitalize()
        if code:
            self.code = code
        if status:
            self.status = status
        self.fields = fields or None
        self.extra = extra or None

    def to_dict(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.fields:
            body["fields"] = self.fields
        if self.extra:
            body.update(self.extra)
        return body


class ValidationError(ApiError):
    status = 422
    code = "validation_error"

    def __init__(self, fields: dict, message: str = "Please correct the highlighted fields."):
        super().__init__(message, fields=fields)


class Unauthorized(ApiError):
    status = 401
    code = "unauthorized"


class Forbidden(ApiError):
    status = 403
    code = "forbidden"


class NotFound(ApiError):
    status = 404
    code = "not_found"


class Conflict(ApiError):
    status = 409
    code = "conflict"


class RateLimited(ApiError):
    status = 429
    code = "rate_limited"

    def __init__(self, retry_after: int):
        super().__init__("Too many requests. Please slow down and try again shortly.",
                         extra={"retry_after": retry_after})
        self.retry_after = retry_after
