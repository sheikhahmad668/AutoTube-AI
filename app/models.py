"""Database models. Media files live on disk under storage/; the database only
stores paths and structured metadata."""
import json
from datetime import datetime, timezone

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


class JSONText(db.TypeDecorator):
    impl = db.Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else json.dumps(value)

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(value)


class Setting(db.Model):
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(JSONText)


class Secret(db.Model):
    name = db.Column(db.String(80), primary_key=True)
    enc_value = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class Channel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    channel_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    title = db.Column(db.String(255))
    custom_url = db.Column(db.String(255))
    thumbnail = db.Column(db.String(500))
    subscriber_count = db.Column(db.BigInteger)
    hidden_subscribers = db.Column(db.Boolean, default=False)
    video_count = db.Column(db.BigInteger)
    view_count = db.Column(db.BigInteger)
    uploads_playlist = db.Column(db.String(64))
    enc_token = db.Column(db.Text)
    scopes = db.Column(JSONText)
    token_expiry = db.Column(db.DateTime)
    status = db.Column(db.String(32), default="connected")  # connected | expired | revoked | error
    status_detail = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=False)
    connected_at = db.Column(db.DateTime, default=utcnow)
    last_sync = db.Column(db.DateTime)

    def to_dict(self):
        return {
            "id": self.id, "channel_id": self.channel_id, "title": self.title,
            "custom_url": self.custom_url, "thumbnail": self.thumbnail,
            "subscriber_count": self.subscriber_count, "hidden_subscribers": self.hidden_subscribers,
            "video_count": self.video_count, "view_count": self.view_count,
            "scopes": self.scopes or [], "token_expiry": iso(self.token_expiry),
            "status": self.status, "status_detail": self.status_detail,
            "is_active": self.is_active, "connected_at": iso(self.connected_at),
            "last_sync": iso(self.last_sync),
            "url": f"https://www.youtube.com/channel/{self.channel_id}",
        }


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), default="importing")
    tags = db.Column(JSONText, default=list)
    archived = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    sources = db.relationship("SourceVideo", backref="project", cascade="all, delete-orphan")
    clips = db.relationship("Clip", backref="project", cascade="all, delete-orphan")

    def to_dict(self, deep=False):
        src = self.sources[0] if self.sources else None
        d = {
            "id": self.id, "name": self.name, "status": self.status, "tags": self.tags or [],
            "archived": self.archived, "created_at": iso(self.created_at), "updated_at": iso(self.updated_at),
            "source": src.to_dict() if src else None,
            "clip_count": len([c for c in self.clips if c.status != "candidate"]),
            "candidate_count": len([c for c in self.clips if c.status == "candidate"]),
            "ready_count": len([c for c in self.clips if c.status == "ready"]),
        }
        if deep:
            d["sources"] = [s.to_dict() for s in self.sources]
        return d


class SourceVideo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False, index=True)
    source_type = db.Column(db.String(32), default="upload")
    original_name = db.Column(db.String(255))
    path = db.Column(db.String(1000))
    proxy_path = db.Column(db.String(1000))
    thumb_path = db.Column(db.String(1000))
    waveform_path = db.Column(db.String(1000))
    duration = db.Column(db.Float)
    width = db.Column(db.Integer)
    height = db.Column(db.Integer)
    fps = db.Column(db.Float)
    vcodec = db.Column(db.String(64))
    acodec = db.Column(db.String(64))
    audio_tracks = db.Column(db.Integer)
    size = db.Column(db.BigInteger)
    container = db.Column(db.String(64))
    meta = db.Column(JSONText)
    rights_confirmed = db.Column(db.Boolean, default=False)
    transcript_path = db.Column(db.String(1000))
    transcript_status = db.Column(db.String(64), default="none")
    analysis_path = db.Column(db.String(1000))
    analysis_status = db.Column(db.String(64), default="none")
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {
            "id": self.id, "project_id": self.project_id, "source_type": self.source_type,
            "original_name": self.original_name, "duration": self.duration,
            "width": self.width, "height": self.height, "fps": self.fps,
            "vcodec": self.vcodec, "acodec": self.acodec, "audio_tracks": self.audio_tracks,
            "size": self.size, "container": self.container,
            "aspect": f"{self.width}:{self.height}" if self.width else None,
            "has_proxy": bool(self.proxy_path), "has_thumb": bool(self.thumb_path),
            "thumb_url": f"/media/source/{self.id}/thumb" if self.thumb_path else None,
            "video_url": f"/media/source/{self.id}/proxy" if self.proxy_path else (f"/media/source/{self.id}/original" if self.path else None),
            "waveform_url": f"/media/source/{self.id}/waveform" if self.waveform_path else None,
            "transcript_status": self.transcript_status, "analysis_status": self.analysis_status,
            "rights_confirmed": self.rights_confirmed, "created_at": iso(self.created_at),
            "original_url": (self.meta or {}).get("youtube_url"),
            "youtube": {k: ((self.meta or {}).get("youtube") or {}).get(k) for k in ("title", "channel", "license", "max_height")}
            if (self.meta or {}).get("youtube") else None,
        }


