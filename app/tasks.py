"""Background job handlers. Each returns a JSON-serialisable result or raises
with a human-readable explanation."""
import os
import shutil
import threading
from datetime import datetime, timedelta, timezone

from .extensions import db
from .jobs import JobCancelled, JobFailed, WaitingApproval, enqueue, handler
from .models import Clip, Project, SourceVideo, Upload, WorkflowPreset, utcnow
from .services import analysis as an
from .services import intelligence, media, render
from .services import transcription as tr
from .utils import audit, disk_free_bytes, get_setting, notify, storage


# ------------------------------------------------------------------ import
@handler("import")
def import_job(ctx, p):
    src = db.session.get(SourceVideo, p["source_id"])
    result = finish_import(ctx, src, (0, 100))
    result["next_job"] = start_after_import(ctx, src.project, p.get("after"), p.get("auto") or {})
    return result


def finish_import(ctx, src, pct=(0, 100)):
    """Validate with FFprobe, create thumbnail, waveform and preview proxy."""
    lo, hi = pct

    def P(x):
        return lo + (hi - lo) * x / 100
    project = src.project
    ctx.status("validating", "Inspecting media with FFprobe")
    media.require_ffmpeg()
    info = media.summarize_probe(media.probe(src.path))
    errors, warnings = media.validate(info, info["size"] or os.path.getsize(src.path), disk_free_bytes())
    for w in warnings:
        ctx.log("Warning: " + w)
    if errors:
        project.status = "failed"
        db.session.commit()
        raise JobFailed("Import validation failed: " + " ".join(errors))
    for k in ("duration", "width", "height", "fps", "vcodec", "acodec", "audio_tracks", "container"):
        setattr(src, k, info[k])
    src.size = info["size"] or os.path.getsize(src.path)
    src.meta = {**(src.meta or {}), **info, "warnings": warnings}
    db.session.commit()
    ctx.status("processing", "Creating thumbnail")
    thumb = str(storage("thumbnails") / f"source_{src.id}.jpg")
    media.extract_frame(src.path, min(src.duration * 0.1, 30), thumb, 640)
    src.thumb_path = thumb
    ctx.progress(P(8), "Generating waveform", force=True)
    if src.acodec:
        try:
            wf = str(storage("thumbnails") / f"source_{src.id}_wave.png")
            media.make_waveform(src.path, wf)
            src.waveform_path = wf
        except JobFailed as exc:
            ctx.log(f"Waveform skipped: {exc}")
    db.session.commit()
    ctx.check()
    needs_proxy = not (src.vcodec == "h264" and (src.height or 0) <= 720 and "mp4" in (src.container or ""))
    if needs_proxy:
        proxy = str(storage("proxies") / f"source_{src.id}.mp4")
        with ctx.heavy_slot():
            media.make_proxy(src.path, proxy, src.duration, ctx, (P(10), P(98)))
        src.proxy_path = proxy
    else:
        src.proxy_path = src.path
        ctx.log("Source is already web-friendly; using it directly for previews.")
    project.status = "ready"
    db.session.commit()
    ctx.progress(P(100), f"Imported {src.width}x{src.height}, {src.duration:,.1f}s", force=True)
    audit("import", project.name, "ok", f"{src.original_name} {src.width}x{src.height} {src.duration:.1f}s")
    for preset in WorkflowPreset.query.filter_by(enabled=True, run_on_import=True).all():
        job, _ = enqueue("workflow", {"preset_id": preset.id, "project_id": project.id}, project_id=project.id,
                         dedupe_key=f"workflow:{preset.id}:{project.id}")
        ctx.log(f"Started automation workflow '{preset.name}' (job #{job.id})")
    return {"source": src.to_dict(), "warnings": warnings}


