import os
import shutil
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix="elex_test_")
os.environ["ELEX_INSTANCE_DIR"] = os.path.join(_TMP, "instance")
os.environ["ELEX_STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["ELEX_START_WORKERS"] = "0"

_LOCAL_FF = os.path.join(ROOT, "tools", "ffmpeg", "bin")
if os.path.isdir(_LOCAL_FF):
    os.environ["PATH"] = _LOCAL_FF + os.pathsep + os.environ.get("PATH", "")
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg not installed")


@pytest.fixture(scope="session")
def app():
    from app import create_app
    a = create_app({"TESTING": True, "SKIP_CSRF": True, "STORAGE_DIR": os.environ["ELEX_STORAGE_DIR"],
                    "GOOGLE_CLIENT_SECRETS_FILE": os.path.join(_TMP, "instance", "client_secret.json")})
    from app import tasks  # noqa: F401  register job handlers
    with a.app_context():
        from app.utils import set_setting
        # keep the self-test offline and fast: no speech-model download during tests
        set_setting("transcription_provider", "none")
    yield a


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def ctx(app):
    with app.app_context():
        yield


@pytest.fixture(scope="session")
def sample_video():
    if not HAS_FFMPEG:
        pytest.skip("FFmpeg not installed")
    path = os.path.join(_TMP, "sample.mp4")
    if not os.path.exists(path):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100", "-filter_complex",
                        "[1:a]volume='if(lt(mod(t,6),4),1,0)':eval=frame[a]", "-map", "0:v", "-map", "[a]", "-t", "40",
                        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", path], check=True)
    return path


class SyncCtx:
    """Minimal JobContext stand-in that runs handlers synchronously in tests."""
    def __init__(self, job_id=0):
        import threading
        self.job_id = job_id
        self.proc = None
        self.logs = []
        self.runner = type("R", (), {"render_semaphore": threading.BoundedSemaphore(2)})()

    def progress(self, *a, **k): pass
    def status(self, *a, **k): pass
    def log(self, m): self.logs.append(m)
    def check(self): pass
    def cancelled(self): return False

    def heavy_slot(self):
        from contextlib import nullcontext
        return nullcontext()


@pytest.fixture()
def sync_ctx():
    return SyncCtx()
