"""Shared helpers: consistent API responses, settings, encrypted secrets,
audit trail, notifications and safe paths."""
import logging
import os
import re
import secrets
import shutil
import unicodedata
from functools import wraps
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, jsonify, request, session

from .config import DEFAULT_SETTINGS, STORAGE_DIR, STORAGE_SUBDIRS
from .extensions import db
from .models import AuditEvent, Notification, Secret, Setting, utcnow

log = logging.getLogger("elex")


# ---------------------------------------------------------------- responses
class ApiError(Exception):
    def __init__(self, message, status=400, code="bad_request", details=None):
        super().__init__(message)
        self.message, self.status, self.code, self.details = message, status, code, details


def ok(data=None, **extra):
    body = {"ok": True, "data": data}
    body.update(extra)
    return jsonify(body)


def body_json():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def require(data, *fields):
    missing = [f for f in fields if data.get(f) in (None, "")]
    if missing:
        raise ApiError(f"Missing required field(s): {', '.join(missing)}", 422, "validation_error")


# ---------------------------------------------------------------- CSRF
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    if current_app.config.get("TESTING") and current_app.config.get("SKIP_CSRF"):
        return
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/"):
        sent = request.headers.get("X-ELEX-CSRF") or request.form.get("_csrf")
        if not sent or sent != session.get("_csrf"):
            raise ApiError("Security check failed (CSRF token missing or expired). Reload the page and try again.",
                           403, "csrf_failed")


# ---------------------------------------------------------------- settings
def get_setting(key, default=None):
    row = db.session.get(Setting, key)
    if row is not None:
        return row.value
    return DEFAULT_SETTINGS.get(key, default)


def all_settings():
    out = dict(DEFAULT_SETTINGS)
    for row in Setting.query.all():
        out[row.key] = row.value
    return out


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        db.session.add(row)
    else:
        row.value = value
    db.session.commit()


# ---------------------------------------------------------------- secrets
SECRET_ENV = {
    "youtube_api_key": "YOUTUBE_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "gemini_api_key": "GEMINI_API_KEY",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "google_client_id": "GOOGLE_CLIENT_ID",
    "google_client_secret": "GOOGLE_CLIENT_SECRET",
}


def fernet():
    return Fernet(current_app.config["ENCRYPTION_KEY"].encode())


def encrypt(text: str) -> str:
    return fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ApiError("Stored credential could not be decrypted (encryption key changed?). Reconnect or re-enter it.",
                       500, "decrypt_failed") from exc


def get_secret(name):
    env = SECRET_ENV.get(name)
    if env and os.environ.get(env):
        return os.environ[env]
    row = db.session.get(Secret, name)
    return decrypt(row.enc_value) if row else None


def secret_source(name):
    env = SECRET_ENV.get(name)
    if env and os.environ.get(env):
        return "environment"
    return "encrypted_store" if db.session.get(Secret, name) else None


def set_secret(name, value):
    row = db.session.get(Secret, name)
    if not value:
        if row:
            db.session.delete(row)
            db.session.commit()
        return
    if row is None:
        db.session.add(Secret(name=name, enc_value=encrypt(value)))
    else:
        row.enc_value = encrypt(value)
    db.session.commit()


def redact(text):
    if not text:
        return text
    text = re.sub(r"(key=)[A-Za-z0-9_\-]+", r"\1[REDACTED]", str(text))
    text = re.sub(r"(Bearer )[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", text)
    text = re.sub(r"(ya29\.)[A-Za-z0-9_\-\.]+", r"\1[REDACTED]", text)
    return re.sub(r"sk-[A-Za-z0-9_\-]{10,}", "sk-[REDACTED]", text)


# ---------------------------------------------------------------- audit / notify
def audit(action, target="", result="ok", details="", actor="user"):
    try:
        db.session.add(AuditEvent(action=action, target=str(target)[:255], result=result,
                                  details=redact(str(details))[:4000], actor=actor))
        db.session.commit()
    except Exception:  # audit must never break the main operation
        db.session.rollback()
        log.exception("audit write failed")


def notify(message, level="info", kind="general", link=None, dedupe_key=None):
    try:
        if dedupe_key and Notification.query.filter_by(dedupe_key=dedupe_key).first():
            return
        db.session.add(Notification(message=message[:1000], level=level, kind=kind, link=link, dedupe_key=dedupe_key))
        db.session.commit()
    except Exception:
        db.session.rollback()
        log.exception("notification write failed")


# ---------------------------------------------------------------- storage
def storage(sub: str) -> Path:
    if sub not in STORAGE_SUBDIRS:
        raise ValueError(sub)
    p = Path(current_app.config.get("STORAGE_DIR", STORAGE_DIR)) / sub
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_storage(app):
    root = Path(app.config.get("STORAGE_DIR", STORAGE_DIR))
    for sub in STORAGE_SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)


def safe_filename(name: str, default="file") -> str:
    name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return (name or default)[:120]


def inside_storage(path) -> bool:
    """Path traversal guard: only serve/delete files inside the storage root."""
    if not path:
        return False
    root = Path(current_app.config.get("STORAGE_DIR", STORAGE_DIR)).resolve()
    try:
        Path(path).resolve().relative_to(root)
        return True
    except ValueError:
        return False


def remove_file(path):
    if path and inside_storage(path) and os.path.exists(path):
        try:
            os.remove(path)
            return True
        except OSError:
            log.warning("could not delete %s", path)
    return False


def disk_free_bytes():
    root = current_app.config.get("STORAGE_DIR", STORAGE_DIR)
    return shutil.disk_usage(root).free


def folder_size(path: Path) -> int:
    total = 0
    for p in Path(path).rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def api_route_errors(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        return fn(*a, **kw)
    return wrapper