def start_after_import(ctx, project, after, auto):
    """What happens once the video is ready: nothing, analysis only, quick full-auto, or a saved workflow."""
    if not after or after == "none":
        return None
    if after == "analyze":
        job, _ = enqueue("analyze", {"source_id": project.sources[0].id,
                                     "clip_duration": float(auto.get("clip_length") or get_setting("default_clip_duration") or 45),
                                     "clip_count": int(auto.get("clip_count") or get_setting("default_clip_count") or 5)},
                         project_id=project.id, dedupe_key=f"analyze:{project.sources[0].id}")
    elif after == "auto":
        job, _ = enqueue("workflow", {"project_id": project.id, "config": auto}, project_id=project.id,
                         dedupe_key=f"workflow:auto:{project.id}")
    elif str(after).startswith("workflow:"):
        pid = int(str(after).split(":", 1)[1])
        job, _ = enqueue("workflow", {"preset_id": pid, "project_id": project.id}, project_id=project.id,
                         dedupe_key=f"workflow:{pid}:{project.id}")
    else:
        return None
    ctx.log(f"Started {job.type} job #{job.id} automatically")
    return job.id


@handler("import_url")
def import_url_job(ctx, p):
    from .services import downloader
    src = db.session.get(SourceVideo, p["source_id"])
    project = src.project
    ctx.status("validating", "Checking the YouTube link")
    dest = storage("originals")
    base = f"p{project.id}_yt_{src.id}"
    path, info = downloader.download(p["url"], dest, base, p.get("max_height"), ctx, (0, 70))
    src.path = path
    src.size = os.path.getsize(path)
    src.original_name = (info.get("title") or os.path.basename(path))[:255]
    src.meta = {**(src.meta or {}), "youtube": info}
    if not p.get("name_given") and info.get("title"):
        project.name = info["title"][:255]
    db.session.commit()
    ctx.log(f"Downloaded {os.path.basename(path)} ({src.size / 1e6:,.0f} MB) from {info.get('webpage_url')}")
    result = finish_import(ctx, src, (70, 100))
    result["youtube"] = {k: info.get(k) for k in ("id", "title", "channel", "license", "webpage_url")}
    result["next_job"] = start_after_import(ctx, project, p.get("after"), p.get("auto") or {})
    if result["next_job"]:
        ctx.progress(100, f"Imported — automatic processing started (job #{result['next_job']})", force=True)
    return result


# ------------------------------------------------------------------ analysis
_ANALYSIS_LOCKS = {}
_ANALYSIS_LOCKS_GUARD = threading.Lock()


def _analysis_lock(source_id):
    with _ANALYSIS_LOCKS_GUARD:
        return _ANALYSIS_LOCKS.setdefault(source_id, threading.Lock())


def _signal_signature(path):
    try:
        st = os.stat(path)
        return f"{os.path.basename(path)}:{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return None


def run_analysis(ctx, src, clip_duration, clip_count, language=None, retranscribe=False, pct=(0, 100)):
    """One analysis per video at a time: if another job (e.g. the auto workflow and a manual 'Analyze')
    is already analyzing this video, wait for it and reuse its scene/audio/frame signals instead of
    decoding the whole video a second time in parallel."""
    lock = _analysis_lock(src.id)
    waited = False
    while not lock.acquire(timeout=2):
        if not waited:
            ctx.progress(None, "Another job is analyzing this video — waiting to reuse its results", force=True)
            waited = True
        ctx.check()
    try:
        if waited:
            db.session.expire_all()
            src = db.session.get(SourceVideo, src.id)
        return _run_analysis(ctx, src, clip_duration, clip_count, language, retranscribe, pct)
    finally:
        lock.release()


