"""Environment-driven configuration. No secrets live in code or in the repo.

Load order: real environment variables win; otherwise values come from
`.env.<GYMOS_ENV>` or `.env` in the working directory (tiny built-in parser,
no python-dotenv dependency).
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(env_name: str) -> None:
    for fname in (f".env.{env_name}", ".env"):
        p = Path(fname)
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k.strip(), v)
        break


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Config:
    env: str = "development"
    db_path: str = "data/gymos.db"
    base_url: str = "http://localhost:8080"
    encryption_key: str = ""
    cookie_secure: bool = False
    session_idle_minutes: int = 120
    session_absolute_hours: int = 12
    whatsapp_mode: str = "mock"          # live | mock | disabled
    whatsapp_api_base: str = "https://graph.facebook.com"
    whatsapp_api_version: str = "v21.0"
    enable_demo: bool = True
    demo_public_login: bool = False
    demo_password: str = ""
    allow_private_webhooks: bool = False
    trust_proxy_headers: bool = False
    rate_limit_per_min: int = 300
    login_rate_per_min: int = 10
    log_level: str = "INFO"
    testing: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def load_config(env: str | None = None, overrides: dict | None = None) -> Config:
    env = env or os.environ.get("GYMOS_ENV", "development")
    if env != "test":
        _load_dotenv(env)
    prod = env == "production"
    cfg = Config(
        env=env,
        db_path=os.environ.get("GYMOS_DB_PATH", "data/gymos.db"),
        base_url=os.environ.get("GYMOS_BASE_URL", "http://localhost:8080").rstrip("/"),
        encryption_key=os.environ.get("GYMOS_ENCRYPTION_KEY", ""),
        cookie_secure=_bool("GYMOS_COOKIE_SECURE", prod),
        session_idle_minutes=_int("GYMOS_SESSION_IDLE_MINUTES", 120),
        session_absolute_hours=_int("GYMOS_SESSION_ABSOLUTE_HOURS", 12),
        whatsapp_mode=os.environ.get("GYMOS_WHATSAPP_MODE", "mock").lower(),
        whatsapp_api_base=os.environ.get("GYMOS_WHATSAPP_API_BASE", "https://graph.facebook.com").rstrip("/"),
        whatsapp_api_version=os.environ.get("GYMOS_WHATSAPP_API_VERSION", "v21.0"),
        enable_demo=_bool("GYMOS_ENABLE_DEMO", not prod),
        demo_public_login=_bool("GYMOS_DEMO_PUBLIC_LOGIN", False),
        demo_password=os.environ.get("GYMOS_DEMO_PASSWORD", ""),
        allow_private_webhooks=_bool("GYMOS_ALLOW_PRIVATE_WEBHOOKS", not prod),
        trust_proxy_headers=_bool("GYMOS_TRUST_PROXY_HEADERS", False),
        rate_limit_per_min=_int("GYMOS_RATE_LIMIT_PER_MIN", 300),
        login_rate_per_min=_int("GYMOS_LOGIN_RATE_PER_MIN", 10),
        log_level=os.environ.get("GYMOS_LOG_LEVEL", "INFO").upper(),
        testing=(env == "test"),
    )
    for k, v in (overrides or {}).items():
        setattr(cfg, k, v)
    if cfg.whatsapp_mode not in ("live", "mock", "disabled"):
        raise RuntimeError("GYMOS_WHATSAPP_MODE must be one of: live, mock, disabled")
    if cfg.is_production:
        problems = []
        if not cfg.encryption_key:
            problems.append("GYMOS_ENCRYPTION_KEY is required in production (python -m gymos.cli gen-key)")
        if not cfg.cookie_secure:
            problems.append("GYMOS_COOKIE_SECURE must be true in production (serve over HTTPS)")
        if cfg.demo_password == "changeme" or cfg.demo_public_login and not cfg.enable_demo:
            problems.append("Demo settings are inconsistent")
        if problems:
            raise RuntimeError("Unsafe production configuration:\n - " + "\n - ".join(problems))
    return cfg


def dev_encryption_key(db_path: str) -> str:
    """Development convenience only: persist a generated key next to the DB."""
    from cryptography.fernet import Fernet
    key_file = Path(db_path).with_suffix(".devkey")
    if key_file.is_file():
        return key_file.read_text().strip()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key().decode()
    key_file.write_text(key)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def random_password(n: int = 14) -> str:
    alphabet = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))