class Clip(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False, index=True)
    source_id = db.Column(db.Integer, db.ForeignKey("source_video.id"), index=True)
    kind = db.Column(db.String(32), default="short")  # short | enhanced
    title = db.Column(db.String(255))
    start = db.Column(db.Float, nullable=False, default=0)
    end = db.Column(db.Float, nullable=False, default=0)
    score = db.Column(db.Float)
    score_breakdown = db.Column(JSONText)
    explanation = db.Column(db.Text)
    hook = db.Column(db.Text)
    transcript_text = db.Column(db.Text)
    edit_spec = db.Column(JSONText)
    edited = db.Column(db.Boolean, default=False)
    output_path = db.Column(db.String(1000))
    thumb_path = db.Column(db.String(1000))
    output_meta = db.Column(JSONText)
    status = db.Column(db.String(32), default="candidate", index=True)
    # candidate | queued | rendering | ready | failed | archived
    seo = db.Column(JSONText)
    viral = db.Column(JSONText)
    folder = db.Column(db.String(120))
    tags = db.Column(JSONText, default=list)
    error = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    source = db.relationship("SourceVideo")

    @property
    def duration(self):
        return max(0.0, (self.end or 0) - (self.start or 0))

    def upload_state(self):
        ups = Upload.query.filter_by(clip_id=self.id).order_by(Upload.id.desc()).first()
        return ups.state if ups else None

    def to_dict(self):
        import os
        size = os.path.getsize(self.output_path) if self.output_path and os.path.exists(self.output_path) else None
        return {
            "id": self.id, "project_id": self.project_id, "project_name": self.project.name if self.project else None,
            "source_id": self.source_id, "kind": self.kind, "title": self.title,
            "start": self.start, "end": self.end, "duration": round(self.duration, 2),
            "score": self.score, "score_breakdown": self.score_breakdown, "explanation": self.explanation,
            "hook": self.hook, "transcript_text": self.transcript_text, "edit_spec": self.edit_spec,
            "edited": self.edited, "status": self.status, "seo": self.seo, "viral": self.viral,
            "folder": self.folder, "tags": self.tags or [], "error": self.error,
            "output_meta": self.output_meta, "file_size": size,
            "video_url": f"/media/clip/{self.id}/video" if self.output_path else None,
            "download_url": f"/media/clip/{self.id}/video?download=1" if self.output_path else None,
            "thumb_url": f"/media/clip/{self.id}/thumb" if self.thumb_path else None,
            "source_video_url": self.source.to_dict()["video_url"] if self.source else None,
            "upload_state": self.upload_state(),
            "created_at": iso(self.created_at), "updated_at": iso(self.updated_at),
        }


class Job(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(48), nullable=False, index=True)
    status = db.Column(db.String(32), default="queued", index=True)
    # queued | validating | processing | waiting_approval | paused | completed | failed | cancelled
    progress = db.Column(db.Float, default=0)
    message = db.Column(db.String(500))
    project_id = db.Column(db.Integer, index=True)
    clip_id = db.Column(db.Integer, index=True)
    upload_id = db.Column(db.Integer, index=True)
    params = db.Column(JSONText)
    result = db.Column(JSONText)
    error = db.Column(db.Text)
    log = db.Column(db.Text, default="")
    dedupe_key = db.Column(db.String(200), index=True)
    cancel_requested = db.Column(db.Boolean, default=False)
    pause_requested = db.Column(db.Boolean, default=False)
    attempts = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=utcnow)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)

    def to_dict(self, with_log=False):
        d = {
            "id": self.id, "type": self.type, "status": self.status, "progress": round(self.progress or 0, 1),
            "message": self.message, "project_id": self.project_id, "clip_id": self.clip_id,
            "upload_id": self.upload_id, "params": self.params, "result": self.result, "error": self.error,
            "attempts": self.attempts, "created_at": iso(self.created_at), "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at), "cancel_requested": self.cancel_requested,
        }
        if with_log:
            d["log"] = self.log
        return d


