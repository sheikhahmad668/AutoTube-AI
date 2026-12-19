"""Core APIs: dashboard, projects/imports, library, jobs, settings, notifications."""
import json
import os
import shutil
from datetime import timedelta
from pathlib import Path

from flask import Blueprint, current_app, request

from ..config import ALLOWED_VIDEO_EXT, DEFAULT_SETTINGS
from ..extensions import db
from ..jobs import ACTIVE, cancel, enqueue, retry, runner
from ..models import (AnalyticsSnapshot, AuditEvent, Channel, Clip, Job, Notification, Project, SourceVideo, Upload,
                      utcnow)
from ..utils import (ApiError, all_settings, audit, body_json, disk_free_bytes, folder_size, get_setting, ok,
                     remove_file, require, safe_filename, secret_source, set_secret, set_setting, storage)

bp = Blueprint("core", __name__, url_prefix="/api")


# ------------------------------------------------------------------ dashboard
@bp.get("/dashboard/summary")
def dashboard_summary():
    active_ch = Channel.query.filter_by(is_active=True).first() or Channel.query.first()
    since = utcnow() - timedelta(days=7)
    uploaded_states = ["uploaded", "published", "processing", "scheduled"]
    stats = {
        "total_projects": Project.query.filter_by(archived=False).count(),
        "videos_imported": SourceVideo.query.count(),
        "shorts_generated": Clip.query.filter(Clip.kind == "short", Clip.output_path.isnot(None)).count(),
        "ready_for_review": Clip.query.filter(Clip.status == "ready", ~Clip.id.in_(
            db.session.query(Upload.clip_id).filter(Upload.clip_id.isnot(None)))).count(),
        "candidates": Clip.query.filter_by(status="candidate").count(),
        "videos_uploaded": Upload.query.filter(Upload.state.in_(uploaded_states)).count(),
        "scheduled_uploads": Upload.query.filter(Upload.state.in_(["scheduled"]) | ((Upload.state == "queued") & Upload.upload_at.isnot(None))).count(),
        "processing": Job.query.filter(Job.status.in_(["queued", "validating", "processing"])).count(),
        "failures": Job.query.filter(Job.status == "failed", Job.created_at >= since).count(),
        "channels": Channel.query.count(),
        "total_views": active_ch.view_count if active_ch else None,
        "subscribers": active_ch.subscriber_count if active_ch else None,
        "subscriber_change": None, "engagement_rate": None, "performance": None, "performance_meta": None,
    }
    if active_ch:
        snap = AnalyticsSnapshot.query.filter_by(channel_db_id=active_ch.id, kind="overview") \
            .order_by(AnalyticsSnapshot.id.desc()).first()
        if snap and snap.data:
            tot = (snap.data.get("totals") or {})
            if tot.get("available") and tot.get("rows"):
                r = tot["rows"][0]
                stats["subscriber_change"] = (r.get("subscribersGained") or 0) - (r.get("subscribersLost") or 0)
                if r.get("views"):
                    stats["engagement_rate"] = round(100 * ((r.get("likes") or 0) + (r.get("comments") or 0)) / r["views"], 2)
            daily = snap.data.get("daily") or {}
            if daily.get("available"):
                stats["performance"] = daily.get("rows")
            stats["performance_meta"] = {"fetched_at": snap.fetched_at.isoformat() + "Z", "range": snap.data.get("range"),
                                         "source": "YouTube Analytics API (cached)"}
    projects = [p.to_dict() for p in Project.query.filter_by(archived=False).order_by(Project.updated_at.desc()).limit(6)]
    jobs = [j.to_dict() for j in Job.query.filter(Job.status.in_(list(ACTIVE) + ["waiting_approval"]))
            .order_by(Job.id.desc()).limit(8)]
    recent_done = [j.to_dict() for j in Job.query.filter(Job.status.in_(["completed", "failed"]))
                   .order_by(Job.id.desc()).limit(5)]
    return ok({"stats": stats, "projects": projects, "jobs": jobs, "recent_jobs": recent_done,
               "channel": active_ch.to_dict() if active_ch else None, "actions": recommended_actions(active_ch)})


