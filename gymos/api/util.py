"""Small helpers shared by API modules."""
from __future__ import annotations

from flask import jsonify, request

from ..errors import ValidationError


def body() -> dict:
    """Parsed JSON object body (strict)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError({"_body": "Request body must be a JSON object."}, "Invalid request body.")
    return data


def ok(data=None, status: int = 200, **extra):
    payload = {} if data is None else (data if isinstance(data, dict) else {"data": data})
    payload.update(extra)
    return jsonify(payload), status


def paging(default_limit: int = 25, max_limit: int = 200) -> tuple[int, int]:
    def _int(name, default, lo, hi):
        try:
            return min(max(int(request.args.get(name, default)), lo), hi)
        except (TypeError, ValueError):
            return default
    return _int("limit", default_limit, 1, max_limit), _int("offset", 0, 0, 10_000_000)
