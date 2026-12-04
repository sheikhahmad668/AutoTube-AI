"""AI SEO Studio and Automation Workflow APIs."""
from flask import Blueprint, request

from ..extensions import db
from ..jobs import enqueue
from ..models import Channel, Clip, Job, Project, Upload, WorkflowPreset, utcnow
from ..services import captions as cap
from ..services import intelligence, render
from ..utils import ApiError, audit, body_json, get_setting, ok

bp = Blueprint("ai_api", __name__, url_prefix="/api")


# ------------------------------------------------------------------ SEO
@bp.post("/seo/generate")
def seo_generate():
    d = body_json()
    clip = db.session.get(Clip, int(d["clip_id"])) if d.get("clip_id") else None
    if clip:
        ctx = intelligence.clip_context(clip)
        text, title, dur = ctx["text"], ctx["project"], clip.duration
    else:
        text, title, dur = d.get("text", ""), d.get("topic", ""), d.get("duration")
    if not (text or title):
        raise ApiError("Select a Short with a transcript, or paste a description of the video.", 422)
    lang = d.get("language") or get_setting("default_meta_language") or "en"
    res = intelligence.seo_generate(text, title, lang, dur, d.get("branding", ""), d.get("links", ""),
                                    d.get("original_url", ""), d.get("styles"), d.get("is_short", True))
    if res["titles"]:
        res["review"] = intelligence.seo_review(res["titles"][0]["text"], res["description"], res["tags"],
                                                res["hashtags"], text or title, clip.id if clip else None)
    if clip:
        res["description"] = intelligence.with_attribution(res.get("description", ""), clip)
        clip.seo = {**(clip.seo or {}), **res, "generated_at": utcnow().isoformat() + "Z", "language": lang}
        db.session.commit()
    return ok(res)


@bp.post("/seo/analyze")
def seo_analyze():
    d = body_json()
    clip = db.session.get(Clip, int(d["clip_id"])) if d.get("clip_id") else None
    src_text = intelligence.clip_context(clip)["text"] if clip else d.get("text", "")
    tags = d.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return ok(intelligence.seo_review(d.get("title", ""), d.get("description", ""), tags, d.get("hashtags"), src_text,
                                      clip.id if clip else None))


@bp.post("/seo/save")
def seo_save():
    d = body_json()
    clip = db.session.get(Clip, int(d.get("clip_id") or 0))
    if not clip:
        raise ApiError("Select a Short to save metadata to.", 422)
    tags = d.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    sel = {"title": (d.get("title") or "")[:100],
           "description": intelligence.with_attribution((d.get("description") or "")[:4800], clip), "tags": tags}
    review = intelligence.seo_review(sel["title"], sel["description"], tags, None, intelligence.clip_context(clip)["text"], clip.id)
    clip.seo = {**(clip.seo or {}), "selected": sel, "review": review}
    clip.viral = intelligence.viral_score(clip)
    db.session.commit()
    return ok({"seo": clip.seo, "viral": clip.viral})


# ------------------------------------------------------------------ workflows
def _validate_cfg(cfg):
    out = {
        "clip_count": max(1, min(20, int(cfg.get("clip_count") or get_setting("default_clip_count") or 3))),
        "clip_length": max(10, min(180, float(cfg.get("clip_length") or get_setting("default_clip_duration") or 45))),
        "edit_preset": cfg.get("edit_preset") or get_setting("default_edit_preset"),
        "caption_style": cfg.get("caption_style") or get_setting("default_caption_style"),
        "captions": bool(cfg.get("captions", True)),
        "quality": cfg.get("quality") or "balanced",
        "enhance": bool(cfg.get("enhance")),
        "language": cfg.get("language") or "auto",
        "category": str(cfg.get("category") or get_setting("default_category") or "22"),
        "made_for_kids": bool(cfg.get("made_for_kids")),
        "branding": (cfg.get("branding") or "")[:500], "links": (cfg.get("links") or "")[:1000],
        "failure_behavior": cfg.get("failure_behavior") if cfg.get("failure_behavior") in ("skip", "stop") else "skip",
        "schedule": {"mode": (cfg.get("schedule") or {}).get("mode") or "none",
                     "times": (cfg.get("schedule") or {}).get("times") or ["18:00"],
                     "every_days": int((cfg.get("schedule") or {}).get("every_days") or 1),
                     "start_date": (cfg.get("schedule") or {}).get("start_date") or None,
                     "privacy": (cfg.get("schedule") or {}).get("privacy") or "private",
                     "timezone": (cfg.get("schedule") or {}).get("timezone") or get_setting("timezone")},
    }
    if out["edit_preset"] not in render.EDIT_PRESETS:
        raise ApiError("Unknown editing preset.", 422)
    if out["caption_style"] not in cap.CAPTION_STYLES:
        raise ApiError("Unknown caption style.", 422)
    if out["quality"] not in render.QUALITY:
        raise ApiError("Unknown export quality.", 422)
    import re
    for t in out["schedule"]["times"]:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise ApiError(f"Invalid time '{t}' — use HH:MM.", 422)
    if out["schedule"]["privacy"] not in ("private", "unlisted", "public"):
        raise ApiError("Invalid privacy.", 422)
    return out