def recommended_actions(ch):
    from ..services import ai, transcription
    acts = []
    if not ch:
        acts.append({"title": "Connect your YouTube channel", "detail": "Needed for uploads, scheduling, analytics and comments.",
                     "link": "/settings#youtube", "priority": "high"})
    elif ch.status != "connected":
        acts.append({"title": f"Reconnect “{ch.title}”", "detail": ch.status_detail or "Authorization is no longer valid.",
                     "link": "/settings#youtube", "priority": "high"})
    pending = SourceVideo.query.filter(SourceVideo.analysis_status.in_(["none", "failed"]), SourceVideo.duration.isnot(None)).limit(3).all()
    for s in pending:
        acts.append({"title": f"Find Shorts in “{s.project.name}”", "detail": "This video hasn't been analyzed yet.",
                     "link": f"/shorts?project={s.project_id}", "priority": "medium"})
    cands = Clip.query.filter_by(status="candidate").count()
    if cands:
        acts.append({"title": f"Review {cands} suggested clip{'s' if cands != 1 else ''}", "detail": "Pick the best candidates and render them.",
                     "link": "/shorts", "priority": "medium"})
    ready = Clip.query.filter(Clip.status == "ready", ~Clip.id.in_(db.session.query(Upload.clip_id).filter(Upload.clip_id.isnot(None)))).count()
    if ready:
        acts.append({"title": f"{ready} rendered Short{'s' if ready != 1 else ''} ready to publish",
                     "detail": "Generate metadata in SEO Studio, then upload or schedule.", "link": "/publish", "priority": "medium"})
    weak = [c for c in Clip.query.filter(Clip.status == "ready", Clip.viral.isnot(None)).order_by(Clip.id.desc()).limit(20)
            if (c.viral or {}).get("overall", 100) < 55]
    if weak:
        acts.append({"title": f"Improve “{weak[0].title}”", "detail": "; ".join((weak[0].viral or {}).get("suggestions", [])[:2]),
                     "link": f"/editor/{weak[0].id}", "priority": "low"})
    if ch:
        snap = AnalyticsSnapshot.query.filter_by(channel_db_id=ch.id, kind="growth").order_by(AnalyticsSnapshot.id.desc()).first()
        if snap and snap.data:
            for r in (snap.data.get("recommendations") or [])[:2]:
                acts.append({"title": r["title"], "detail": r.get("evidence", ""), "link": "/growth", "priority": r.get("priority", "medium")})
    if not any(transcription.available_providers().values()):
        acts.append({"title": "Enable transcription", "detail": "Install faster-whisper (free, local) or add an OpenAI key for captions and smarter clip selection.",
                     "link": "/settings#ai", "priority": "medium"})
    if not ai.available():
        acts.append({"title": "Connect an AI provider (optional)", "detail": "Unlocks AI titles, hooks and multilingual metadata. ELEX works without it in heuristic mode.",
                     "link": "/settings#ai", "priority": "low"})
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(acts, key=lambda a: order.get(a["priority"], 3))[:8]


@bp.get("/search")
def search():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return ok([])
    like = f"%{q}%"
    out = [{"type": "project", "title": p.name, "link": f"/shorts?project={p.id}"} for p in Project.query.filter(Project.name.ilike(like)).limit(5)]
    out += [{"type": "short", "title": c.title, "link": f"/editor/{c.id}"} for c in Clip.query.filter(Clip.title.ilike(like)).limit(8)]
    out += [{"type": "upload", "title": u.title, "link": "/publish"} for u in Upload.query.filter(Upload.title.ilike(like)).limit(5)]
    return ok(out)


# ------------------------------------------------------------------ projects & import
@bp.get("/projects")
def list_projects():
    q = Project.query
    if not request.args.get("include_archived"):
        q = q.filter_by(archived=False)
    return ok([p.to_dict() for p in q.order_by(Project.updated_at.desc()).all()])


@bp.get("/projects/<int:pid>")
def get_project(pid):
    p = db.session.get(Project, pid) or _nf("Project")
    d = p.to_dict(deep=True)
    d["jobs"] = [j.to_dict() for j in Job.query.filter_by(project_id=pid).order_by(Job.id.desc()).limit(10)]
    return ok(d)


@bp.patch("/projects/<int:pid>")
def update_project(pid):
    p = db.session.get(Project, pid) or _nf("Project")
    data = body_json()
    if "name" in data:
        if not str(data["name"]).strip():
            raise ApiError("Project name cannot be empty.", 422)
        p.name = str(data["name"]).strip()[:255]
    if "archived" in data:
        p.archived = bool(data["archived"])
    if "tags" in data:
        p.tags = [str(t)[:40] for t in data["tags"]][:20]
    db.session.commit()
    return ok(p.to_dict())