def _run_analysis(ctx, src, clip_duration, clip_count, language=None, retranscribe=False, pct=(0, 100)):
    lo, hi = pct

    def P(x):
        return lo + (hi - lo) * x / 100
    media.require_ffmpeg()
    if not src.path or not os.path.exists(src.path):
        raise JobFailed("The original video file is missing from storage.")
    work = src.proxy_path if src.proxy_path and os.path.exists(src.proxy_path) else src.path
    transcript = tr.load(src.transcript_path) if (src.transcript_path and not retranscribe) else None
    if transcript is None and src.acodec:
        ctx.progress(P(2), "Starting transcription", force=True)
        try:
            transcript = tr.transcribe(work, src.duration, ctx, language)  # proxy: far less to read than a multi-GB original
        except JobCancelled:
            raise
        except Exception as exc:  # network/model problems must not stop the rest of the analysis
            ctx.log(f"Transcription failed: {exc}. Continuing with audio/visual analysis only.")
            src.transcript_status = "failed"
            transcript = None
        if transcript:
            path = str(storage("transcripts") / f"source_{src.id}.json")
            tr.save(path, transcript)
            src.transcript_path, src.transcript_status = path, "ready"
            ctx.log(f"Transcribed with {transcript['provider']}: {len(transcript['segments'])} segments, language {transcript.get('language')}")
        elif src.transcript_status != "failed":
            src.transcript_status = "unavailable"
            ctx.log("No transcription provider available (install faster-whisper or add an OpenAI key). "
                    "Clip selection will use audio, scene and motion signals.")
        db.session.commit()
    ctx.check()
    # The scene/audio/frame signals only depend on the video file, not on clip length or count, so a
    # re-analysis (different clip length, retried transcription, ...) reuses them instead of decoding again.
    sig = _signal_signature(work)
    prev = an.load(src.analysis_path) if src.analysis_path else None
    if prev and sig and prev.get("signal_signature") == sig and all(k in prev for k in ("scenes", "silences", "loudness", "visual")):
        scenes, silences, loud, visual = prev["scenes"], prev["silences"], prev["loudness"], prev["visual"]
        ctx.log("Reusing scene, audio and frame analysis from the previous run (video unchanged).")
        ctx.progress(P(90), "Reused previous scene/audio/frame analysis", force=True)
    else:
        with ctx.heavy_slot():
            h = 480 if work == src.proxy_path and src.proxy_path != src.path else src.height
            w = int(round(h * src.width / max(1, src.height)))
            try:
                scenes, visual = an.scan_video(work, w, h, src.duration, ctx, (P(50), P(80)))
            except JobFailed as exc:
                ctx.log(f"Single-pass scan unavailable ({exc}); using separate passes.")
                scenes = an.detect_scenes(work, src.duration, ctx, (P(50), P(62)))
                ctx.check()
                visual = an.visual_profile(work, w, h, src.duration, ctx, (P(62), P(80)))
            ctx.check()
            silences = an.detect_silences(work, src.duration, ctx, (P(80), P(86))) if src.acodec else []
            ctx.progress(P(87), "Measuring loudness", force=True)
            loud = an.loudness_profile(work, src.duration) if src.acodec else {"window": 0.5, "db": []}
            ctx.check()
    under = an.content_understanding(transcript, src.duration)
    a = {"duration": src.duration, "scenes": scenes, "silences": silences, "loudness": loud, "visual": visual,
         "transcript_available": bool(transcript), "generated_at": utcnow().isoformat() + "Z",
         "signal_signature": sig, **under}
    tot_sil = sum(e - s for s, e in silences)
    a["speech_ratio"] = round(1 - tot_sil / max(1, src.duration), 3) if src.acodec else None
    if transcript and intelligence.ai.available():
        ctx.progress(P(91), "AI content understanding", force=True)
        try:
            full = " ".join(s["text"] for s in transcript["segments"])
            a["ai"] = intelligence.ai_understanding(full, src.project.name)
        except intelligence.ai.AIUnavailable as exc:
            ctx.log(f"AI understanding skipped: {exc}")
    cands = an.generate_candidates(a, transcript, clip_duration, clip_count)
    if cands and transcript and intelligence.ai.available():
        ctx.progress(P(94), "AI titles and hooks for candidates", force=True)
        try:
            intelligence.enrich_candidates(cands, src.project.name)
        except intelligence.ai.AIUnavailable as exc:
            ctx.log(f"AI titles skipped: {exc}")
    path = str(storage("analysis") / f"source_{src.id}.json")
    an.save(path, a)
    src.analysis_path, src.analysis_status = path, "ready"
    # replace untouched candidates; keep anything the user edited or rendered
    for old in Clip.query.filter_by(source_id=src.id, status="candidate", edited=False).all():
        if old.thumb_path and os.path.exists(old.thumb_path):
            os.remove(old.thumb_path)
        db.session.delete(old)
    db.session.commit()
    created = []
    for c in cands:
        clip = Clip(project_id=src.project_id, source_id=src.id, title=c["title"], start=c["start"], end=c["end"],
                    score=c["score"], score_breakdown=c["sub"], explanation=c["explanation"], hook=c["hook"],
                    transcript_text=c["text"][:8000], status="candidate")
        db.session.add(clip)
        db.session.flush()
        clip.edit_spec = render.default_spec(clip)
        try:
            th = str(storage("thumbnails") / f"clip_{clip.id}.jpg")
            media.extract_frame(work, c["start"] + min(1.5, (c["end"] - c["start"]) / 3), th, 360)
            clip.thumb_path = th
        except JobFailed:
            pass
        created.append(clip)
    db.session.commit()
    return a, created


