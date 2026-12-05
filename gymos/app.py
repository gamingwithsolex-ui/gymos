"""Flask application factory."""
from __future__ import annotations

import logging
import secrets
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory

from . import __version__, db as dbmod
from .config import Config, load_config
from .errors import ApiError, RateLimited
from .ratelimit import RateLimiter
from .runtime import Runtime

STATIC_DIR = Path(__file__).parent / "static"
log = logging.getLogger("gymos")


def get_db() -> dbmod.DB:
    """Per-request database connection (closed automatically at teardown)."""
    if "db" not in g:
        g.db = current_rt().open_db()
    return g.db


def current_rt() -> Runtime:
    from flask import current_app
    return current_app.gymos


def create_app(cfg: Config | None = None, *, runtime: Runtime | None = None) -> Flask:
    cfg = cfg or load_config()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    rt = runtime or Runtime.create(cfg)
    dbmod.migrate(rt.cfg.db_path)

    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    app.gymos = rt
    app.limiter = RateLimiter()
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024          # 1 MB request cap (logo upload ≤ 512 KB)
    app.json.sort_keys = False

    from .auth import client_ip

    @app.before_request
    def _begin():
        g.request_id = secrets.token_hex(6)
        g.client_ip = client_ip()
        if request.path.startswith(("/api/", "/webhooks/")):
            ok, retry = app.limiter.hit(f"ip:{g.client_ip}", rt.cfg.rate_limit_per_min)
            if not ok:
                raise RateLimited(retry)

    @app.after_request
    def _headers(resp):
        resp.headers["X-Request-ID"] = getattr(g, "request_id", "")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; script-src 'self'; style-src 'self'; "
            "style-src-attr 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if rt.cfg.cookie_secure:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.teardown_appcontext
    def _close(_exc):
        d = g.pop("db", None)
        if d is not None:
            d.close()

    @app.errorhandler(ApiError)
    def _api_error(e: ApiError):
        body = e.to_dict()
        body["request_id"] = getattr(g, "request_id", "")
        resp = jsonify({"error": body})
        resp.status_code = e.status
        if isinstance(e, RateLimited):
            resp.headers["Retry-After"] = str(e.retry_after)
        return resp

    def _plain(status, code, msg):
        resp = jsonify({"error": {"code": code, "message": msg, "request_id": getattr(g, "request_id", "")}})
        resp.status_code = status
        return resp

    @app.errorhandler(404)
    def _404(_e):
        return _plain(404, "not_found", "Not found.") if request.path.startswith(("/api/", "/webhooks/")) \
            else (send_from_directory(STATIC_DIR, "index.html"), 404)

    @app.errorhandler(405)
    def _405(_e):
        return _plain(405, "method_not_allowed", "Method not allowed.")

    @app.errorhandler(413)
    def _413(_e):
        return _plain(413, "payload_too_large", "The request is too large.")

    @app.errorhandler(Exception)
    def _500(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return _plain(e.code or 500, "http_error", e.description or "Error")
        log.exception("Unhandled error request_id=%s path=%s", getattr(g, "request_id", ""), request.path)
        return _plain(500, "internal_error", "Something went wrong on our side. Please try again; if it persists, quote the request id.")

    @app.get("/")
    def _index():
        resp = send_from_directory(STATIC_DIR, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.get("/api/health")
    def _health():
        try:
            get_db().scalar("SELECT 1")
            db_ok = True
        except Exception:
            db_ok = False
        return jsonify({"status": "ok" if db_ok else "degraded", "version": __version__, "env": rt.cfg.env,
                        "whatsapp_mode": rt.cfg.whatsapp_mode}), (200 if db_ok else 503)

    from .api import register_all
    register_all(app)
    return app