@bp.delete("/projects/<int:pid>")
def delete_project(pid):
    p = db.session.get(Project, pid) or _nf("Project")
    delete_original = request.args.get("delete_original") == "1"
    if Job.query.filter(Job.project_id == pid, Job.status.in_(["processing", "validating"])).first():
        raise ApiError("A job is still processing this project. Cancel it first.", 409)
    removed, kept = 0, []
    for c in p.clips:
        removed += _delete_clip_files(c)
        for up in Upload.query.filter_by(clip_id=c.id).all():
            if up.youtube_video_id:
                up.clip_id = None
            else:
                db.session.delete(up)
    for s in p.sources:
        for path in (s.proxy_path if s.proxy_path != s.path else None, s.thumb_path, s.waveform_path,
                     s.transcript_path, s.analysis_path):
            removed += int(remove_file(path))
        if delete_original:
            removed += int(remove_file(s.path))
        elif s.path:
            kept.append(s.path)
    name = p.name
    db.session.delete(p)
    db.session.commit()
    audit("project.delete", name, "ok", f"files removed={removed}, original kept={bool(kept)}")
    return ok({"files_removed": removed, "originals_kept": kept})


@bp.post("/imports")
def create_import():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("Choose a video file to import.", 422)
    ext = Path(f.filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXT:
        raise ApiError(f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(ALLOWED_VIDEO_EXT))}.", 415)
    if request.form.get("rights_confirmed") not in ("1", "true", "on"):
        raise ApiError("Please confirm you own this video or have permission to edit and publish it.", 422)
    size = request.content_length or 0
    if size and disk_free_bytes() < size * 3:
        raise ApiError("Not enough free disk space to import and process this video (need about 3× the file size).", 507)
    name = (request.form.get("name") or Path(f.filename).stem).strip()[:255] or "Untitled project"
    project = Project(name=name, status="importing")
    db.session.add(project)
    db.session.flush()
    dest = storage("originals") / f"p{project.id}_{safe_filename(Path(f.filename).stem)}{ext}"
    f.save(dest)
    src = SourceVideo(project_id=project.id, source_type="upload", original_name=f.filename[:255], path=str(dest),
                      rights_confirmed=True, size=os.path.getsize(dest))
    db.session.add(src)
    db.session.commit()
    try:
        auto_raw = json.loads(request.form.get("auto") or "{}")
    except ValueError:
        auto_raw = {}
    after, auto = _after_options({"after": request.form.get("after"), "auto": auto_raw})
    job, _ = enqueue("import", {"source_id": src.id, "after": after, "auto": auto}, project_id=project.id,
                     dedupe_key=f"import:{src.id}")
    audit("import.start", name, "ok", f"{f.filename} after={after}")
    return ok({"project": project.to_dict(), "job": job.to_dict()}), 201


def _after_options(d):
    after = d.get("after") or "none"
    if after not in ("none", "analyze", "auto") and not str(after).startswith("workflow:"):
        raise ApiError("Unknown 'after import' option.", 422)
    if str(after).startswith("workflow:"):
        from ..models import WorkflowPreset
        if not db.session.get(WorkflowPreset, int(str(after).split(":", 1)[1])):
            raise ApiError("That workflow no longer exists.", 422)
    auto = d.get("auto") or {}
    from ..services import captions as cap
    from ..services import render as rnd
    clean = {}
    if auto.get("clip_count"):
        clean["clip_count"] = max(1, min(20, int(auto["clip_count"])))
    if auto.get("clip_length"):
        clean["clip_length"] = max(10.0, min(180.0, float(auto["clip_length"])))
    if auto.get("edit_preset"):
        if auto["edit_preset"] not in rnd.EDIT_PRESETS:
            raise ApiError("Unknown editing preset.", 422)
        clean["edit_preset"] = auto["edit_preset"]
    if auto.get("caption_style"):
        if auto["caption_style"] not in cap.CAPTION_STYLES:
            raise ApiError("Unknown caption style.", 422)
        clean["caption_style"] = auto["caption_style"]
    if auto.get("quality") in rnd.QUALITY:
        clean["quality"] = auto["quality"]
    if auto.get("language"):
        clean["language"] = str(auto["language"])[:8]
    return after, clean


@bp.post("/imports/url/inspect")
def inspect_url():
    from ..services import downloader
    d = body_json()
    try:
        info = downloader.inspect(d.get("url"))
    except ValueError as exc:
        raise ApiError(str(exc), 422, "bad_url")
    owned = Channel.query.filter_by(channel_id=info.get("channel_id")).first() if info.get("channel_id") else None
    info["owned_channel"] = owned.title if owned else None
    dup = None
    for s in SourceVideo.query.filter(SourceVideo.source_type == "youtube").all():
        if ((s.meta or {}).get("youtube") or {}).get("id") == info["id"]:
            dup = {"project_id": s.project_id, "name": s.project.name}
            break
    info["already_imported"] = dup
    est = info.get("estimated_bytes") or 0
    info["disk_ok"] = not est or disk_free_bytes() > est * 4
    info["free_bytes"] = disk_free_bytes()
    return ok(info)