@handler("analyze")
def analyze_job(ctx, p):
    src = db.session.get(SourceVideo, p["source_id"])
    if not src.duration:
        raise JobFailed("This source has not finished importing.")
    src.analysis_status = "processing"
    db.session.commit()
    try:
        a, created = run_analysis(ctx, src, float(p.get("clip_duration") or 45), int(p.get("clip_count") or 6),
                                  p.get("language"), bool(p.get("retranscribe")))
    except Exception:
        src.analysis_status = "failed"
        db.session.commit()
        raise
    ctx.progress(100, f"Found {len(created)} candidate Shorts", force=True)
    return {"candidates": [c.id for c in created], "scenes": len(a["scenes"]),
            "transcript": a["transcript_available"]}


# ------------------------------------------------------------------ render
def do_render(ctx, clip, preview=False, pct=(5, 95)):
    spec = clip.edit_spec or render.default_spec(clip)
    clip.status, clip.error = ("rendering" if not preview else clip.status), None
    db.session.commit()
    try:
        with ctx.heavy_slot():
            out, meta = render.render_clip(clip, spec, ctx, preview, pct)
    except Exception as exc:
        if not preview:
            clip.status, clip.error = "failed", str(exc)[:1000]
            db.session.commit()
        raise
    if preview:
        meta["preview_url"] = f"/media/clip/{clip.id}/preview"
        clip.output_meta = {**(clip.output_meta or {}), "preview": meta}
        db.session.commit()
        return meta
    if clip.output_path and clip.output_path != out and os.path.exists(clip.output_path):
        os.remove(clip.output_path)
    clip.output_path = out
    clip.output_meta = meta
    th = str(storage("thumbnails") / f"clip_{clip.id}.jpg")
    try:
        media.extract_frame(out, min(1.5, meta["duration"] / 3), th, 360)
        clip.thumb_path = th
    except JobFailed:
        pass
    clip.status = "ready"
    db.session.commit()
    clip.viral = intelligence.viral_score(clip)
    db.session.commit()
    return meta


@handler("render_clip")
def render_job(ctx, p):
    clip = db.session.get(Clip, p["clip_id"])
    if clip is None:
        raise JobFailed("Clip no longer exists.")
    meta = do_render(ctx, clip, bool(p.get("preview")))
    ctx.progress(100, f"Rendered {meta['duration']:.1f}s at {meta['width']}x{meta['height']}", force=True)
    return meta


