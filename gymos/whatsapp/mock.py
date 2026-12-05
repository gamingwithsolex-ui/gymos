"""Mock WhatsApp transport: nothing leaves the process. Used for demo gyms (always) and when GYMOS_WHATSAPP_MODE=mock.
Everything it produces is labelled `mock` (delivery_mode, provider_status, provider id prefix)."""
from __future__ import annotations


def send(gym_id: int, message_id: int, attempt: int) -> str:
    return f"mock.{gym_id}.{message_id}.{attempt}"