DEFAULT_IMPORT_HEIGHT = 1080


@bp.post("/imports/url")
def import_url():
    from ..services import downloader
    d = body_json()
    try:
        canonical, vid = downloader.normalize_url(d.get("url"))
    except ValueError as exc:
        raise ApiError(str(exc), 422, "bad_url")
    if not downloader.available():
        raise ApiError("The YouTube downloader is not installed yet. Close ELEX and run start_elex.bat again.", 503)
    if not d.get("rights_confirmed"):
        raise ApiError("Please confirm you own this video or have permission to download, edit and republish it.", 422)
    # Shorts are rendered at 1080x1920, so 1080p is the default: 4K/8K sources are many times larger and
    # slower to download, decode, analyze and render without improving the result. "original" = no cap.
    raw_q = d.get("max_height")
    if raw_q in (None, "", 0, "0"):
        max_height = DEFAULT_IMPORT_HEIGHT
    elif str(raw_q).lower() == "original":
        max_height = None
    else:
        try:
            max_height = int(raw_q)
        except (TypeError, ValueError):
            raise ApiError("Unsupported quality.", 422)
        if max_height not in (4320, 2160, 1440, 1080, 720, 480, 360):
            raise ApiError("Unsupported quality.", 422)
    after, auto = _after_options(d)
    name = (d.get("name") or "").strip()[:255]
    project = Project(name=name or f"YouTube {vid}", status="downloading")
    db.session.add(project)
    db.session.flush()
    src = SourceVideo(project_id=project.id, source_type="youtube", original_name=canonical, rights_confirmed=True,
                      meta={"youtube_url": canonical, "youtube_id": vid})
    db.session.add(src)
    db.session.commit()
    job, _ = enqueue("import_url", {"source_id": src.id, "url": canonical, "max_height": int(max_height) if max_height else None,
                                    "name_given": bool(name), "after": after, "auto": auto},
                     project_id=project.id, dedupe_key=f"import_url:{src.id}")
    audit("import.youtube", canonical, "ok", f"quality={'original' if not max_height else max_height} after={after}")
    return ok({"project": project.to_dict(), "job": job.to_dict()}), 201


@bp.post("/projects/<int:pid>/reprocess")
def reprocess(pid):
    p = db.session.get(Project, pid) or _nf("Project")
    if not p.sources:
        raise ApiError("Project has no source video.", 409)
    src = p.sources[0]
    if src.source_type == "youtube" and (not src.path or not os.path.exists(src.path)):
        url = (src.meta or {}).get("youtube_url")
        job, created = enqueue("import_url", {"source_id": src.id, "url": url, "name_given": True},
                               project_id=pid, dedupe_key=f"import_url:{src.id}")
    else:
        job, created = enqueue("import", {"source_id": src.id}, project_id=pid, dedupe_key=f"import:{src.id}")
    return ok({"job": job.to_dict(), "created": created})


@bp.get("/imports/<int:job_id>/status")
def import_status(job_id):
    j = db.session.get(Job, job_id) or _nf("Job")
    return ok(j.to_dict())


# ------------------------------------------------------------------ jobs
@bp.get("/jobs")
def list_jobs():
    q = Job.query
    if request.args.get("status"):
        q = q.filter(Job.status.in_(request.args["status"].split(",")))
    if request.args.get("type"):
        q = q.filter(Job.type == request.args["type"])
    if request.args.get("project_id"):
        q = q.filter(Job.project_id == int(request.args["project_id"]))
    if request.args.get("clip_id"):
        q = q.filter(Job.clip_id == int(request.args["clip_id"]))
    page = max(1, int(request.args.get("page", 1)))
    per = min(100, int(request.args.get("per_page", 30)))
    total = q.count()
    items = q.order_by(Job.id.desc()).offset((page - 1) * per).limit(per).all()
    return ok([j.to_dict() for j in items], total=total, page=page, per_page=per)


@bp.post("/jobs/batch-status")
def jobs_batch():
    ids = [int(i) for i in (body_json().get("ids") or [])][:100]
    return ok({j.id: j.to_dict() for j in Job.query.filter(Job.id.in_(ids)).all()} if ids else {})


