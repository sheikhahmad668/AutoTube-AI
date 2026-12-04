"""Persistent background job system.

Jobs are rows in the `job` table, executed by a thread pool inside the Flask
process (no Redis/Celery needed for local use). Heavy FFmpeg work additionally
acquires a render slot, so `max_concurrent_jobs` limits simultaneous renders.
On restart, interrupted jobs are marked failed (retryable) and queued jobs are
resubmitted, so nothing is silently orphaned.
"""
import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from .extensions import db
from .models import Job, utcnow

log = logging.getLogger("elex.jobs")

HANDLERS = {}
TERMINAL = {"completed", "failed", "cancelled"}
ACTIVE = {"queued", "validating", "processing", "paused"}


class JobCancelled(Exception):
    pass


class WaitingApproval(Exception):
    def __init__(self, message="Waiting for approval", result=None):
        super().__init__(message)
        self.result = result


class JobFailed(Exception):
    """Raise with a human-readable explanation of what went wrong."""


def handler(job_type):
    def deco(fn):
        HANDLERS[job_type] = fn
        return fn
    return deco


class JobContext:
    def __init__(self, job_id, runner):
        self.job_id = job_id
        self.runner = runner
        self.proc = None
        self._last_write = 0.0

    @property
    def job(self):
        return db.session.get(Job, self.job_id)

    def _refresh(self):
        db.session.expire_all()
        return db.session.get(Job, self.job_id)

    def progress(self, pct=None, message=None, force=False):
        now = time.time()
        if not force and now - self._last_write < 0.7 and pct not in (0, 100):
            return
        self._last_write = now
        job = self.job
        if pct is not None:
            job.progress = max(0.0, min(100.0, float(pct)))
        if message:
            job.message = message[:500]
        db.session.commit()

    def status(self, status, message=None):
        job = self.job
        job.status = status
        if message:
            job.message = message[:500]
        db.session.commit()

    def log(self, line):
        job = self.job
        stamp = utcnow().strftime("%H:%M:%S")
        job.log = ((job.log or "") + f"[{stamp}] {line}\n")[-60000:]
        db.session.commit()

    def check(self):
        """Cooperative cancellation / pause point."""
        job = self._refresh()
        if job.cancel_requested:
            self._kill()
            raise JobCancelled()
        if job.pause_requested:
            prev = job.status
            job.status, job.message = "paused", "Paused by user"
            db.session.commit()
            while True:
                time.sleep(1.5)
                job = self._refresh()
                if job.cancel_requested:
                    raise JobCancelled()
                if not job.pause_requested:
                    job.status, job.message = prev if prev != "paused" else "processing", "Resumed"
                    db.session.commit()
                    break

    def cancelled(self):
        return bool(self._refresh().cancel_requested)

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.kill()
            except Exception:
                pass

    @contextmanager
    def heavy_slot(self):
        """Limit concurrent FFmpeg renders across all jobs."""
        sem = self.runner.render_semaphore
        waiting_msg = False
        while not sem.acquire(timeout=1.0):
            if not waiting_msg:
                self.progress(None, "Waiting for a free render slot", force=True)
                waiting_msg = True
            self.check()
        try:
            yield
        finally:
            sem.release()


