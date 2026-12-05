"""Classification of WhatsApp Cloud API failures into retryable vs permanent.

Meta error codes used here (https://developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes):
  190 / 102 / 10 / 200-299   token expired / invalid / missing permission  -> permanent for the message, flags the integration
  130429 / 80007 / 4 / 17 / 32 / 613 / 131056   rate limits               -> retryable (back off)
  131026 undeliverable, 131047 re-engagement window, 131051, 131052, 131053, 131030  -> permanent
  132000-132999 template / parameter problems                             -> permanent (fix the template)
  1, 2, 131000, 131016, 131057, HTTP 5xx / 408 / 429, network timeouts     -> retryable
"""
from __future__ import annotations

AUTH_CODES = {190, 102, 10} | set(range(200, 300))
RATE_CODES = {4, 17, 32, 613, 80007, 130429, 131056}
TRANSIENT_CODES = {1, 2, 131000, 131016, 131057}
PERMANENT_CODES = {100, 33, 131008, 131009, 131021, 131026, 131030, 131031, 131047, 131051, 131052, 131053, 133010}

HINTS = {
    131026: "The number is not on WhatsApp or cannot receive this message.",
    131047: "Outside the 24-hour window: only an approved template can be sent to this number.",
    131030: "The recipient number is not on the allowed list (test mode).",
    190: "The WhatsApp access token is expired or invalid. Update it in Settings > Integrations.",
    10: "The access token lacks the whatsapp_business_messaging permission.",
    132000: "Template parameter count does not match the approved template.",
    132001: "The template name/language does not exist or is not approved in Meta Business Manager.",
    132005: "Translated template text is too long.",
    132007: "Template content violates a WhatsApp policy.",
    132012: "Template parameter format does not match the approved template.",
    132015: "The template is paused by Meta.",
    132016: "The template is disabled by Meta.",
    130429: "WhatsApp rate limit reached; will retry later.",
    80007: "WhatsApp rate limit reached; will retry later.",
}


class WhatsAppError(Exception):
    """A failed WhatsApp API interaction. `retryable` tells the dispatcher whether trying again can help.
    Messages never contain credentials."""

    def __init__(self, message: str, *, code: str = "", retryable: bool = False, kind: str = "error",
                 http_status: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = str(code or "")
        self.retryable = retryable
        self.kind = kind                    # auth | rate_limit | template | recipient | transient | bad_response | network | error
        self.http_status = http_status

    @property
    def is_auth(self) -> bool:
        return self.kind == "auth"


def classify_error(http_status: int | None, meta_code, meta_message: str = "", *, subcode=None) -> WhatsAppError:
    """Build a WhatsAppError from an HTTP status and the Meta error object (code may be None)."""
    try:
        code = int(meta_code) if meta_code not in (None, "") else None
    except (TypeError, ValueError):
        code = None
    text = (meta_message or "").strip()
    hint = HINTS.get(code) if code is not None else None
    msg = hint or text or f"WhatsApp API error (HTTP {http_status})"
    if hint and text and text.lower() not in hint.lower():
        msg = f"{hint} ({text[:200]})"
    label = str(code) if code is not None else (f"http_{http_status}" if http_status else "")

    def mk(retryable, kind):
        return WhatsAppError(msg[:500], code=label, retryable=retryable, kind=kind, http_status=http_status)

    if code in AUTH_CODES:
        return mk(False, "auth")
    if code in RATE_CODES:
        return mk(True, "rate_limit")
    if code is not None and 132000 <= code <= 132999:
        return mk(False, "template")
    if code in PERMANENT_CODES:
        return mk(False, "recipient")
    if code in TRANSIENT_CODES:
        return mk(True, "transient")
    if http_status in (401, 403):
        return mk(False, "auth")
    if http_status == 429:
        return mk(True, "rate_limit")
    if http_status is not None and (http_status >= 500 or http_status == 408):
        return mk(True, "transient")
    return mk(False, "error")