@bp.get("/jobs/<int:jid>")
def get_job(jid):
    j = db.session.get(Job, jid) or _nf("Job")
    return ok(j.to_dict(with_log=True))


@bp.post("/jobs/<int:jid>/cancel")
def cancel_job(jid):
    j = db.session.get(Job, jid) or _nf("Job")
    if not cancel(j):
        raise ApiError(f"Job is already {j.status}.", 409)
    if j.upload_id:
        up = db.session.get(Upload, j.upload_id)
        if up and up.state in ("queued", "uploading") and not up.youtube_video_id:
            up.state = "cancelled"
            up.add_history("cancelled", "job cancelled by user")
            db.session.commit()
    audit("job.cancel", f"#{jid} {j.type}")
    return ok(j.to_dict())


@bp.post("/jobs/<int:jid>/retry")
def retry_job(jid):
    j = db.session.get(Job, jid) or _nf("Job")
    if j.upload_id:
        up = db.session.get(Upload, j.upload_id)
        if up and up.state in ("failed", "cancelled"):
            up.state = "queued"
            up.add_history("retry", "")
            db.session.commit()
    if not retry(j):
        raise ApiError(f"Only failed or cancelled jobs can be retried (this one is {j.status}).", 409)
    audit("job.retry", f"#{jid} {j.type}")
    return ok(j.to_dict())


@bp.post("/jobs/<int:jid>/pause")
def pause_job(jid):
    j = db.session.get(Job, jid) or _nf("Job")
    if j.status not in ("processing", "queued", "validating"):
        raise ApiError("Only running jobs can be paused.", 409)
    j.pause_requested = True
    db.session.commit()
    return ok(j.to_dict())


@bp.post("/jobs/<int:jid>/resume")
def resume_job(jid):
    j = db.session.get(Job, jid) or _nf("Job")
    j.pause_requested = False
    db.session.commit()
    return ok(j.to_dict())


# ------------------------------------------------------------------ library
LIB_CATEGORIES = ["all", "sources", "generated", "drafts", "edited", "enhanced", "ready", "scheduled", "uploaded",
                  "failed", "archived"]


@bp.get("/library")
def library():
    cat = request.args.get("category", "all")
    q_text = (request.args.get("q") or "").strip()
    sort = request.args.get("sort", "newest")
    if cat == "sources":
        q = SourceVideo.query.join(Project)
        if q_text:
            q = q.filter(Project.name.ilike(f"%{q_text}%"))
        items = [{**s.to_dict(), "type": "source", "title": s.project.name} for s in q.order_by(SourceVideo.id.desc()).all()]
        return ok(items, total=len(items))
    q = Clip.query
    up_sub = lambda states: db.session.query(Upload.clip_id).filter(Upload.state.in_(states), Upload.clip_id.isnot(None))
    filters = {
        "all": (Clip.status.notin_(["archived", "candidate"])),
        "generated": (Clip.kind == "short") & Clip.output_path.isnot(None) & (Clip.status != "archived"),
        "drafts": Clip.status == "candidate",
        "edited": (Clip.edited.is_(True)) & (Clip.status != "archived"),
        "enhanced": (Clip.kind == "enhanced") & (Clip.status != "archived"),
        "ready": (Clip.status == "ready") & ~Clip.id.in_(up_sub(["uploaded", "published", "processing", "scheduled", "uploading"])),
        "scheduled": Clip.id.in_(up_sub(["scheduled", "queued"])),
        "uploaded": Clip.id.in_(up_sub(["uploaded", "published", "processing"])),
        "failed": Clip.status == "failed",
        "archived": Clip.status == "archived",
    }
    if cat not in filters:
        raise ApiError(f"Unknown category. Use one of: {', '.join(LIB_CATEGORIES)}", 422)
    q = q.filter(filters[cat])
    if q_text:
        q = q.filter(Clip.title.ilike(f"%{q_text}%") | Clip.transcript_text.ilike(f"%{q_text}%"))
    if request.args.get("project_id"):
        q = q.filter(Clip.project_id == int(request.args["project_id"]))
    if request.args.get("folder"):
        q = q.filter(Clip.folder == request.args["folder"])
    order = {"newest": Clip.id.desc(), "oldest": Clip.id.asc(), "score": Clip.score.desc(), "title": Clip.title.asc(),
             "duration": (Clip.end - Clip.start).desc()}.get(sort, Clip.id.desc())
    items = [{**c.to_dict(), "type": "clip"} for c in q.order_by(order).limit(500).all()]
    folders = sorted({f for (f,) in db.session.query(Clip.folder).filter(Clip.folder.isnot(None)).distinct() if f})
    return ok(items, total=len(items), folders=folders)