class JobRunner:
    def __init__(self, app, workers=6):
        self.app = app
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="elex-job")
        with app.app_context():
            from .utils import get_setting
            slots = int(get_setting("max_concurrent_jobs") or 2)
        self.render_semaphore = threading.BoundedSemaphore(max(1, min(slots, 8)))
        self.contexts = {}

    def submit(self, job_id):
        self.executor.submit(self._run, job_id)

    def _run(self, job_id):
        with self.app.app_context():
            ctx = JobContext(job_id, self)
            self.contexts[job_id] = ctx
            job = db.session.get(Job, job_id)
            if job is None or job.status in TERMINAL:
                return
            if job.cancel_requested:
                job.status, job.finished_at, job.message = "cancelled", utcnow(), "Cancelled before start"
                db.session.commit()
                return
            fn = HANDLERS.get(job.type)
            if fn is None:
                job.status, job.error = "failed", f"No handler registered for job type '{job.type}'"
                db.session.commit()
                return
            job.status, job.started_at, job.error = "processing", utcnow(), None
            job.attempts = (job.attempts or 0) + 1
            db.session.commit()
            from .utils import notify, redact
            try:
                result = fn(ctx, job.params or {})
                job = ctx._refresh()
                job.status, job.progress, job.result = "completed", 100, result
                job.finished_at = utcnow()
                if not job.message or job.message.startswith("Waiting"):
                    job.message = "Completed"
                db.session.commit()
                _post_complete(job)
            except JobCancelled:
                db.session.rollback()
                job = ctx._refresh()
                job.status, job.finished_at, job.message = "cancelled", utcnow(), "Cancelled by user"
                db.session.commit()
            except WaitingApproval as wa:
                db.session.rollback()
                job = ctx._refresh()
                job.status, job.message, job.result = "waiting_approval", str(wa), wa.result
                db.session.commit()
                notify(f"Job #{job.id} ({job.type}) is waiting for your approval.", "warning", "approval",
                       "/automation")
            except Exception as exc:  # noqa: BLE001 - store real error for the user
                db.session.rollback()
                job = ctx._refresh()
                msg = redact(str(exc)) or exc.__class__.__name__
                job.status, job.error, job.finished_at = "failed", msg, utcnow()
                job.message = msg[:500]
                job.log = (job.log or "") + "\n" + redact(traceback.format_exc())[-6000:]
                db.session.commit()
                log.warning("job %s failed: %s", job_id, msg)
                notify(f"{job.type.replace('_', ' ').title()} job #{job.id} failed: {msg[:300]}", "error", "job_failed",
                       "/jobs")
            finally:
                self.contexts.pop(job_id, None)
                db.session.remove()

    def kill(self, job_id):
        ctx = self.contexts.get(job_id)
        if ctx:
            ctx._kill()

    def recover(self):
        with self.app.app_context():
            for job in Job.query.filter(Job.status.in_(["processing", "validating", "paused"])).all():
                job.status = "failed"
                job.error = job.message = "Interrupted because ELEX was restarted. Use Retry to run it again."
                job.finished_at = utcnow()
            db.session.commit()
            for job in Job.query.filter_by(status="queued").order_by(Job.id).all():
                self.submit(job.id)


def _post_complete(job):
    from .utils import get_setting, notify
    labels = {"render_clip": "Short rendered", "enhance": "Enhancement finished", "upload": "Upload finished",
              "analyze": "Video analysis finished", "import": "Import finished", "workflow": "Workflow finished"}
    if job.type in labels:
        if job.type == "render_clip" and not get_setting("notify_render"):
            return
        link = {"render_clip": "/library", "enhance": "/enhance", "upload": "/publish", "analyze": "/shorts",
                "import": "/new", "workflow": "/automation"}[job.type]
        notify(f"{labels[job.type]} (job #{job.id}). {job.message or ''}".strip(), "success", job.type, link)


_runner = None


def init_runner(app):
    global _runner
    _runner = JobRunner(app)
    _runner.recover()
    return _runner


def runner():
    return _runner


def enqueue(job_type, params=None, project_id=None, clip_id=None, upload_id=None, dedupe_key=None, start=True):
    if dedupe_key:
        existing = Job.query.filter(Job.dedupe_key == dedupe_key, Job.status.in_(list(ACTIVE))).first()
        if existing:
            return existing, False
    job = Job(type=job_type, params=params or {}, project_id=project_id, clip_id=clip_id,
              upload_id=upload_id, dedupe_key=dedupe_key, status="queued", message="Queued")
    db.session.add(job)
    db.session.commit()
    if start and _runner is not None:
        _runner.submit(job.id)
    return job, True


def cancel(job):
    if job.status in TERMINAL:
        return False
    job.cancel_requested = True
    if job.status in ("queued", "waiting_approval"):
        job.status, job.finished_at, job.message = "cancelled", utcnow(), "Cancelled by user"
    db.session.commit()
    if _runner:
        _runner.kill(job.id)
    return True


def retry(job):
    if job.status not in ("failed", "cancelled"):
        return False
    job.status, job.error, job.cancel_requested, job.pause_requested = "queued", None, False, False
    job.progress, job.message, job.finished_at = 0, "Queued for retry", None
    db.session.commit()
    if _runner:
        _runner.submit(job.id)
    return True
