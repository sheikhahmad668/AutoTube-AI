"""Central configuration. Secrets come from environment variables (.env) or the
encrypted credential store managed in Settings > Credentials. Nothing secret is
ever sent to the browser."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = Path(os.environ.get("ELEX_INSTANCE_DIR", BASE_DIR / "instance"))
STORAGE_DIR = Path(os.environ.get("ELEX_STORAGE_DIR", BASE_DIR / "storage"))

STORAGE_SUBDIRS = [
    "originals", "proxies", "renders", "enhanced", "thumbnails",
    "captions", "transcripts", "analysis", "temporary", "uploads_thumbs", "logs",
]


LOCAL_FFMPEG_DIR = BASE_DIR / "tools" / "ffmpeg" / "bin"


def _tool(name: str, env: str) -> str:
    """Env var wins; else the portable FFmpeg that start_elex.bat downloads into tools/; else PATH."""
    if os.environ.get(env):
        return os.environ[env]
    exe = LOCAL_FFMPEG_DIR / (name + (".exe" if os.name == "nt" else ""))
    return str(exe) if exe.exists() else name


def _persistent_secret(name: str, generator) -> str:
    """Read a secret from env, else from instance/<name>, else generate and store it."""
    env_val = os.environ.get(name)
    if env_val:
        return env_val
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    path = INSTANCE_DIR / f".{name.lower()}"
    if path.exists():
        return path.read_text().strip()
    value = generator()
    path.write_text(value)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return value


def _fernet_key() -> str:
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


class Config:
    SECRET_KEY = _persistent_secret("ELEX_SECRET_KEY", lambda: secrets.token_hex(32))
    ENCRYPTION_KEY = _persistent_secret("ELEX_ENCRYPTION_KEY", _fernet_key)
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{(INSTANCE_DIR / 'elex.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"check_same_thread": False, "timeout": 30}} \
        if SQLALCHEMY_DATABASE_URI.startswith("sqlite") else {}
    MAX_CONTENT_LENGTH = int(os.environ.get("ELEX_MAX_UPLOAD_MB", "8192")) * 1024 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("ELEX_SECURE_COOKIES", "0") == "1"

    FFMPEG_PATH = _tool("ffmpeg", "FFMPEG_PATH")
    FFPROBE_PATH = _tool("ffprobe", "FFPROBE_PATH")

    PUBLIC_BASE_URL = os.environ.get("ELEX_PUBLIC_BASE_URL", "http://127.0.0.1:5000")
    GOOGLE_CLIENT_SECRETS_FILE = os.environ.get(
        "GOOGLE_CLIENT_SECRETS_FILE", str(INSTANCE_DIR / "client_secret.json")
    )
    START_WORKERS = os.environ.get("ELEX_START_WORKERS", "1") == "1"
    TESTING = False


ALLOWED_VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png"}

DEFAULT_SETTINGS = {
    # General
    "app_name": "ELEX Automation",
    "theme": "dark",
    "language": "en",
    "timezone": "Asia/Karachi",
    "export_folder": "",
    "notify_render": True,
    "notify_upload": True,
    "notify_schedule": True,
    # Video processing
    "default_resolution": "1080x1920",
    "default_fps": 30,
    "default_reframe": "blur",     # blur | fit (whole video, no crop) | face | center (crop)
    "output_format": "mp4",
    "hw_encoder": "none",          # none | nvenc | qsv | amf
    "max_concurrent_jobs": 2,
    "temp_storage_limit_gb": 20,
    "default_quality": "balanced",
    # AI
    "ai_provider": "none",          # none | openai | gemini | anthropic | ollama
    "ai_model": "",
    "ai_base_url": "",
    "transcription_provider": "auto",  # auto | faster_whisper | openai | none
    "whisper_model": "base",
    "ai_monthly_call_limit": 2000,
    # YouTube
    "default_privacy": "private",
    "default_meta_language": "en",
    "default_category": "22",
    "default_region": "PK",
    "made_for_kids_default": False,
    # Automation
    "default_clip_count": 5,
    "default_clip_duration": 45,
    "default_edit_preset": "viral_podcast",
    "default_caption_style": "bold_viral",
    "require_approval": True,
    "allow_auto_publish": False,
}