@bp.patch("/clips/<int:cid>")
def update_clip(cid):
    c = db.session.get(Clip, cid) or _nf("Clip")
    data = body_json()
    if "title" in data:
        c.title = str(data["title"]).strip()[:255] or c.title
    if "folder" in data:
        c.folder = (str(data["folder"]).strip()[:120] or None) if data["folder"] else None
    if "tags" in data:
        c.tags = [str(t)[:40] for t in data["tags"]][:20]
    if "archived" in data:
        if data["archived"]:
            c.output_meta = {**(c.output_meta or {}), "status_before_archive": c.status}
            c.status = "archived"
        elif c.status == "archived":
            c.status = (c.output_meta or {}).get("status_before_archive") or ("ready" if c.output_path else "candidate")
    db.session.commit()
    return ok(c.to_dict())


@bp.post("/clips/<int:cid>/duplicate")
def duplicate_clip(cid):
    c = db.session.get(Clip, cid) or _nf("Clip")
    if c.kind != "short":
        raise ApiError("Only Shorts (not enhanced exports) can be duplicated for editing.", 409)
    n = Clip(project_id=c.project_id, source_id=c.source_id, kind=c.kind, title=f"{c.title} (copy)", start=c.start,
             end=c.end, score=c.score, score_breakdown=c.score_breakdown, explanation=c.explanation, hook=c.hook,
             transcript_text=c.transcript_text, edit_spec=json.loads(json.dumps(c.edit_spec)) if c.edit_spec else None,
             edited=c.edited, thumb_path=None, status="candidate", folder=c.folder, tags=c.tags, seo=c.seo)
    db.session.add(n)
    db.session.commit()
    if c.thumb_path and os.path.exists(c.thumb_path):
        dst = storage("thumbnails") / f"clip_{n.id}.jpg"
        shutil.copy2(c.thumb_path, dst)
        n.thumb_path = str(dst)
        db.session.commit()
    return ok(n.to_dict()), 201


def _delete_clip_files(c):
    n = 0
    for p in (c.output_path, c.thumb_path, str(storage("captions") / f"clip_{c.id}.srt"),
              str(storage("captions") / f"clip_{c.id}.vtt"), str(storage("renders") / f"clip_{c.id}_preview.mp4")):
        n += int(remove_file(p))
    return n


@bp.delete("/clips/<int:cid>")
def delete_clip(cid):
    c = db.session.get(Clip, cid) or _nf("Clip")
    if Job.query.filter(Job.clip_id == cid, Job.status.in_(["processing", "validating"])).first():
        raise ApiError("This clip is being processed. Cancel the job first.", 409)
    removed = _delete_clip_files(c)
    for up in Upload.query.filter_by(clip_id=cid).all():
        if up.youtube_video_id:
            up.clip_id = None  # keep the record of what was published
        else:
            db.session.delete(up)
    title = c.title
    db.session.delete(c)
    db.session.commit()
    audit("clip.delete", title, "ok", f"{removed} file(s) removed; YouTube videos are not affected")
    return ok({"files_removed": removed})


@bp.post("/library/batch")
def library_batch():
    data = body_json()
    ids = [int(i) for i in data.get("ids") or []]
    action = data.get("action")
    if not ids:
        raise ApiError("Select at least one item.", 422)
    done = []
    for cid in ids:
        c = db.session.get(Clip, cid)
        if not c:
            continue
        if action == "archive":
            c.output_meta = {**(c.output_meta or {}), "status_before_archive": c.status}
            c.status = "archived"
        elif action == "unarchive":
            c.status = (c.output_meta or {}).get("status_before_archive") or ("ready" if c.output_path else "candidate")
        elif action == "folder":
            c.folder = (data.get("folder") or "").strip()[:120] or None
        elif action == "render":
            if c.kind == "short":
                if not c.edited and c.edit_spec:  # untouched clips follow the current default framing
                    from ..services.render import default_reframe
                    c.edit_spec = {**c.edit_spec, "reframe": default_reframe()}
                job, _ = enqueue("render_clip", {"clip_id": c.id}, project_id=c.project_id, clip_id=c.id, dedupe_key=f"render:{c.id}")
                c.status = "queued" if c.status != "ready" else c.status
                done.append(job.id)
                continue
        elif action == "delete":
            db.session.commit()
            delete_clip(cid)
            done.append(cid)
            continue
        else:
            raise ApiError("Unknown batch action.", 422)
        done.append(cid)
    db.session.commit()
    return ok({"processed": done})


