"""Lightweight in-process scheduler (runs while ELEX is running):
- starts uploads queued for a later time,
- re-verifies uploads that YouTube is still processing / scheduled ones that should now be live,
- warns about upcoming scheduled publications,
- cleans old temporary render folders."""
import logging
import shutil
import threading
import time
from datetime import timedelta
from pathlib import Path

from .extensions import db
from .jobs import enqueue
from .models import Job, Upload, utcnow

log = logging.getLogger("elex.scheduler")
_last_verify = {}


def tick(app):
    with app.app_context():
        from .utils import get_setting, notify, storage
        now = utcnow()
        due = Upload.query.filter(Upload.state == "queued", Upload.upload_at.isnot(None), Upload.upload_at <= now).all()
        for up in due:
            active = Job.query.filter(Job.upload_id == up.id, Job.type == "upload",
                                      Job.status.in_(["queued", "processing", "validating"])).first()
            if not active:
                up.add_history("start_queued", "scheduled upload time reached")
                db.session.commit()
                enqueue("upload", {"upload_id": up.id}, clip_id=up.clip_id, upload_id=up.id, dedupe_key=f"upload:{up.id}")
        if get_setting("notify_schedule"):
            soon = Upload.query.filter(Upload.state == "scheduled", Upload.publish_at.isnot(None),
                                       Upload.publish_at > now, Upload.publish_at <= now + timedelta(hours=24)).all()
            for up in soon:
                notify(f"“{up.title}” goes public at {up.publish_at:%Y-%m-%d %H:%M} UTC on {up.channel.title if up.channel else 'YouTube'}.",
                       "info", "schedule", "/scheduler", dedupe_key=f"soon-{up.id}-{up.publish_at:%Y%m%d%H%M}")
        recheck = Upload.query.filter(
            ((Upload.state == "processing") & (Upload.updated_at < now - timedelta(minutes=2))) |
            ((Upload.state == "scheduled") & (Upload.publish_at < now))).limit(10).all()
        for up in recheck:
            if time.time() - _last_verify.get(up.id, 0) < 600:
                continue
            _last_verify[up.id] = time.time()
            try:
                from .services import youtube
                youtube.verify_upload(up)
            except Exception as exc:  # network/auth problems are retried next round
                db.session.rollback()
                log.info("verify %s failed: %s", up.id, exc)
        tmp = storage("temporary")
        for p in Path(tmp).iterdir():
            try:
                if time.time() - p.stat().st_mtime > 12 * 3600:
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            except OSError:
                pass
        db.session.remove()


def start(app, interval=30):
    def loop():
        time.sleep(5)
        while True:
            try:
                tick(app)
            except Exception:
                log.exception("scheduler tick failed")
            time.sleep(interval)
    t = threading.Thread(target=loop, name="elex-scheduler", daemon=True)
    t.start()
    return t
