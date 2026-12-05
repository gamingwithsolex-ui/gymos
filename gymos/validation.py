"""Input validation and normalisation. Pure functions, no Flask imports."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .errors import ValidationError

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,}$")
MAX_MONEY_PAISE = 100_000_000 * 100  # 10 crore rupees: sanity ceiling


class Fields:
    """Collects per-field errors, then raises one ValidationError."""

    def __init__(self):
        self.errors: dict[str, str] = {}

    def add(self, name: str, msg: str) -> None:
        self.errors.setdefault(name, msg)

    def check(self) -> None:
        if self.errors:
            raise ValidationError(self.errors)


# ---------- strings ----------
def clean_text(value, *, max_len: int = 200, multiline: bool = False) -> str:
    if value is None:
        return ""
    s = str(value).replace("\r\n", "\n")
    s = _CTRL.sub("", s)
    if not multiline:
        s = re.sub(r"\s+", " ", s)
    return s.strip()[:max_len] if max_len else s.strip()


def req_text(f: Fields, data: dict, key: str, label: str, *, min_len=1, max_len=120, multiline=False):
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        f.add(key, f"{label} is required.")
        return ""
    if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
        f.add(key, f"{label} must be text.")
        return ""
    s = clean_text(raw, max_len=0, multiline=multiline)
    if len(s) < min_len:
        f.add(key, f"{label} must be at least {min_len} characters.")
    elif len(s) > max_len:
        f.add(key, f"{label} must be at most {max_len} characters.")
    return s


def opt_text(f: Fields, data: dict, key: str, label: str, *, max_len=200, multiline=False):
    raw = data.get(key)
    if raw is None or raw == "":
        return ""
    if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
        f.add(key, f"{label} must be text.")
        return ""
    s = clean_text(raw, max_len=0, multiline=multiline)
    if len(s) > max_len:
        f.add(key, f"{label} must be at most {max_len} characters.")
    return s


def normalize_name(name: str) -> str:
    """Key used for duplicate detection: case/space-insensitive."""
    return re.sub(r"\s+", " ", name or "").strip().casefold()


def valid_email(s: str) -> bool:
    return bool(_EMAIL.match(s or ""))


# ---------- phone ----------
def normalize_phone(raw, default_country: str = "91") -> str:
    """Return E.164 (+919876543210) or raise ValueError with a user-facing message.
    10-digit numbers get the default country code. +91 numbers must be valid Indian mobiles."""
    if raw is None or isinstance(raw, bool):
        raise ValueError("Phone number is required.")
    s = re.sub(r"[\s\-().]", "", str(raw).strip())
    if not s:
        raise ValueError("Phone number is required.")
    if s.startswith("00"):
        s = "+" + s[2:]
    if s.startswith("+"):
        digits = s[1:]
    else:
        digits = s
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10:
            digits = default_country + digits
        elif not (digits.startswith(default_country) and len(digits) == len(default_country) + 10):
            raise ValueError("Enter a 10-digit mobile number or a full number with country code (+...).")
    if not digits.isdigit():
        raise ValueError("Phone number may only contain digits.")
    if digits.startswith("0") or not (8 <= len(digits) <= 15):
        raise ValueError("Phone number must be in international format (8-15 digits).")
    if digits.startswith("91"):
        national = digits[2:]
        if len(national) != 10 or national[0] not in "6789":
            raise ValueError("Indian mobile numbers must have 10 digits and start with 6, 7, 8 or 9.")
    return "+" + digits


def req_phone(f: Fields, data: dict, key: str, label="WhatsApp number", *, required=True):
    raw = data.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            f.add(key, f"{label} is required.")
        return ""
    try:
        return normalize_phone(raw)
    except ValueError as e:
        f.add(key, str(e))
        return ""


def wa_digits(e164: str) -> str:
    """WhatsApp Cloud API 'to' format: digits only."""
    return e164.lstrip("+")


def mask_phone(e164: str) -> str:
    if len(e164) <= 8:
        return e164
    return e164[:3] + "*" * (len(e164) - 7) + e164[-4:]


# ---------- money (rupees in, integer paise out) ----------
def parse_money(value) -> int:
    if value is None or isinstance(value, bool) or value == "":
        raise ValueError("Amount is required.")
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError("Enter a valid amount, e.g. 1500 or 1500.50.")
    if not d.is_finite():
        raise ValueError("Enter a valid amount.")
    if d < 0:
        raise ValueError("Amount cannot be negative.")
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("Amount can have at most 2 decimal places.")
    paise = int((d * 100).to_integral_value())
    if paise > MAX_MONEY_PAISE:
        raise ValueError("Amount is too large.")
    return paise


def req_money(f: Fields, data: dict, key: str, label="Amount", *, required=True, allow_zero=True, default=None):
    raw = data.get(key)
    if raw is None or raw == "":
        if required:
            f.add(key, f"{label} is required.")
        return default
    try:
        p = parse_money(raw)
    except ValueError as e:
        f.add(key, str(e))
        return default
    if p == 0 and not allow_zero:
        f.add(key, f"{label} must be greater than zero.")
    return p


def to_rupees(paise: int | None) -> float | None:
    if paise is None:
        return None
    return int(paise) / 100 if int(paise) % 100 else int(paise) // 100


def fmt_inr(paise: int) -> str:
    """Indian digit grouping without symbol: 123456 paise -> '1,234.56'; whole rupees -> '1,234'."""
    rupees, p = divmod(int(paise), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return f"{s}.{p:02d}" if p else s


# ---------- dates ----------
def parse_date(value) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ValueError("Use the date format YYYY-MM-DD.")
    try:
        d = datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("That date does not exist.")
    if not (1990 <= d.year <= 2100):
        raise ValueError("Date is out of the supported range (1990-2100).")
    return d


def req_date(f: Fields, data: dict, key: str, label="Date", *, required=True, default=None):
    raw = data.get(key)
    if raw is None or raw == "":
        if required and default is None:
            f.add(key, f"{label} is required.")
        return default
    try:
        return parse_date(raw)
    except ValueError as e:
        f.add(key, f"{label}: {e}")
        return default


def parse_time_hhmm(value) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value.strip()):
        raise ValueError("Use 24-hour time like 09:30.")
    return value.strip()


def req_int(f: Fields, data: dict, key: str, label: str, *, lo: int, hi: int, default=None, required=False):
    raw = data.get(key)
    if raw is None or raw == "":
        if required and default is None:
            f.add(key, f"{label} is required.")
        return default
    if isinstance(raw, bool) or not re.fullmatch(r"-?\d+", str(raw).strip()):
        f.add(key, f"{label} must be a whole number.")
        return default
    n = int(str(raw).strip())
    if not (lo <= n <= hi):
        f.add(key, f"{label} must be between {lo} and {hi}.")
        return default
    return n


def req_bool(data: dict, key: str, default: bool) -> bool:
    v = data.get(key, default)
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, str)) and str(v).lower() in ("1", "true", "yes", "on"):
        return True
    if isinstance(v, (int, str)) and str(v).lower() in ("0", "false", "no", "off"):
        return False
    return default