@bp.get("/library/storage")
def storage_usage():
    from ..config import STORAGE_SUBDIRS
    root = Path(current_app.config.get("STORAGE_DIR") or storage("temporary").parent)
    usage = {sub: folder_size(root / sub) for sub in STORAGE_SUBDIRS}
    return ok({"folders": usage, "total": sum(usage.values()), "free": disk_free_bytes(), "path": str(root)})


@bp.post("/library/cleanup")
def cleanup():
    data = body_json()
    removed = 0
    if data.get("temporary", True):
        tmp = storage("temporary")
        for p in tmp.iterdir():
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            removed += 1
    if data.get("previews"):
        for p in storage("renders").glob("*_preview.mp4"):
            p.unlink(missing_ok=True)
            removed += 1
    if data.get("orphans"):
        known = {c.output_path for c in Clip.query.filter(Clip.output_path.isnot(None))}
        for sub in ("renders", "enhanced"):
            for p in storage(sub).glob("*.mp4"):
                if str(p) not in known and not p.name.endswith("_preview.mp4"):
                    p.unlink(missing_ok=True)
                    removed += 1
    audit("storage.cleanup", "", "ok", f"{removed} item(s)")
    return ok({"removed": removed})


# ------------------------------------------------------------------ notifications & audit
@bp.get("/notifications")
def notifications():
    items = Notification.query.order_by(Notification.id.desc()).limit(40).all()
    return ok([n.to_dict() for n in items], unread=Notification.query.filter_by(read=False).count())


@bp.post("/notifications/read")
def notifications_read():
    ids = body_json().get("ids")
    q = Notification.query.filter_by(read=False)
    if ids:
        q = q.filter(Notification.id.in_(ids))
    q.update({"read": True}, synchronize_session=False)
    db.session.commit()
    return ok(True)


@bp.get("/audit")
def audit_log():
    items = AuditEvent.query.order_by(AuditEvent.id.desc()).limit(int(request.args.get("limit", 100))).all()
    return ok([a.to_dict() for a in items])


# ------------------------------------------------------------------ settings
CRED_KEYS = ["youtube_api_key", "openai_api_key", "gemini_api_key", "anthropic_api_key", "google_client_id", "google_client_secret"]


@bp.get("/settings")
def get_settings():
    from ..services.youtube import client_config, redirect_uri
    cfg = client_config()
    return ok({"settings": all_settings(),
               "credentials": {k: {"configured": bool(secret_source(k)), "source": secret_source(k)} for k in CRED_KEYS},
               "oauth": {"configured": bool(cfg), "type": next(iter(cfg)) if cfg else None,
                         "redirect_uri": redirect_uri()}})