# ------------------------------------------------------------------ enhancement
@handler("enhance")
def enhance_job(ctx, p):
    opts = p["options"]
    if p["input_kind"] == "clip":
        clip_in = db.session.get(Clip, p["input_id"])
        path, project_id, source_id = clip_in.output_path, clip_in.project_id, clip_in.source_id
        info = media.summarize_probe(media.probe(path))
        title = f"{clip_in.title} (enhanced)"
        compare_url = f"/media/clip/{clip_in.id}/video"
    else:
        src = db.session.get(SourceVideo, p["input_id"])
        path, project_id, source_id = src.path, src.project_id, src.id
        info = media.summarize_probe(media.probe(path))
        title = f"{src.project.name} (enhanced)"
        compare_url = f"/media/source/{src.id}/proxy" if src.proxy_path else f"/media/source/{src.id}/original"
    if not path or not os.path.exists(path):
        raise JobFailed("Input video file is missing.")
    start = float(opts.get("preview_start") or 0) if opts.get("preset") == "fast_preview" else 0.0
    out_clip = Clip(project_id=project_id, source_id=source_id, kind="enhanced", title=title, start=start,
                    end=start, status="rendering")
    db.session.add(out_clip)
    db.session.commit()
    out = str(storage("enhanced") / f"enhanced_{out_clip.id}.mp4")
    try:
        with ctx.heavy_slot():
            length = render.run_enhancement(path, out, opts, info["duration"], info["height"], info["has_audio"], ctx, start)
    except Exception as exc:
        out_clip.status, out_clip.error = "failed", str(exc)[:1000]
        db.session.commit()
        raise
    meta = media.summarize_probe(media.probe(out))
    th = str(storage("thumbnails") / f"clip_{out_clip.id}.jpg")
    media.extract_frame(out, min(1.0, meta["duration"] / 3), th, 360)
    out_clip.output_path, out_clip.thumb_path, out_clip.status = out, th, "ready"
    out_clip.end = start + length
    out_clip.output_meta = {**{k: meta[k] for k in ("duration", "width", "height", "size", "vcodec", "acodec")},
                            "enhancement": opts, "compare_url": compare_url, "compare_offset": start,
                            "preview_only": opts.get("preset") == "fast_preview"}
    db.session.commit()
    return {"clip_id": out_clip.id, "duration": meta["duration"]}


# ------------------------------------------------------------------ upload
@handler("upload")
def upload_job(ctx, p):
    from .services import youtube
    up = db.session.get(Upload, p["upload_id"])
    if up.state in ("cancelled",):
        raise JobFailed("This upload was cancelled.")
    if up.youtube_video_id and up.state in ("processing", "uploaded", "scheduled", "published"):
        youtube.verify_upload(up)  # idempotent: never upload the same draft twice
        return up.to_dict()
    try:
        youtube.upload_video(up, ctx)
    except Exception as exc:
        db.session.rollback()
        up = db.session.get(Upload, p["upload_id"])
        msg = youtube.explain_http_error(exc) if exc.__class__.__name__ == "HttpError" else str(getattr(exc, "message", exc))
        up.state, up.error = "failed", msg
        up.add_history("failed", msg[:300])
        db.session.commit()
        if "quota" in msg.lower():
            notify("YouTube API quota exhausted — uploads will work again after the daily reset (midnight Pacific).",
                   "warning", "quota", "/publish", dedupe_key=f"quota-{utcnow():%Y%m%d}")
        raise JobFailed(msg) from exc
    audit("youtube.upload", up.title, up.state, f"video {up.youtube_video_id} on {up.channel.title}")
    state_msg = {"scheduled": f"Scheduled for {up.publish_at:%Y-%m-%d %H:%M} UTC", "published": "Published (verified)",
                 "uploaded": f"Uploaded as {up.privacy} (verified)", "processing": "Uploaded — YouTube is still processing"}
    ctx.progress(100, state_msg.get(up.state, up.state), force=True)
    if get_setting("notify_upload"):
        notify(f"“{up.title}” {state_msg.get(up.state, up.state).lower()}.", "success", "upload", "/publish")
    return up.to_dict()


# ------------------------------------------------------------------ workflow
def compute_slots(n, sched, tz_name):
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tz_name or "Asia/Karachi")
    times = sorted(sched.get("times") or ["18:00"])
    every = max(1, int(sched.get("every_days") or 1))
    now = datetime.now(tz) + timedelta(hours=1)
    day = now.date()
    if sched.get("start_date"):
        day = max(day, datetime.strptime(sched["start_date"], "%Y-%m-%d").date())
    slots = []
    while len(slots) < n:
        for t in times:
            hh, mm = [int(x) for x in t.split(":")]
            local = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if local > now:
                slots.append(local.astimezone(timezone.utc).replace(tzinfo=None))
            if len(slots) >= n:
                break
        day += timedelta(days=every)
    return slots


