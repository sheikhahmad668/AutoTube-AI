"""HTML pages and protected media streaming."""
import os

from flask import Blueprint, abort, render_template, request, send_file

from ..extensions import db
from ..models import Clip, SourceVideo
from ..utils import inside_storage, storage

bp = Blueprint("pages", __name__)

NAV = [
    ("dashboard", "/", "Dashboard", "layout-dashboard"),
    ("new", "/new", "New Project", "folder-plus"),
    ("shorts", "/shorts", "AI Shorts Creator", "scissors"),
    ("editor", "/editor", "AI Master Editing Studio", "clapperboard"),
    ("enhance", "/enhance", "AI Video Enhancement", "sparkles"),
    ("seo", "/seo", "AI SEO Studio", "search-check"),
    ("trending", "/trending", "YouTube Trending Explorer", "trending-up"),
    ("library", "/library", "Shorts Library", "library"),
    ("publish", "/publish", "Upload & Publish", "upload-cloud"),
    ("scheduler", "/scheduler", "Smart Scheduler", "calendar-clock"),
    ("analytics", "/analytics", "YouTube Analytics", "bar-chart-3"),
    ("growth", "/growth", "AI Growth Intelligence", "lightbulb"),
    ("comments", "/comments", "Comment Manager", "message-square"),
    ("automation", "/automation", "Automation Workflows", "workflow"),
    ("jobs", "/jobs", "Activity & Job History", "activity"),
    ("settings", "/settings", "Settings", "settings"),
]
TITLES = {k: t for k, _, t, _ in NAV}


def page(key, **ctx):
    return render_template(f"{key}.html", page=key, nav=NAV, page_title=TITLES[key], ctx=ctx)


@bp.get("/")
def dashboard():
    return page("dashboard")


@bp.get("/new")
def new_project():
    return page("new")


@bp.get("/shorts")
def shorts():
    return page("shorts")


@bp.get("/editor")
@bp.get("/editor/<int:clip_id>")
def editor(clip_id=None):
    return page("editor", clip_id=clip_id)


@bp.get("/enhance")
def enhance():
    return page("enhance")


@bp.get("/seo")
def seo():
    return page("seo")


@bp.get("/trending")
def trending():
    return page("trending")


@bp.get("/library")
def library():
    return page("library")


@bp.get("/publish")
def publish():
    return page("publish")


@bp.get("/scheduler")
def scheduler():
    return page("scheduler")


@bp.get("/analytics")
def analytics():
    return page("analytics")


@bp.get("/growth")
def growth():
    return page("growth")


@bp.get("/comments")
def comments():
    return page("comments")


@bp.get("/automation")
def automation():
    return page("automation")


@bp.get("/jobs")
def jobs():
    return page("jobs")


@bp.get("/settings")
def settings():
    return page("settings")


# ------------------------------------------------------------------ media
def _send(path, mimetype=None, download_name=None):
    if not path or not inside_storage(path) or not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype=mimetype, conditional=True, as_attachment=bool(download_name),
                     download_name=download_name, max_age=0)


@bp.get("/media/source/<int:sid>/<kind>")
def source_media(sid, kind):
    src = db.session.get(SourceVideo, sid) or abort(404)
    path = {"thumb": src.thumb_path, "proxy": src.proxy_path, "original": src.path,
            "waveform": src.waveform_path}.get(kind)
    mime = {"thumb": "image/jpeg", "waveform": "image/png"}.get(kind, "video/mp4")
    return _send(path, mime)


@bp.get("/media/clip/<int:cid>/<kind>")
def clip_media(cid, kind):
    clip = db.session.get(Clip, cid) or abort(404)
    if kind == "video":
        name = None
        if request.args.get("download"):
            from ..utils import safe_filename
            name = safe_filename(clip.title or f"short_{clip.id}") + ".mp4"
        return _send(clip.output_path, "video/mp4", name)
    if kind == "thumb":
        return _send(clip.thumb_path, "image/jpeg")
    if kind == "preview":
        return _send(str(storage("renders") / f"clip_{clip.id}_preview.mp4"), "video/mp4")
    if kind in ("srt", "vtt"):
        from ..utils import safe_filename
        return _send(str(storage("captions") / f"clip_{clip.id}.{kind}"), "text/plain",
                     safe_filename(clip.title or f"short_{clip.id}") + f".{kind}")
    abort(404)
