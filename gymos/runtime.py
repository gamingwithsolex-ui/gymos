"""Runtime: the process-wide collaborators (config, clock, secret box, outbound HTTP).
Services take `rt` + `db` so they run identically under Flask, the CLI and tests.
ALL outbound HTTP (WhatsApp Graph API, n8n ping, Sheets check) goes through rt.http,
which tests replace with a fake - no test ever touches the network."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import db as dbmod
from .clock import Clock
from .config import Config, dev_encryption_key
from .crypto import SecretBox


def default_http(method: str, url: str, **kw):
    import requests
    kw.setdefault("timeout", 15)
    return requests.request(method, url, **kw)


@dataclass
class Runtime:
    cfg: Config
    clock: Clock
    box: SecretBox
    http: Callable = field(default=default_http)

    def open_db(self) -> dbmod.DB:
        return dbmod.open_db(self.cfg.db_path)

    @classmethod
    def create(cls, cfg: Config, clock: Clock | None = None, http: Callable | None = None,
               box: SecretBox | None = None) -> "Runtime":
        if box is None:
            key = cfg.encryption_key
            if not key:
                if cfg.is_production:
                    raise RuntimeError("GYMOS_ENCRYPTION_KEY is required in production")
                if cfg.testing:
                    from cryptography.fernet import Fernet
                    key = Fernet.generate_key().decode()
                else:
                    key = dev_encryption_key(cfg.db_path)
            box = SecretBox(key)
        return cls(cfg=cfg, clock=clock or Clock(), box=box, http=http or default_http)