class Upload(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    clip_id = db.Column(db.Integer, db.ForeignKey("clip.id"), index=True)
    channel_db_id = db.Column(db.Integer, db.ForeignKey("channel.id"), index=True)
    title = db.Column(db.String(255))
    description = db.Column(db.Text)
    tags = db.Column(JSONText, default=list)
    category_id = db.Column(db.String(8), default="22")
    privacy = db.Column(db.String(16), default="private")
    made_for_kids = db.Column(db.Boolean, default=False)
    language = db.Column(db.String(16))
    publish_at = db.Column(db.DateTime)       # UTC, YouTube-side scheduled publish
    upload_at = db.Column(db.DateTime)        # UTC, ELEX-side queued upload start
    timezone = db.Column(db.String(64))
    thumbnail_mode = db.Column(db.String(16), default="none")  # none | clip | custom
    thumbnail_path = db.Column(db.String(1000))
    state = db.Column(db.String(32), default="draft", index=True)
    # draft | awaiting_approval | queued | uploading | processing | uploaded | scheduled | published | failed | cancelled
    bytes_sent = db.Column(db.BigInteger, default=0)
    total_bytes = db.Column(db.BigInteger, default=0)
    youtube_video_id = db.Column(db.String(32), index=True)
    verified = db.Column(JSONText)
    error = db.Column(db.Text)
    workflow_job_id = db.Column(db.Integer)
    history = db.Column(JSONText, default=list)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    clip = db.relationship("Clip")
    channel = db.relationship("Channel")

    def add_history(self, action, detail=""):
        h = list(self.history or [])
        h.append({"at": iso(utcnow()), "action": action, "detail": detail})
        self.history = h

    def to_dict(self):
        return {
            "id": self.id, "clip_id": self.clip_id,
            "clip": {"title": self.clip.title, "thumb_url": f"/media/clip/{self.clip.id}/thumb" if self.clip and self.clip.thumb_path else None,
                     "duration": self.clip.duration} if self.clip else None,
            "channel": {"id": self.channel.id, "title": self.channel.title, "thumbnail": self.channel.thumbnail} if self.channel else None,
            "title": self.title, "description": self.description, "tags": self.tags or [],
            "category_id": self.category_id, "privacy": self.privacy, "made_for_kids": self.made_for_kids,
            "language": self.language, "publish_at": iso(self.publish_at), "upload_at": iso(self.upload_at),
            "timezone": self.timezone, "thumbnail_mode": self.thumbnail_mode, "state": self.state,
            "bytes_sent": self.bytes_sent, "total_bytes": self.total_bytes,
            "percent": round(100 * self.bytes_sent / self.total_bytes, 1) if self.total_bytes else 0,
            "youtube_video_id": self.youtube_video_id,
            "youtube_url": f"https://www.youtube.com/watch?v={self.youtube_video_id}" if self.youtube_video_id else None,
            "studio_url": f"https://studio.youtube.com/video/{self.youtube_video_id}/edit" if self.youtube_video_id else None,
            "verified": self.verified, "error": self.error, "history": self.history or [],
            "created_at": iso(self.created_at), "updated_at": iso(self.updated_at),
        }


class AnalyticsSnapshot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    channel_db_id = db.Column(db.Integer, db.ForeignKey("channel.id"), index=True)
    kind = db.Column(db.String(64), index=True)
    params_key = db.Column(db.String(255), index=True)
    data = db.Column(JSONText)
    source = db.Column(db.String(64), default="youtube_analytics_api")
    fetched_at = db.Column(db.DateTime, default=utcnow)


class Inspiration(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    video_id = db.Column(db.String(32), unique=True)
    title = db.Column(db.String(500))
    channel_title = db.Column(db.String(255))
    thumbnail = db.Column(db.String(500))
    data = db.Column(JSONText)
    note = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {"id": self.id, "video_id": self.video_id, "title": self.title, "channel_title": self.channel_title,
                "thumbnail": self.thumbnail, "data": self.data, "note": self.note, "created_at": iso(self.created_at),
                "url": f"https://www.youtube.com/watch?v={self.video_id}"}


class WorkflowPreset(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    config = db.Column(JSONText)
    enabled = db.Column(db.Boolean, default=False)
    run_on_import = db.Column(db.Boolean, default=False)
    approval_required = db.Column(db.Boolean, default=True)
    publish_authorized = db.Column(db.Boolean, default=False)
    channel_db_id = db.Column(db.Integer, db.ForeignKey("channel.id"))
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    channel = db.relationship("Channel")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "config": self.config or {}, "enabled": self.enabled,
                "run_on_import": self.run_on_import, "approval_required": self.approval_required,
                "publish_authorized": self.publish_authorized, "channel_db_id": self.channel_db_id,
                "channel_title": self.channel.title if self.channel else None,
                "created_at": iso(self.created_at), "updated_at": iso(self.updated_at)}


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(48))
    level = db.Column(db.String(16), default="info")  # info | success | warning | error
    message = db.Column(db.String(1000))
    link = db.Column(db.String(500))
    dedupe_key = db.Column(db.String(200), index=True)
    read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {"id": self.id, "kind": self.kind, "level": self.level, "message": self.message,
                "link": self.link, "read": self.read, "created_at": iso(self.created_at)}


class AuditEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(64), default="user")
    action = db.Column(db.String(120), index=True)
    target = db.Column(db.String(255))
    result = db.Column(db.String(32))
    details = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    def to_dict(self):
        return {"id": self.id, "actor": self.actor, "action": self.action, "target": self.target,
                "result": self.result, "details": self.details, "created_at": iso(self.created_at)}
