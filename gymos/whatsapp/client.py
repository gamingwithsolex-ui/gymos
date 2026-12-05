"""Official WhatsApp Cloud API client (Graph API). All HTTP goes through rt.http so tests never touch the network.

Template send:  POST {base}/{version}/{phone_number_id}/messages   Authorization: Bearer <token>
"""
from __future__ import annotations

import hashlib
import hmac
import re

from .errors import WhatsAppError, classify_error

SEND_TIMEOUT = 15


def scrub(text: str, *secrets: str) -> str:
    out = str(text or "")
    for s in secrets:
        if s and len(s) >= 6:
            out = out.replace(s, "[redacted]")
    return re.sub(r"(Bearer\s+)[A-Za-z0-9_\-.]+", r"\1[redacted]", out)


def build_template_payload(to_digits: str, meta_name: str, language: str, values: list[str]) -> dict:
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_digits,
               "type": "template",
               "template": {"name": meta_name, "language": {"code": language}}}
    if values:
        payload["template"]["components"] = [
            {"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}]
    return payload


class WhatsAppClient:
    def __init__(self, rt, phone_number_id: str, access_token: str, waba_id: str = ""):
        self.rt = rt
        self.phone_number_id = phone_number_id
        self.waba_id = waba_id
        self._token = access_token

    # -- plumbing
    def _url(self, path: str) -> str:
        cfg = self.rt.cfg
        return f"{cfg.whatsapp_api_base}/{cfg.whatsapp_api_version}/{path.lstrip('/')}"

    def _call(self, method: str, path: str, **kw) -> dict:
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        try:
            resp = self.rt.http(method, self._url(path), headers=headers, timeout=SEND_TIMEOUT, **kw)
        except Exception as e:   # timeouts, DNS, connection resets ...
            raise WhatsAppError("Could not reach WhatsApp (" + type(e).__name__ + "); will retry.",
                                code="network", retryable=True, kind="network") from None
        status = getattr(resp, "status_code", None)
        try:
            data = resp.json()
        except Exception:
            data = None
        if status is not None and 200 <= status < 300:
            if not isinstance(data, dict):
                raise WhatsAppError("WhatsApp returned an unreadable response; not retried to avoid a duplicate send.",
                                    code="bad_response", retryable=False, kind="bad_response", http_status=status)
            return data
        err = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), dict) else {}
        msg = scrub(err.get("message") or "", self._token)
        if not err:
            msg = "" if data is not None else f"WhatsApp returned HTTP {status} with an unreadable body."
        raise classify_error(status, err.get("code"), msg, subcode=err.get("error_subcode"))

    # -- API
    def send_template(self, to_digits: str, meta_name: str, language: str, values: list[str]) -> str:
        """Send an approved template. Returns the WhatsApp message id (wamid...)."""
        data = self._call("POST", f"{self.phone_number_id}/messages",
                          json=build_template_payload(to_digits, meta_name, language, values))
        msgs = data.get("messages")
        wamid = msgs[0].get("id") if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict) else None
        if not wamid:
            raise WhatsAppError("WhatsApp accepted the request but returned no message id; not retried to avoid a duplicate send.",
                                code="bad_response", retryable=False, kind="bad_response")
        return str(wamid)

    def validate(self) -> dict:
        """GET the phone number object. Proves the token + phone number id work."""
        data = self._call("GET", self.phone_number_id,
                          params={"fields": "display_phone_number,verified_name,quality_rating,code_verification_status"})
        if "id" not in data and "display_phone_number" not in data:
            raise WhatsAppError("Unexpected response while validating the phone number.", code="bad_response",
                                kind="bad_response")
        return {"display_phone_number": str(data.get("display_phone_number", "")),
                "verified_name": str(data.get("verified_name", "")),
                "quality_rating": str(data.get("quality_rating", "")),
                "code_verification_status": str(data.get("code_verification_status", ""))}

    def list_templates(self) -> list[dict]:
        """Approval status of the WABA's templates: [{name, language, status}]. Needs the WABA id."""
        if not self.waba_id:
            raise WhatsAppError("WhatsApp Business Account ID is not set.", code="no_waba", kind="error")
        data = self._call("GET", f"{self.waba_id}/message_templates",
                          params={"fields": "name,language,status,category", "limit": 200})
        items = data.get("data")
        return [{"name": str(t.get("name", "")), "language": str(t.get("language", "")),
                 "status": str(t.get("status", "")).upper()} for t in items if isinstance(t, dict)] \
            if isinstance(items, list) else []


def verify_signature(app_secret: str, raw_body: bytes, header: str) -> bool:
    """X-Hub-Signature-256: 'sha256=<hex hmac of the raw body with the app secret>' - constant-time compare."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:].strip().lower())


def sign(app_secret: str, raw_body: bytes) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