def queue_workflow_uploads(preset, upload_ids):
    cfg = preset.config or {}
    sched = cfg.get("schedule") or {}
    ups = [db.session.get(Upload, i) for i in upload_ids]
    ups = [u for u in ups if u and u.state in ("awaiting_approval", "draft")]
    if not preset.publish_authorized or not preset.channel_db_id:
        for u in ups:
            u.state = "draft"
            u.add_history("draft", "workflow not authorized to publish; left as draft")
        db.session.commit()
        return []
    slots = compute_slots(len(ups), sched, sched.get("timezone") or get_setting("timezone")) if sched.get("mode") == "slots" else [None] * len(ups)
    started = []
    for u, slot in zip(ups, slots):
        u.publish_at = slot
        u.privacy = "private" if slot else (sched.get("privacy") or "private")
        u.state = "queued"
        u.add_history("queued", f"workflow '{preset.name}'" + (f" publishAt {slot:%Y-%m-%d %H:%M} UTC" if slot else ""))
        db.session.commit()
        job, _ = enqueue("upload", {"upload_id": u.id}, clip_id=u.clip_id, upload_id=u.id, dedupe_key=f"upload:{u.id}")
        started.append(job.id)
    return started


@handler("workflow")
def workflow_job(ctx, p):
    project = db.session.get(Project, p["project_id"])
    if p.get("preset_id"):
        preset = db.session.get(WorkflowPreset, p["preset_id"])
    else:  # quick full-auto from New Project: render + metadata, results saved as drafts (never published)
        from types import SimpleNamespace
        cfg = dict(p.get("config") or {})
        cfg.setdefault("clip_count", get_setting("default_clip_count") or 5)
        cfg.setdefault("clip_length", get_setting("default_clip_duration") or 45)
        cfg.setdefault("edit_preset", get_setting("default_edit_preset"))
        cfg.setdefault("caption_style", get_setting("default_caption_style"))
        preset = SimpleNamespace(id=None, name="Quick auto", config=cfg, approval_required=False,
                                 publish_authorized=False, channel_db_id=None, channel=None)
    if not preset or not project:
        raise JobFailed("Workflow preset or project no longer exists.")
    cfg = preset.config or {}
    src = project.sources[0] if project.sources else None
    if not src or not src.duration:
        raise JobFailed("The project's video has not finished importing.")
    fail_mode = cfg.get("failure_behavior", "skip")
    n = int(cfg.get("clip_count") or 3)
    length = float(cfg.get("clip_length") or 45)
    ctx.log(f"Workflow '{preset.name}' on project '{project.name}': {n} Shorts × ~{length:.0f}s, preset {cfg.get('edit_preset')}")
    # 1-5: analysis
    existing = [c for c in Clip.query.filter_by(source_id=src.id, kind="short").all()]
    if src.analysis_status == "ready" and len([c for c in existing if c.status == "candidate"]) >= n and not p.get("reanalyze"):
        ctx.log("Reusing existing analysis and candidates.")
        cands = sorted([c for c in existing if c.status == "candidate"], key=lambda c: -(c.score or 0))[:n]
    else:
        _, created = run_analysis(ctx, src, length, n, cfg.get("language") if cfg.get("language") not in (None, "", "auto") else None, pct=(0, 35))
        cands = sorted(created, key=lambda c: -(c.score or 0))[:n]
    if not cands:
        raise JobFailed("Analysis found no usable clip candidates in this video.")
    ctx.check()
    # 6-9: render
    done = []
    for i, clip in enumerate(cands):
        ctx.check()
        span = (35 + 50 * i / len(cands), 35 + 50 * (i + 1) / len(cands))
        spec = render.default_spec(clip, cfg.get("edit_preset"))
        if cfg.get("caption_style"):
            spec["captions"]["style"] = cfg["caption_style"]
        spec["captions"]["enabled"] = cfg.get("captions", True)
        if cfg.get("quality"):
            spec["quality"] = cfg["quality"]
        if cfg.get("enhance"):
            spec["effects"]["denoise"] = 0.3
            spec["audio"]["denoise"] = True
        clip.edit_spec = spec
        db.session.commit()
        ctx.log(f"Rendering clip #{clip.id} ({clip.start:.1f}–{clip.end:.1f}s)")
        try:
            do_render(ctx, clip, False, span)
            done.append(clip)
        except Exception as exc:
            if hasattr(exc, "__class__") and exc.__class__.__name__ == "JobCancelled":
                raise
            ctx.log(f"Clip #{clip.id} failed: {exc}")
            if fail_mode == "stop":
                raise
    if not done:
        raise JobFailed("All clip renders failed — see the log.")
    # 10: metadata
    ctx.progress(88, "Generating metadata", force=True)
    for clip in done:
        try:
            ctxinfo = intelligence.clip_context(clip)
            gen = intelligence.seo_generate(ctxinfo["text"], project.name, cfg.get("language") or get_setting("default_meta_language") or "en",
                                            clip.duration, cfg.get("branding", ""), cfg.get("links", ""), "", None, True)
            # without a transcript the heuristic only knows the project name, so keep the clip's own title
            best = gen["titles"][0]["text"] if gen["titles"] and ctxinfo["text"] else clip.title
            gen["description"] = intelligence.with_attribution(gen.get("description", ""), clip)
            review = intelligence.seo_review(best, gen["description"], gen["tags"], gen["hashtags"], ctxinfo["text"], clip.id)
            clip.seo = {**gen, "selected": {"title": best, "description": gen["description"], "tags": gen["tags"]}, "review": review}
            clip.viral = intelligence.viral_score(clip)
            db.session.commit()
        except Exception as exc:
            ctx.log(f"Metadata for clip #{clip.id} failed: {exc}")
    # 11-13: publication
    upload_ids = []
    channel_id = preset.channel_db_id
    for clip in done:
        sel = (clip.seo or {}).get("selected") or {}
        if Upload.query.filter(Upload.clip_id == clip.id, Upload.state.notin_(["failed", "cancelled"])).first():
            continue
        up = Upload(clip_id=clip.id, channel_db_id=channel_id, title=(sel.get("title") or clip.title or "Short")[:100],
                    description=sel.get("description", ""), tags=sel.get("tags", []),
                    category_id=cfg.get("category") or get_setting("default_category") or "22",
                    privacy=(cfg.get("schedule") or {}).get("privacy") or "private",
                    made_for_kids=bool(cfg.get("made_for_kids", False)),
                    language=cfg.get("language") if cfg.get("language") not in (None, "", "auto") else None,
                    timezone=(cfg.get("schedule") or {}).get("timezone") or get_setting("timezone"),
                    state="awaiting_approval" if preset.approval_required else "draft", workflow_job_id=ctx.job_id)
        up.add_history("created", f"by workflow '{preset.name}'")
        db.session.add(up)
        db.session.commit()
        upload_ids.append(up.id)
    result = {"rendered": [c.id for c in done], "uploads": upload_ids, "preset_id": preset.id}
    if preset.approval_required and upload_ids:
        raise WaitingApproval(f"{len(done)} Shorts rendered — review and approve them to publish", result)
    if upload_ids and preset.publish_authorized and preset.channel_db_id:
        result["upload_jobs"] = queue_workflow_uploads(preset, upload_ids)
        ctx.log(f"Queued {len(result['upload_jobs'])} upload(s) to {preset.channel.title}")
    else:
        ctx.log("Uploads saved as drafts (workflow is not authorized to publish).")
    return result


# ------------------------------------------------------------------ analytics sync
@handler("analytics_sync")
def analytics_sync_job(ctx, p):
    from .models import Channel
    from .services import youtube
    ch = db.session.get(Channel, p["channel_db_id"])
    youtube.sync_channel(ch)
    end = datetime.utcnow().date()
    start = end - timedelta(days=int(p.get("days") or 28))
    data = youtube.analytics_overview(ch, start.isoformat(), end.isoformat(), force=True)
    ctx.progress(100, "Analytics synced", force=True)
    return {"channel": ch.title, "fetched_at": data["meta"]["fetched_at"]}