@bp.get("/workflows")
def list_workflows():
    presets = [p.to_dict() for p in WorkflowPreset.query.order_by(WorkflowPreset.id).all()]
    runs = [j.to_dict() for j in Job.query.filter_by(type="workflow").order_by(Job.id.desc()).limit(25)]
    return ok({"presets": presets, "runs": runs})


def _apply_preset_body(p, d):
    p.name = (d.get("name") or p.name or "Workflow").strip()[:120]
    p.config = _validate_cfg(d.get("config") or {})
    p.enabled = bool(d.get("enabled"))
    p.run_on_import = bool(d.get("run_on_import"))
    p.approval_required = bool(d.get("approval_required", True))
    ch_id = d.get("channel_db_id")
    p.channel_db_id = int(ch_id) if ch_id else None
    want_publish = bool(d.get("publish_authorized"))
    if want_publish:
        if not p.channel_db_id:
            raise ApiError("Choose the destination channel before authorizing publishing.", 422)
        ch = db.session.get(Channel, p.channel_db_id)
        if str(d.get("confirm_channel_name", "")).strip() != (ch.title or "").strip():
            raise ApiError(f"To authorize automatic publishing, type the channel name exactly: {ch.title}", 422, "confirm_channel")
        if not p.approval_required and not get_setting("allow_auto_publish"):
            raise ApiError("Publishing without approval is disabled. Enable 'Allow automatic publishing' in Settings > Automation first.", 403)
    p.publish_authorized = want_publish


@bp.post("/workflows")
def create_workflow():
    p = WorkflowPreset()
    _apply_preset_body(p, body_json())
    db.session.add(p)
    db.session.commit()
    audit("workflow.create", p.name, "ok", f"publish_authorized={p.publish_authorized} approval={p.approval_required}")
    return ok(p.to_dict()), 201


@bp.put("/workflows/<int:wid>")
def update_workflow(wid):
    p = db.session.get(WorkflowPreset, wid) or _nf()
    _apply_preset_body(p, body_json())
    db.session.commit()
    audit("workflow.update", p.name, "ok", f"enabled={p.enabled} publish_authorized={p.publish_authorized}")
    return ok(p.to_dict())


@bp.delete("/workflows/<int:wid>")
def delete_workflow(wid):
    p = db.session.get(WorkflowPreset, wid) or _nf()
    db.session.delete(p)
    db.session.commit()
    return ok(True)


@bp.post("/workflows/<int:wid>/run")
def run_workflow(wid):
    p = db.session.get(WorkflowPreset, wid) or _nf()
    d = body_json()
    proj = db.session.get(Project, int(d.get("project_id") or 0))
    if not proj:
        raise ApiError("Choose a project to run this workflow on.", 422)
    job, created = enqueue("workflow", {"preset_id": p.id, "project_id": proj.id, "reanalyze": bool(d.get("reanalyze"))},
                           project_id=proj.id, dedupe_key=f"workflow:{p.id}:{proj.id}")
    if not created:
        raise ApiError(f"This workflow is already running on '{proj.name}' (job #{job.id}).", 409)
    audit("workflow.run", p.name, "ok", proj.name)
    return ok(job.to_dict())


@bp.post("/workflows/jobs/<int:jid>/approve")
def approve(jid):
    from ..tasks import queue_workflow_uploads
    job = db.session.get(Job, jid) or _nf()
    if job.status != "waiting_approval":
        raise ApiError("This workflow run is not waiting for approval.", 409)
    preset = db.session.get(WorkflowPreset, (job.params or {}).get("preset_id"))
    ids = body_json().get("upload_ids") or (job.result or {}).get("uploads") or []
    rejected = [u for u in (job.result or {}).get("uploads", []) if u not in ids]
    for uid in rejected:
        up = db.session.get(Upload, uid)
        if up and up.state == "awaiting_approval":
            up.state = "draft"
            up.add_history("not_approved", "left as draft")
    db.session.commit()
    started = queue_workflow_uploads(preset, ids) if preset else []
    job.status, job.finished_at = "completed", utcnow()
    job.message = f"Approved {len(ids)} Short(s); {len(started)} upload job(s) started" if started else \
        f"Approved {len(ids)} Short(s); saved as drafts (workflow not authorized to publish)"
    job.result = {**(job.result or {}), "approved": ids, "upload_jobs": started}
    db.session.commit()
    audit("workflow.approve", preset.name if preset else jid, "ok", f"{len(ids)} approved")
    return ok(job.to_dict())


@bp.post("/workflows/jobs/<int:jid>/reject")
def reject(jid):
    job = db.session.get(Job, jid) or _nf()
    if job.status != "waiting_approval":
        raise ApiError("This workflow run is not waiting for approval.", 409)
    for uid in (job.result or {}).get("uploads", []):
        up = db.session.get(Upload, uid)
        if up and up.state == "awaiting_approval":
            up.state = "draft"
            up.add_history("rejected", "workflow run rejected; kept as draft")
    job.status, job.finished_at, job.message = "cancelled", utcnow(), "Rejected — Shorts kept as drafts"
    db.session.commit()
    return ok(job.to_dict())


def _nf():
    raise ApiError("Not found.", 404, "not_found")