def _coerce(key, value):
    default = DEFAULT_SETTINGS[key]
    if isinstance(default, bool):
        return value in (True, "true", "1", 1, "on")
    if isinstance(default, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ApiError(f"Setting '{key}' must be a number.", 422)
    return str(value)[:500]


@bp.put("/settings")
def put_settings():
    data = body_json()
    changed = []
    for k, v in data.items():
        if k not in DEFAULT_SETTINGS:
            continue
        v = _coerce(k, v)
        if k == "timezone":
            from zoneinfo import ZoneInfo
            try:
                ZoneInfo(v)
            except Exception:
                raise ApiError(f"Unknown time zone '{v}'.", 422)
        if k == "max_concurrent_jobs":
            v = max(1, min(8, v))
        if k == "default_reframe":
            from ..services.render import FRAMING
            if v not in FRAMING:
                raise ApiError(f"Unknown framing '{v}'.", 422)
        if k == "export_folder" and v and not os.path.isdir(v):
            raise ApiError("Export folder does not exist on this computer.", 422)
        set_setting(k, v)
        changed.append(k)
    if "max_concurrent_jobs" in changed and runner():
        import threading
        runner().render_semaphore = threading.BoundedSemaphore(get_setting("max_concurrent_jobs"))
    audit("settings.update", ",".join(changed))
    return ok(all_settings())


@bp.put("/settings/credentials")
def put_credentials():
    data = body_json()
    changed = []
    for k in CRED_KEYS:
        if k in data:
            set_secret(k, (data[k] or "").strip())
            changed.append(k)
    audit("credentials.update", ",".join(changed))
    return ok({k: {"configured": bool(secret_source(k)), "source": secret_source(k)} for k in CRED_KEYS})


@bp.post("/settings/client-secret")
def upload_client_secret():
    f = request.files.get("file")
    if not f:
        raise ApiError("Choose your client_secret JSON file from Google Cloud Console.", 422)
    raw = f.read(200_000)
    try:
        cfg = json.loads(raw)
    except ValueError:
        raise ApiError("That file is not valid JSON.", 422)
    kind = "web" if "web" in cfg else "installed" if "installed" in cfg else None
    if not kind or not cfg[kind].get("client_id") or not cfg[kind].get("client_secret"):
        raise ApiError("This doesn't look like a Google OAuth client file (expected a 'web' or 'installed' client).", 422)
    path = current_app.config["GOOGLE_CLIENT_SECRETS_FILE"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(raw)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    audit("oauth.client_uploaded", kind)
    return ok({"configured": True, "type": kind})


@bp.delete("/settings/client-secret")
def delete_client_secret():
    path = current_app.config["GOOGLE_CLIENT_SECRETS_FILE"]
    if os.path.exists(path):
        os.remove(path)
    return ok(True)


@bp.get("/settings/diagnostics")
def diagnostics():
    from ..services import ai, media, transcription
    from ..services.youtube import client_config
    out = {"backend": {"ok": True}}
    try:
        db.session.execute(db.text("SELECT 1"))
        out["database"] = {"ok": True, "uri": current_app.config["SQLALCHEMY_DATABASE_URI"].split("///")[-1]}
    except Exception as exc:
        out["database"] = {"ok": False, "error": str(exc)}
    ff = media.tool_available(media.ffmpeg_bin()) and media.tool_available(media.ffprobe_bin())
    caps = media.caps() if ff else {}
    out["ffmpeg"] = {"ok": ff, "version": caps.get("version"), "encoders": caps.get("encoders"), "filters": caps.get("filters"),
                     "hint": None if ff else "Install FFmpeg (https://www.gyan.dev/ffmpeg/builds/) and add its bin folder to PATH."}
    r = runner()
    out["queue"] = {"ok": r is not None, "active_jobs": Job.query.filter(Job.status.in_(list(ACTIVE))).count(),
                    "render_slots": get_setting("max_concurrent_jobs"),
                    "mode": "in-process thread pool (persistent job table)"}
    free = disk_free_bytes()
    out["storage"] = {"ok": free > 5 * 1024 ** 3, "free_bytes": free, "path": str(storage("temporary").parent)}
    from ..services.analysis import face_backend
    fb = face_backend()
    out["vision"] = {"ok": fb is not None, "backend": fb,
                     "detail": {"yunet": "Face tracking: OpenCV YuNet detector", "haar": "Face tracking: OpenCV Haar cascade"}.get(
                         fb, "Face detection unavailable — reframing uses centre crop / blurred background.")}
    out["transcription"] = {"providers": transcription.available_providers(), "selected": get_setting("transcription_provider")}
    from ..services import downloader
    dl = downloader.status()
    out["downloader"] = {**dl, "ok": dl["installed"] and bool(dl["js_runtime"])}
    out["ai"] = ai.provider_status()
    out["youtube"] = {"oauth_client": bool(client_config()), "api_key": bool(secret_source("youtube_api_key")),
                      "channels": [c.to_dict() for c in Channel.query.all()]}
    return ok(out)


@bp.post("/system/restart")
def system_restart():
    """Restart ELEX on Windows by launching start_elex.bat in a new window, then exiting this process."""
    import subprocess
    import sys
    import threading
    from ..config import BASE_DIR
    bat = BASE_DIR / "start_elex.bat"
    if os.name != "nt" or not bat.exists():
        raise ApiError("Automatic restart is only available on Windows with start_elex.bat. Restart ELEX manually.", 400)
    audit("system.restart", "", "ok")
    # the new window waits a few seconds (dependency/update checks) before starting, so the port is free by then
    subprocess.Popen(["cmd", "/c", "start", "ELEX Automation", "cmd", "/c", str(bat)], cwd=str(BASE_DIR),
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return ok({"restarting": True})


@bp.post("/settings/ai-test")
def ai_test():
    from ..services import ai
    good, res = ai.test_connection()
    return ok({"ok": good, "response": res, "status": ai.provider_status()})


@bp.post("/settings/youtube-key-test")
def youtube_key_test():
    from ..services.youtube import _build
    from ..utils import get_secret
    key = get_secret("youtube_api_key")
    if not key:
        raise ApiError("No YouTube API key saved.", 400)
    res = _build("youtube", "v3", developer_key=key).videoCategories().list(part="snippet", regionCode="PK").execute()
    return ok({"ok": True, "categories": len(res.get("items", []))})


def _nf(what):
    raise ApiError(f"{what} not found.", 404, "not_found")
