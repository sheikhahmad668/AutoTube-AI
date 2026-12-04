"""YouTube APIs: OAuth connection, channels, uploads, scheduling, analytics,
comments, trending and growth."""
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from flask import Blueprint, redirect, request, session

from ..config import ALLOWED_IMAGE_EXT
from ..extensions import db
from ..jobs import enqueue
from ..models import AnalyticsSnapshot, Channel, Clip, Inspiration, Job, Upload, utcnow
from ..services import growth, intelligence, textutil
from ..services import youtube as ytsvc
from ..utils import ApiError, audit, body_json, get_setting, ok, safe_filename, storage

bp = Blueprint("youtube_api", __name__, url_prefix="/api")


def _channel(cid=None):
    cid = cid or request.args.get("channel_id")
    if cid:
        ch = db.session.get(Channel, int(cid))
        if not ch:
            raise ApiError("Channel not found.", 404)
        return ch
    return ytsvc.active_channel()


# ------------------------------------------------------------------ OAuth
@bp.get("/youtube/connect")
def connect():
    url, state, verifier = ytsvc.authorization_url()
    session["oauth_state"] = state
    session["oauth_verifier"] = verifier
    if request.args.get("redirect") == "1":
        return redirect(url)
    return ok({"url": url})


@bp.get("/youtube/callback")
def callback():
    if request.args.get("error"):
        audit("youtube.connect", "", "denied", request.args.get("error"))
        return redirect(f"/settings?yt_error={request.args.get('error')}#youtube")
    state = session.pop("oauth_state", None)
    verifier = session.pop("oauth_verifier", None)
    if not state or state != request.args.get("state"):
        return redirect("/settings?yt_error=state_mismatch#youtube")  # CSRF protection
    try:
        chans = ytsvc.finish_oauth(request.url, state, verifier)
    except ApiError as exc:
        return redirect(f"/settings?yt_error={exc.code}#youtube")
    except Exception as exc:
        audit("youtube.connect", "", "error", str(exc))
        msg = re.sub(r"[^A-Za-z0-9 _.,:'-]", "", str(exc))[:200]
        return redirect(f"/settings?yt_error=oauth_failed&detail={msg}#youtube")
    return redirect(f"/settings?yt_connected={chans[0].id}#youtube")


@bp.get("/youtube/channels")
def channels():
    return ok([c.to_dict() for c in Channel.query.order_by(Channel.is_active.desc(), Channel.id).all()])


@bp.post("/youtube/channels/<int:cid>/activate")
def activate(cid):
    ch = _channel(cid)
    Channel.query.update({"is_active": False})
    ch.is_active = True
    db.session.commit()
    audit("youtube.activate", ch.title)
    return ok(ch.to_dict())


@bp.post("/youtube/channels/<int:cid>/sync")
def sync(cid):
    ch = ytsvc.sync_channel(_channel(cid))
    return ok(ch.to_dict())


@bp.get("/youtube/channels/<int:cid>/health")
def health(cid):
    ch = _channel(cid)
    h = ytsvc.token_health(ch)
    if request.args.get("test"):
        try:
            ytsvc.sync_channel(ch)
            h["live_test"] = {"ok": True, "detail": "Google accepted the stored authorization."}
        except Exception as exc:
            h["live_test"] = {"ok": False, "detail": str(exc)}
        h["status"] = ch.status
    return ok(h)


@bp.post("/youtube/channels/<int:cid>/disconnect")
def disconnect(cid):
    ch = _channel(cid)
    revoked = ytsvc.revoke(ch)
    title = ch.title
    pending = Upload.query.filter(Upload.channel_db_id == ch.id, Upload.state.in_(["queued", "awaiting_approval"])).all()
    for up in pending:
        up.state = "cancelled"
        up.add_history("cancelled", "channel disconnected")
    Upload.query.filter_by(channel_db_id=ch.id).update({"channel_db_id": None}, synchronize_session=False)
    AnalyticsSnapshot.query.filter_by(channel_db_id=ch.id).delete()
    from ..models import WorkflowPreset
    for wp in WorkflowPreset.query.filter_by(channel_db_id=ch.id).all():
        wp.channel_db_id, wp.publish_authorized = None, False
    was_active = ch.is_active
    db.session.delete(ch)
    db.session.commit()
    if was_active:
        nxt = Channel.query.first()
        if nxt:
            nxt.is_active = True
            db.session.commit()
    audit("youtube.disconnect", title, "ok", f"token revoked at Google: {revoked}")
    return ok({"revoked": revoked, "cancelled_uploads": len(pending)})


