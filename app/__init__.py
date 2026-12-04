"""ELEX Automation — Flask application factory."""
import logging
import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from sqlalchemy import event
from sqlalchemy.engine import Engine

from .config import BASE_DIR, INSTANCE_DIR, Config
from .extensions import db

load_dotenv(BASE_DIR / ".env")


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):
    try:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()
    except Exception:
        pass


def create_app(overrides=None):
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    app = Flask(__name__, instance_path=str(INSTANCE_DIR))
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _file_logging(app)

    db.init_app(app)
    from . import models  # noqa: F401
    from .utils import ApiError, check_csrf, csrf_token, ensure_storage, get_setting, redact

    with app.app_context():
        db.create_all()
        _migrate(app)
    ensure_storage(app)

    from .routes.api_ai import bp as ai_bp
    from .routes.api_core import bp as core_bp
    from .routes.api_media import bp as media_bp
    from .routes.api_youtube import bp as yt_bp
    from .routes.pages import bp as pages_bp
    for bp in (pages_bp, core_bp, media_bp, yt_bp, ai_bp):
        app.register_blueprint(bp)

    @app.before_request
    def _csrf():
        check_csrf()

    @app.context_processor
    def _inject():
        return {"csrf_token": csrf_token(), "app_name": get_setting("app_name") or "ELEX Automation",
                "theme": get_setting("theme") or "dark"}

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    def _err(message, status, code, details=None):
        return jsonify({"ok": False, "error": {"message": message, "code": code, "details": details}}), status

    @app.errorhandler(ApiError)
    def _api_error(e):
        return _err(e.message, e.status, e.code, e.details)

    @app.errorhandler(413)
    def _too_large(e):
        return _err("File is larger than the configured upload limit (ELEX_MAX_UPLOAD_MB).", 413, "too_large")

    @app.errorhandler(404)
    def _nf(e):
        if request.path.startswith("/api/") or request.path.startswith("/media/"):
            return _err("Not found.", 404, "not_found")
        return e

    @app.errorhandler(Exception)
    def _unhandled(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            if request.path.startswith("/api/"):
                return _err(e.description, e.code, e.name.lower().replace(" ", "_"))
            return e
        db.session.rollback()
        name = e.__class__.__name__
        if name == "HttpError":
            from .services.youtube import explain_http_error
            return _err(explain_http_error(e), 502, "youtube_error")
        if name == "YouTubeAuthError":
            return _err(str(e), 401, "youtube_auth")
        if name == "AIUnavailable":
            return _err(str(e), 400, "ai_unavailable")
        if name == "JobFailed":
            return _err(str(e), 400, "processing_error")
        if name in ("ValueError",):
            return _err(str(e), 422, "validation_error")
        app.logger.exception("Unhandled error")
        return _err(f"Unexpected server error: {redact(str(e))}", 500, "server_error")

    if app.config.get("START_WORKERS") and not app.config.get("TESTING"):
        if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
            start_background(app)
    return app


def _file_logging(app):
    """Also write logs to storage/logs/elex.log (rotating) so problems can be diagnosed later."""
    from logging.handlers import RotatingFileHandler
    from .config import STORAGE_DIR
    if app.config.get("TESTING"):
        return
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    try:
        log_dir = os.path.join(str(app.config.get("STORAGE_DIR", STORAGE_DIR)), "logs")
        os.makedirs(log_dir, exist_ok=True)
        fh = RotatingFileHandler(os.path.join(log_dir, "elex.log"), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        fh.setLevel(logging.INFO)
        root.addHandler(fh)
    except OSError:
        pass


def start_background(app):
    from . import scheduler, tasks  # noqa: F401  (registers job handlers)
    from .jobs import init_runner
    init_runner(app)
    scheduler.start(app)


def _migrate(app):
    """Additive, idempotent schema migrations for existing databases (backup taken first)."""
    from sqlalchemy import inspect, text
    insp = inspect(db.engine)
    wanted = {"clip": {"viral": "TEXT", "folder": "VARCHAR(120)", "kind": "VARCHAR(32)"},
              "upload": {"workflow_job_id": "INTEGER", "history": "TEXT"},
              "source_video": {"waveform_path": "VARCHAR(1000)"}}
    pending = []
    for table, cols in wanted.items():
        if table not in insp.get_table_names():
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        pending += [(table, c, t) for c, t in cols.items() if c not in have]
    if pending:
        uri = app.config["SQLALCHEMY_DATABASE_URI"]
        if uri.startswith("sqlite:///"):
            import shutil
            import time
            path = uri.replace("sqlite:///", "")
            if os.path.exists(path):
                shutil.copy2(path, f"{path}.backup-{int(time.time())}")
        with db.engine.begin() as conn:
            for table, col, typ in pending:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))