@bp.get("/youtube/videos")
def my_videos():
    ch = _channel()
    return ok(ytsvc.my_videos(ch, min(100, int(request.args.get("limit", 30)))))


@bp.get("/youtube/categories")
def yt_categories():
    region = request.args.get("region") or get_setting("default_region") or "PK"
    try:
        cats = ytsvc.categories(region)
    except ApiError:
        cats = [{"id": i, "title": t, "assignable": True} for i, t in FALLBACK_CATEGORIES]
    return ok([c for c in cats if c.get("assignable")])


FALLBACK_CATEGORIES = [("1", "Film & Animation"), ("2", "Autos & Vehicles"), ("10", "Music"), ("15", "Pets & Animals"),
                       ("17", "Sports"), ("19", "Travel & Events"), ("20", "Gaming"), ("22", "People & Blogs"),
                       ("23", "Comedy"), ("24", "Entertainment"), ("25", "News & Politics"), ("26", "Howto & Style"),
                       ("27", "Education"), ("28", "Science & Technology"), ("29", "Nonprofits & Activism")]


# ------------------------------------------------------------------ uploads
def _parse_local(dt_str, tz_name):
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        raise ApiError(f"Unknown time zone '{tz_name}'.", 422)
    try:
        local = datetime.strptime(dt_str[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
    except (TypeError, ValueError):
        raise ApiError("Enter a valid date and time.", 422)
    # DST gaps/overlaps: round-trip check
    back = local.astimezone(timezone.utc).astimezone(tz)
    if back.replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ApiError("That local time doesn't exist in this time zone (daylight-saving change). Pick another time.", 422)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _validate_meta(d):
    title = (d.get("title") or "").strip()
    if not title:
        raise ApiError("Title is required.", 422)
    if len(title) > 100:
        raise ApiError("Title must be 100 characters or fewer.", 422)
    if "<" in title or ">" in title:
        raise ApiError("YouTube doesn't allow < or > in titles.", 422)
    desc = d.get("description") or ""
    if len(desc) > 5000 or "<" in desc or ">" in desc:
        raise ApiError("Description must be under 5000 characters and can't contain < or >.", 422)
    tags = d.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    tags = [t.strip().lstrip("#") for t in tags if t and t.strip()]
    if sum(len(t) + (2 if " " in t else 0) + 1 for t in tags) > 500:
        raise ApiError("Tags exceed YouTube's 500-character limit.", 422)
    privacy = d.get("privacy") or get_setting("default_privacy") or "private"
    if privacy not in ("public", "private", "unlisted"):
        raise ApiError("Visibility must be public, private or unlisted.", 422)
    if d.get("made_for_kids") is None:
        raise ApiError("Choose whether the video is made for kids (required by YouTube).", 422)
    return title, desc, tags, privacy


def _apply_mode(up, d):
    mode = d.get("mode") or "draft"
    tz_name = d.get("timezone") or get_setting("timezone") or "Asia/Karachi"
    up.timezone = tz_name
    now = utcnow()
    up.publish_at = up.upload_at = None
    if mode == "draft":
        up.state = "draft"
        return mode
    if not up.channel:
        raise ApiError("Choose a connected channel.", 422)
    if up.channel.status != "connected":
        raise ApiError(f"Channel '{up.channel.title}' needs to be reconnected before uploading.", 409)
    if str(d.get("confirm_channel_id")) != str(up.channel_db_id):
        raise ApiError(f"Please confirm that you want to publish to '{up.channel.title}'.", 422, "confirm_channel")
    if not up.clip or not up.clip.output_path or not os.path.exists(up.clip.output_path):
        raise ApiError("Render this Short before uploading it.", 409)
    if mode == "now":
        if up.privacy == "public" and not d.get("confirm_public"):
            raise ApiError("Confirm that this video should be public immediately.", 422, "confirm_public")
        up.state = "queued"
    elif mode == "schedule":
        when = _parse_local(d.get("datetime"), tz_name)
        if when < now + timedelta(minutes=15):
            raise ApiError("Scheduled publish time must be at least 15 minutes in the future.", 422)
        if when > now + timedelta(days=365):
            raise ApiError("Scheduled time must be within a year.", 422)
        up.publish_at = when
        up.privacy = "private"  # required by YouTube for publishAt
        up.state = "queued"
    elif mode == "queue":
        when = _parse_local(d.get("datetime"), tz_name)
        if when < now + timedelta(minutes=1):
            raise ApiError("Queued upload time must be in the future.", 422)
        up.upload_at = when
        up.state = "queued"
    else:
        raise ApiError("Unknown publishing mode.", 422)
    return mode


@bp.get("/uploads")
def list_uploads():
    q = Upload.query
    if request.args.get("state"):
        q = q.filter(Upload.state.in_(request.args["state"].split(",")))
    items = q.order_by(Upload.id.desc()).limit(200).all()
    jobs = {j.upload_id: j.to_dict() for j in Job.query.filter(Job.upload_id.in_([u.id for u in items]),
                                                                  Job.status.in_(["queued", "processing"])).all()} if items else {}
    return ok([{**u.to_dict(), "active_job": jobs.get(u.id)} for u in items])


@bp.post("/uploads/thumbnail")
def upload_thumb():
    f = request.files.get("file")
    if not f:
        raise ApiError("Choose an image.", 422)
    ext = Path(f.filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXT:
        raise ApiError("Thumbnail must be JPG or PNG.", 415)
    data = f.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ApiError("YouTube thumbnails must be under 2 MB.", 413)
    name = f"thumb_{int(datetime.now().timestamp())}_{safe_filename(Path(f.filename).stem)}{ext}"
    (storage("uploads_thumbs") / name).write_bytes(data)
    return ok({"token": name})


@bp.post("/uploads")
def create_upload():
    d = body_json()
    clip = db.session.get(Clip, int(d.get("clip_id") or 0))
    if not clip:
        raise ApiError("Choose a Short to upload.", 422)
    title, desc, tags, privacy = _validate_meta(d)
    ch = db.session.get(Channel, int(d["channel_id"])) if d.get("channel_id") else None
    if d.get("mode", "draft") != "draft" and not ch:
        raise ApiError("Choose a connected channel.", 422)
    if ch and not d.get("force"):
        dup = Upload.query.filter(Upload.clip_id == clip.id, Upload.channel_db_id == ch.id,
                                  Upload.state.in_(["queued", "uploading", "processing", "uploaded", "scheduled", "published"])).first()
        if dup:
            raise ApiError(f"This Short was already sent to '{ch.title}' (upload #{dup.id}, {dup.state}). "
                           "Tick 'upload again anyway' to override.", 409, "duplicate_upload")
    up = Upload(clip_id=clip.id, channel_db_id=ch.id if ch else None, title=title, description=desc, tags=tags,
                category_id=str(d.get("category_id") or get_setting("default_category") or "22"), privacy=privacy,
                made_for_kids=bool(d.get("made_for_kids")), language=d.get("language") or None,
                thumbnail_mode=d.get("thumbnail_mode") or "none")
    if up.thumbnail_mode == "custom":
        tok = safe_filename(d.get("thumbnail_token") or "")
        p = storage("uploads_thumbs") / tok
        if not tok or not p.exists():
            raise ApiError("Upload a custom thumbnail image first.", 422)
        up.thumbnail_path = str(p)
    db.session.add(up)
    db.session.flush()
    up.channel = ch
    up.clip = clip
    mode = _apply_mode(up, d)
    up.add_history("created", mode)
    db.session.commit()
    job = None
    if up.state == "queued" and not up.upload_at:
        job, _ = enqueue("upload", {"upload_id": up.id}, clip_id=clip.id, upload_id=up.id, dedupe_key=f"upload:{up.id}")
    audit("upload.create", title, "ok", f"mode={mode} channel={ch.title if ch else '-'}")
    return ok({"upload": up.to_dict(), "job": job.to_dict() if job else None}), 201


@bp.get("/uploads/<int:uid>")
def get_upload(uid):
    up = db.session.get(Upload, uid) or _nf()
    return ok(up.to_dict())


@bp.patch("/uploads/<int:uid>")
def edit_upload(uid):
    up = db.session.get(Upload, uid) or _nf()
    if up.state not in ("draft", "awaiting_approval", "failed", "cancelled"):
        raise ApiError("Only drafts, failed or cancelled uploads can be edited here. Edit published videos in YouTube Studio.", 409)
    d = body_json()
    title, desc, tags, privacy = _validate_meta({**up.to_dict(), **d})
    up.title, up.description, up.tags, up.privacy = title, desc, tags, privacy
    for k in ("category_id", "language"):
        if k in d:
            setattr(up, k, d[k] or None)
    if "made_for_kids" in d:
        up.made_for_kids = bool(d["made_for_kids"])
    if d.get("channel_id"):
        up.channel_db_id = int(d["channel_id"])
    up.add_history("edited", "")
    db.session.commit()
    return ok(up.to_dict())


@bp.post("/uploads/<int:uid>/start")
def start_upload(uid):
    up = db.session.get(Upload, uid) or _nf()
    if up.state not in ("draft", "awaiting_approval", "failed", "cancelled"):
        raise ApiError(f"Upload is already {up.state}.", 409)
    d = body_json()
    if d.get("channel_id"):
        up.channel_db_id = int(d["channel_id"])
        up.channel = db.session.get(Channel, up.channel_db_id)
    if up.youtube_video_id:
        raise ApiError("This upload already reached YouTube. Use Verify instead of uploading again.", 409)
    mode = _apply_mode(up, d)
    up.add_history("start", mode)
    up.error = None
    db.session.commit()
    job = None
    if up.state == "queued" and not up.upload_at:
        job, _ = enqueue("upload", {"upload_id": up.id}, clip_id=up.clip_id, upload_id=up.id, dedupe_key=f"upload:{up.id}")
    return ok({"upload": up.to_dict(), "job": job.to_dict() if job else None})


@bp.post("/uploads/<int:uid>/cancel")
def cancel_upload(uid):
    up = db.session.get(Upload, uid) or _nf()
    if up.state not in ("queued", "draft", "awaiting_approval", "uploading"):
        raise ApiError("Only pending uploads can be cancelled. Scheduled YouTube videos can be rescheduled or edited in YouTube Studio.", 409)
    from ..jobs import cancel
    for j in Job.query.filter(Job.upload_id == uid, Job.status.in_(["queued", "processing"])).all():
        cancel(j)
    up.state = "cancelled"
    up.add_history("cancelled", "by user")
    db.session.commit()
    audit("upload.cancel", up.title)
    return ok(up.to_dict())


@bp.post("/uploads/<int:uid>/verify")
def verify(uid):
    up = db.session.get(Upload, uid) or _nf()
    if not up.youtube_video_id:
        raise ApiError("This upload hasn't reached YouTube yet.", 409)
    return ok(ytsvc.verify_upload(up).to_dict())


@bp.post("/uploads/<int:uid>/reschedule")
def reschedule(uid):
    up = db.session.get(Upload, uid) or _nf()
    d = body_json()
    when = _parse_local(d.get("datetime"), d.get("timezone") or up.timezone or get_setting("timezone"))
    if when < utcnow() + timedelta(minutes=15):
        raise ApiError("New time must be at least 15 minutes in the future.", 422)
    if up.state == "queued" and up.upload_at:
        up.upload_at = when
        up.add_history("rescheduled_queue", when.isoformat() + "Z")
        db.session.commit()
    elif up.state == "queued" and up.publish_at and not up.youtube_video_id:
        up.publish_at = when
        up.add_history("rescheduled", when.isoformat() + "Z")
        db.session.commit()
    elif up.youtube_video_id and up.state == "scheduled":
        ytsvc.reschedule(up, when)
    else:
        raise ApiError("Only queued or scheduled (not yet published) uploads can be rescheduled.", 409)
    audit("upload.reschedule", up.title, "ok", when.isoformat())
    return ok(up.to_dict())


@bp.delete("/uploads/<int:uid>")
def delete_upload(uid):
    up = db.session.get(Upload, uid) or _nf()
    if up.youtube_video_id:
        raise ApiError("This record is linked to a YouTube video and is kept for history.", 409)
    if up.state in ("uploading", "queued"):
        raise ApiError("Cancel this upload first.", 409)
    db.session.delete(up)
    db.session.commit()
    return ok(True)


# ------------------------------------------------------------------ schedules
@bp.get("/schedules")
def schedules():
    start = request.args.get("start")
    end = request.args.get("end")
    q = Upload.query.filter((Upload.publish_at.isnot(None)) | (Upload.upload_at.isnot(None)))
    if start and end:
        s = datetime.fromisoformat(start)
        e = datetime.fromisoformat(end)
        q = q.filter(((Upload.publish_at >= s) & (Upload.publish_at < e)) | ((Upload.upload_at >= s) & (Upload.upload_at < e)))
    return ok([u.to_dict() for u in q.order_by(Upload.publish_at.asc()).all()])


@bp.get("/schedules/best-time")
def best_time():
    ch = _channel()
    tz = request.args.get("timezone") or get_setting("timezone") or "Asia/Karachi"
    return ok(ytsvc.best_time(ch, tz))


# ------------------------------------------------------------------ analytics
def _range():
    if request.args.get("start") and request.args.get("end"):
        s, e = date.fromisoformat(request.args["start"]), date.fromisoformat(request.args["end"])
        if e < s or (e - s).days > 730:
            raise ApiError("Invalid date range.", 422)
        return s.isoformat(), e.isoformat()
    days = int(request.args.get("days", 28))
    e = date.today()
    return (e - timedelta(days=days)).isoformat(), e.isoformat()


@bp.get("/analytics/overview")
def analytics_overview():
    ch = _channel()
    s, e = _range()
    data = ytsvc.analytics_overview(ch, s, e, force=request.args.get("refresh") == "1")
    data["channel"] = ch.to_dict()
    return ok(data)


@bp.get("/analytics/compare")
def analytics_compare():
    ch = _channel()
    s, e = _range()
    ups = Upload.query.filter(Upload.channel_db_id == ch.id, Upload.youtube_video_id.isnot(None)).all()
    if not ups:
        return ok({"rows": [], "note": "No Shorts uploaded through ELEX on this channel yet."})
    rep = ytsvc.video_analytics(ch, [u.youtube_video_id for u in ups], s, e)
    by_id = {r["video"]: r for r in rep.get("rows", [])} if rep.get("available") else {}
    rows = []
    for u in ups:
        clip = u.clip
        spec = (clip.edit_spec or {}) if clip else {}
        m = by_id.get(u.youtube_video_id, {})
        pub = u.publish_at or (u.created_at if u.created_at else None)
        views = m.get("views")
        rows.append({"title": u.title, "video_id": u.youtube_video_id, "url": f"https://youtu.be/{u.youtube_video_id}",
                     "preset": spec.get("preset"), "caption_style": (spec.get("captions") or {}).get("style"),
                     "duration": clip.duration if clip else None,
                     "topic": (textutil.keywords(clip.transcript_text or u.title, top=2) or [None])[0] if clip else None,
                     "publish_hour_utc": pub.hour if pub else None, "views": views, "likes": m.get("likes"),
                     "comments": m.get("comments"), "watch_minutes": m.get("estimatedMinutesWatched"),
                     "avg_view_pct": m.get("averageViewPercentage"), "subs_gained": m.get("subscribersGained"),
                     "engagement_rate": round(100 * ((m.get("likes") or 0) + (m.get("comments") or 0)) / views, 2) if views else None,
                     "data": "available" if m else "unavailable (no views yet or still delayed)"})
    return ok({"rows": rows, "available": rep.get("available", False), "reason": rep.get("reason"), "range": [s, e]})


@bp.get("/growth/recommendations")
def growth_recs():
    ch = _channel()
    snap = AnalyticsSnapshot.query.filter_by(channel_db_id=ch.id, kind="growth").order_by(AnalyticsSnapshot.id.desc()).first()
    if snap and request.args.get("refresh") != "1" and snap.fetched_at > utcnow() - timedelta(hours=6):
        return ok({**snap.data, "fetched_at": snap.fetched_at.isoformat() + "Z", "from_cache": True})
    ov = AnalyticsSnapshot.query.filter_by(channel_db_id=ch.id, kind="overview").order_by(AnalyticsSnapshot.id.desc()).first()
    data = growth.analyze(ch, ov.data if ov else None)
    db.session.add(AnalyticsSnapshot(channel_db_id=ch.id, kind="growth", params_key="latest", data=data))
    db.session.commit()
    return ok({**data, "fetched_at": utcnow().isoformat() + "Z", "from_cache": False})


# ------------------------------------------------------------------ comments
@bp.get("/comments")
def list_comments():
    ch = _channel()
    mod = request.args.get("moderation") or "published"
    if mod not in ("published", "heldForReview", "likelySpam"):
        raise ApiError("Unknown moderation filter.", 422)
    return ok(ytsvc.comment_threads(ch, request.args.get("video_id") or None, mod, request.args.get("q") or None,
                                    request.args.get("page_token") or None))


@bp.post("/comments/reply")
def reply():
    ch = _channel()
    d = body_json()
    text = (d.get("text") or "").strip()
    if not text or len(text) > 10000:
        raise ApiError("Reply text is required (max 10,000 characters).", 422)
    res = ytsvc.reply_comment(ch, d["parent_id"], text)
    audit("comment.reply", d["parent_id"], "ok", text[:200])
    return ok({"id": res.get("id")})


@bp.post("/comments/moderate")
def moderate():
    ch = _channel()
    d = body_json()
    status = d.get("status")
    if status not in ("published", "heldForReview", "rejected"):
        raise ApiError("Status must be published, heldForReview or rejected.", 422)
    ytsvc.moderate_comment(ch, d["comment_id"], status, bool(d.get("ban_author")))
    audit("comment.moderate", d["comment_id"], "ok", status)
    return ok(True)


@bp.delete("/comments/<cid>")
def delete_comment(cid):
    ch = _channel()
    ytsvc.delete_comment(ch, cid)
    audit("comment.delete", cid)
    return ok(True)


@bp.post("/comments/suggest")
def suggest_reply():
    d = body_json()
    ch = ytsvc.active_channel(required=False)
    return ok(intelligence.reply_suggestions(d.get("text", ""), d.get("video_title", ""), ch.title if ch else ""))


# ------------------------------------------------------------------ trending
@bp.get("/trending/regions")
def regions():
    return ok([{"code": k, "name": v} for k, v in ytsvc.REGIONS.items()])


def _region():
    r = (request.args.get("region") or get_setting("default_region") or "PK").upper()
    if r not in ytsvc.REGIONS:
        raise ApiError("Unsupported region.", 422)
    return r


@bp.get("/trending/categories")
def trending_categories():
    return ok(ytsvc.categories(_region()))


@bp.get("/trending")
def trending():
    cat = request.args.get("category") or None
    if cat and not cat.isdigit():
        raise ApiError("Invalid category.", 422)
    res = _local_filter(ytsvc.most_popular(_region(), cat, request.args.get("page_token") or None))
    owned = {c.channel_id for c in Channel.query.all()}
    for v in res["items"]:
        v["owned"] = v.get("channel_id") in owned
    return ok(res)


@bp.get("/trending/search")
def trending_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        raise ApiError("Enter a topic or keyword to search.", 422)
    order = request.args.get("order", "viewCount")
    if order not in ("viewCount", "date", "relevance", "rating"):
        raise ApiError("Invalid sort order.", 422)
    days = request.args.get("days")
    res = ytsvc.search_topic(q[:100], _region(), order, int(days) if days and days.isdigit() else None,
                             request.args.get("duration") or None, request.args.get("page_token") or None,
                             request.args.get("category") or None, creative_commons=request.args.get("cc") == "1")
    res = _local_filter(res)
    owned = {c.channel_id for c in Channel.query.all()}
    for v in res["items"]:
        v["owned"] = v.get("channel_id") in owned
    return ok(res)


def _local_filter(res):
    """Filters the API cannot do; applied locally on returned data and labelled as such."""
    items = res["items"]
    now = datetime.now(timezone.utc)
    for v in items:
        try:
            pub = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
            age = max(1 / 24, (now - pub).total_seconds() / 86400)
            v["age_days"] = round(age, 1)
            v["views_per_day"] = round(v["views"] / age) if v.get("views") is not None else None
            v["growth_estimate_label"] = "ELEX estimate: average views/day since publishing"
        except Exception:
            pass
    if request.args.get("shorts_only") == "1":
        items = [v for v in items if v.get("duration") and v["duration"] <= 180]
    mx = request.args.get("max_duration")
    if mx and mx.isdigit():
        items = [v for v in items if v.get("duration") and v["duration"] <= int(mx)]
    res = {**res, "items": items}
    if request.args.get("shorts_only") == "1" or mx:
        res["local_filters"] = "Duration filter applied by ELEX on the returned page (not an official API filter)."
    return res


@bp.post("/trending/analyze")
def analyze_public():
    v = body_json().get("video") or {}
    title = v.get("title") or ""
    tags = v.get("tags") or []
    views, likes, comments = v.get("views") or 0, v.get("likes") or 0, v.get("comments") or 0
    kws = textutil.keywords(title + " " + " ".join(tags) + " " + (v.get("description") or ""), top=10)
    hs, reasons = textutil.hook_score(title)
    return ok({"title_length": len(title), "title_hook_score": hs, "title_signals": reasons, "tag_count": len(tags),
               "keywords": kws, "like_rate": round(100 * likes / views, 2) if views else None,
               "comment_rate": round(100 * comments / views, 3) if views else None,
               "views_per_day": v.get("views_per_day"), "duration": v.get("duration"),
               "is_short_length": (v.get("duration") or 999) <= 180,
               "note": "Computed from public metadata only. Use it for inspiration — don't copy or reupload others' content."})


@bp.get("/inspiration")
def list_inspiration():
    return ok([i.to_dict() for i in Inspiration.query.order_by(Inspiration.id.desc()).all()])


@bp.post("/inspiration")
def save_inspiration():
    v = body_json().get("video") or {}
    if not v.get("id"):
        raise ApiError("Missing video.", 422)
    item = Inspiration.query.filter_by(video_id=v["id"]).first()
    if item:
        return ok(item.to_dict())
    item = Inspiration(video_id=v["id"], title=v.get("title"), channel_title=v.get("channel_title"),
                       thumbnail=v.get("thumbnail"), data={k: v.get(k) for k in ("views", "likes", "comments", "duration", "published_at", "tags")},
                       note=body_json().get("note"))
    db.session.add(item)
    db.session.commit()
    return ok(item.to_dict()), 201


@bp.delete("/inspiration/<int:iid>")
def delete_inspiration(iid):
    item = db.session.get(Inspiration, iid) or _nf()
    db.session.delete(item)
    db.session.commit()
    return ok(True)


def _nf():
    raise ApiError("Not found.", 404, "not_found")
