"""Analysis, Shorts generation, editor, captions and enhancement APIs."""
import copy
import os
from pathlib import Path

from flask import Blueprint, request

from ..extensions import db
from ..jobs import enqueue
from ..models import Clip, Job, SourceVideo
from ..services import analysis as an
from ..services import captions as cap
from ..services import intelligence, render
from ..services import transcription as tr
from ..utils import ApiError, audit, body_json, get_setting, ok, safe_filename, storage

bp = Blueprint("media_api", __name__, url_prefix="/api")


def _src(sid):
    s = db.session.get(SourceVideo, sid)
    if not s:
        raise ApiError("Source video not found.", 404)
    return s


def _clip(cid):
    c = db.session.get(Clip, cid)
    if not c:
        raise ApiError("Clip not found.", 404)
    return c


# ------------------------------------------------------------------ analysis
@bp.post("/analysis")
def start_analysis():
    d = body_json()
    src = _src(int(d.get("source_id") or 0))
    if not src.duration or not src.proxy_path:
        # proxy_path is set at the very end of the import; analyzing earlier would decode the full-size original
        raise ApiError("This video is still importing. Wait for the import job to finish.", 409)
    dur = float(d.get("clip_duration") or get_setting("default_clip_duration") or 45)
    if not 10 <= dur <= 180:
        raise ApiError("Clip duration must be between 10 and 180 seconds (YouTube Shorts limit is 3 minutes).", 422)
    count = int(d.get("clip_count") or get_setting("default_clip_count") or 5)
    if not 1 <= count <= 30:
        raise ApiError("Number of Shorts must be between 1 and 30.", 422)
    job, created = enqueue("analyze", {"source_id": src.id, "clip_duration": dur, "clip_count": count,
                                       "language": d.get("language") or None, "retranscribe": bool(d.get("retranscribe"))},
                           project_id=src.project_id, dedupe_key=f"analyze:{src.id}")
    return ok({"job": job.to_dict(), "created": created})


@bp.get("/analysis/source/<int:sid>")
def get_analysis(sid):
    src = _src(sid)
    a = an.load(src.analysis_path) if src.analysis_path else None
    if not a:
        return ok({"available": False, "source": src.to_dict()})
    loud = a.get("loudness") or {}
    db_vals = loud.get("db") or []
    step = max(1, len(db_vals) // 600)
    vis = a.get("visual") or {}
    faces = vis.get("faces") or []
    face_ratio = (sum(1 for f in faces if f) / len(faces)) if faces and vis.get("faces_available") else None
    return ok({"available": True, "source": src.to_dict(), "summary": a.get("summary"), "summary_method": a.get("summary_method"),
               "keywords": a.get("keywords", [])[:20], "topics": a.get("topics", []), "hooks": a.get("hooks", []),
               "topic_changes": a.get("topic_changes", []), "ai": a.get("ai"), "scenes": a.get("scenes", []),
               "silences": a.get("silences", []), "speech_ratio": a.get("speech_ratio"),
               "loudness": db_vals[::step], "loudness_step": loud.get("window", 0.5) * step,
               "clipping_windows": loud.get("clipping_windows"), "face_ratio": face_ratio,
               "faces_available": vis.get("faces_available"), "transcript_available": a.get("transcript_available"),
               "opening": a.get("opening"), "closing": a.get("closing"), "generated_at": a.get("generated_at"),
               "blank_ratio": (sum(vis.get("blank") or []) / len(vis["blank"])) if vis.get("blank") else None})


@bp.get("/sources/<int:sid>/transcript")
def get_transcript(sid):
    src = _src(sid)
    t = tr.load(src.transcript_path) if src.transcript_path else None
    if not t:
        return ok({"available": False, "status": src.transcript_status})
    q = (request.args.get("q") or "").strip().lower()
    segs = [{"i": i, "start": s["start"], "end": s["end"], "text": s["text"]} for i, s in enumerate(t["segments"])]
    if q:
        segs = [s for s in segs if q in s["text"].lower()]
    return ok({"available": True, "language": t.get("language"), "provider": t.get("provider"),
               "segments": segs[:2000], "total": len(t["segments"])})


@bp.put("/sources/<int:sid>/transcript")
def correct_transcript(sid):
    """Transcript correction: replace the text of given segments; word timings are re-spread evenly."""
    src = _src(sid)
    t = tr.load(src.transcript_path) if src.transcript_path else None
    if not t:
        raise ApiError("No transcript to correct.", 404)
    edits = body_json().get("segments") or []
    for e in edits:
        i = int(e["i"])
        if 0 <= i < len(t["segments"]):
            seg = t["segments"][i]
            text = str(e.get("text", "")).strip()
            seg["text"] = text
            toks = text.split()
            step = (seg["end"] - seg["start"]) / max(1, len(toks))
            seg["words"] = [{"start": round(seg["start"] + k * step, 3), "end": round(seg["start"] + (k + 1) * step, 3), "word": w}
                            for k, w in enumerate(toks)]
            seg["corrected"] = True
    tr.save(src.transcript_path, t)
    audit("transcript.correct", src.project.name, "ok", f"{len(edits)} segment(s)")
    return ok({"updated": len(edits)})


# ------------------------------------------------------------------ shorts
@bp.get("/shorts")
def list_shorts():
    q = Clip.query.filter(Clip.kind == "short")
    if request.args.get("source_id"):
        q = q.filter(Clip.source_id == int(request.args["source_id"]))
    if request.args.get("project_id"):
        q = q.filter(Clip.project_id == int(request.args["project_id"]))
    if request.args.get("status"):
        q = q.filter(Clip.status.in_(request.args["status"].split(",")))
    order = Clip.start.asc() if request.args.get("sort") == "time" else Clip.score.desc()
    clips = q.filter(Clip.status != "archived").order_by(order).all()
    jobs = {j.clip_id: j.to_dict() for j in Job.query.filter(Job.clip_id.in_([c.id for c in clips]),
                                                                Job.status.in_(["queued", "processing", "validating"])).all()} if clips else {}
    return ok([{**c.to_dict(), "active_job": jobs.get(c.id)} for c in clips])


@bp.post("/shorts/manual")
def manual_clip():
    d = body_json()
    src = _src(int(d.get("source_id") or 0))
    start, end = float(d.get("start", 0)), float(d.get("end", 0))
    if not (0 <= start < end <= (src.duration or 0) + 0.5):
        raise ApiError("Start/end must be inside the video and end after start.", 422)
    if end - start > 180:
        raise ApiError("Shorts can be at most 180 seconds.", 422)
    t = tr.load(src.transcript_path) if src.transcript_path else None
    text = tr.text_in_range(t, start, end) if t else ""
    c = Clip(project_id=src.project_id, source_id=src.id, title=(d.get("title") or f"Custom clip {int(start)}s").strip()[:255],
             start=start, end=end, transcript_text=text[:8000], status="candidate", edited=True,
             explanation="Manually selected range.", hook=text.split(".")[0][:200] if text else "")
    db.session.add(c)
    db.session.flush()
    c.edit_spec = render.default_spec(c, d.get("preset"))
    db.session.commit()
    return ok(c.to_dict()), 201


@bp.post("/shorts/generate")
def generate_shorts():
    d = body_json()
    ids = [int(i) for i in d.get("clip_ids") or []]
    if not ids:
        raise ApiError("Select at least one clip to generate.", 422)
    preset = d.get("preset")
    if preset and preset not in render.EDIT_PRESETS:
        raise ApiError("Unknown editing preset.", 422)
    reframe = d.get("reframe")
    if reframe and reframe not in render.FRAMING:
        raise ApiError("Unknown framing option.", 422)
    jobs = []
    for cid in ids:
        c = _clip(cid)
        if c.kind != "short":
            continue
        if preset:
            c.edit_spec = render.apply_preset(c.edit_spec or render.default_spec(c), preset)
        # explicit choice wins; clips never opened in the editor follow the current default framing
        if reframe or not c.edited:
            c.edit_spec = {**(c.edit_spec or render.default_spec(c)), "reframe": reframe or render.default_reframe()}
        if d.get("caption_style"):
            c.edit_spec = {**c.edit_spec, "captions": {**c.edit_spec["captions"], "style": d["caption_style"]}}
        if d.get("quality"):
            c.edit_spec = {**c.edit_spec, "quality": d["quality"]}
        if c.status in ("candidate", "failed"):
            c.status = "queued"
        db.session.commit()
        job, _ = enqueue("render_clip", {"clip_id": c.id}, project_id=c.project_id, clip_id=c.id, dedupe_key=f"render:{c.id}")
        jobs.append(job.to_dict())
    return ok({"jobs": jobs})


@bp.get("/shorts/<int:cid>")
def get_short(cid):
    return ok(_clip(cid).to_dict())


# ------------------------------------------------------------------ editor
@bp.get("/editor/presets")
def presets():
    return ok({"edit_presets": [{"key": k, "label": v["label"], "desc": v["desc"]} for k, v in render.EDIT_PRESETS.items()],
               "caption_styles": [{"key": k, "label": v["label"], "mode": v["mode"]} for k, v in cap.CAPTION_STYLES.items()],
               "grades": list(render.GRADES.keys()),
               "framings": [{"key": k, "label": v, "full_frame": k in render.FULL_FRAME_MODES} for k, v in render.FRAMING.items()],
               "enhancement_presets": [{"key": k, **v} for k, v in render.ENH_PRESETS.items()]})


@bp.post("/editor/apply-preset")
def apply_preset_api():
    d = body_json()
    if d.get("preset") not in render.EDIT_PRESETS or not isinstance(d.get("spec"), dict):
        raise ApiError("Unknown preset or missing spec.", 422)
    return ok(render.apply_preset(d["spec"], d["preset"]))


@bp.get("/editor/clips/<int:cid>")
def editor_clip(cid):
    c = _clip(cid)
    if c.kind != "short":
        raise ApiError("Enhanced exports can't be edited — open the original Short instead.", 409)
    src = c.source
    spec = c.edit_spec or render.default_spec(c)
    if not c.edited:  # untouched clips follow the current default framing
        spec = {**spec, "reframe": render.default_reframe()}
    t = tr.load(src.transcript_path) if src.transcript_path else None
    a = an.load(src.analysis_path) if src.analysis_path else {}
    a = a or {}
    win0, win1 = max(0, c.start - 30), min(src.duration or c.end + 30, c.end + 30)
    words = tr.words_in_range(t, win0, win1) if t else []
    sil = [s for s in a.get("silences", []) if s[1] >= win0 and s[0] <= win1]
    scenes = [x for x in a.get("scenes", []) if win0 <= x <= win1]
    sents = []
    if t:
        from ..services.textutil import split_sentences_from_words
        sents = split_sentences_from_words(tr.words_in_range(t, spec["start"], spec["end"]), max_words=10, gap=0.7)
    return ok({"clip": c.to_dict(), "spec": spec, "source": src.to_dict(), "window": [win0, win1], "words": words,
               "silences": sil, "scenes": scenes, "caption_lines": [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in sents],
               "faces_available": (a.get("visual") or {}).get("faces_available", False),
               "has_transcript": bool(t)})


@bp.put("/editor/clips/<int:cid>")
def save_edit(cid):
    c = _clip(cid)
    d = body_json()
    spec = d.get("spec")
    if not isinstance(spec, dict):
        raise ApiError("Missing edit specification.", 422)
    base = render.default_spec(c)
    merged = render.deep_merge(copy.deepcopy(base), spec)
    try:
        render.validate_spec(merged, c.source.duration)
    except Exception as exc:
        raise ApiError(str(exc), 422)
    if merged.get("preset") not in render.EDIT_PRESETS:
        raise ApiError("Unknown editing preset.", 422)
    if merged["captions"].get("style") not in cap.CAPTION_STYLES:
        raise ApiError("Unknown caption style.", 422)
    music = (merged.get("audio") or {}).get("music") or {}
    if music.get("path"):
        from ..utils import inside_storage
        if not inside_storage(music["path"]):
            raise ApiError("Music file must be uploaded through the editor.", 422)
    c.edit_spec = merged
    c.start, c.end = float(merged["start"]), float(merged["end"])
    if d.get("title"):
        c.title = str(d["title"])[:255]
    if d.get("hook") is not None:
        c.hook = str(d["hook"])[:500]
    t = tr.load(c.source.transcript_path) if c.source.transcript_path else None
    if t:
        c.transcript_text = tr.text_in_range(t, c.start, c.end)[:8000]
    c.edited = True
    db.session.commit()
    return ok(c.to_dict())


@bp.post("/editor/clips/<int:cid>/render")
def render_edit(cid):
    c = _clip(cid)
    preview = bool(body_json().get("preview"))
    if not preview and c.status in ("candidate", "failed"):
        c.status = "queued"
        db.session.commit()
    job, _ = enqueue("render_clip", {"clip_id": c.id, "preview": preview}, project_id=c.project_id, clip_id=c.id,
                     dedupe_key=f"render:{c.id}:{'p' if preview else 'f'}")
    return ok({"job": job.to_dict()})


@bp.post("/editor/clips/<int:cid>/auto-edit")
def auto_edit(cid):
    c = _clip(cid)
    spec = body_json().get("spec") or c.edit_spec or render.default_spec(c)
    return ok(intelligence.auto_edit(c, spec))


@bp.post("/editor/clips/<int:cid>/hooks")
def hooks(cid):
    return ok(intelligence.hook_suggestions(_clip(cid)))


@bp.post("/editor/clips/<int:cid>/split")
def split(cid):
    c = _clip(cid)
    at = float(body_json().get("at", 0))
    if not c.start + 1 < at < c.end - 1:
        raise ApiError("Split point must be at least 1 second inside the clip.", 422)
    t = tr.load(c.source.transcript_path) if c.source.transcript_path else None
    second = Clip(project_id=c.project_id, source_id=c.source_id, title=f"{c.title} (part 2)", start=at, end=c.end,
                  status="candidate", edited=True, explanation="Created by splitting another clip.",
                  transcript_text=(tr.text_in_range(t, at, c.end) if t else "")[:8000])
    db.session.add(second)
    db.session.flush()
    spec2 = copy.deepcopy(c.edit_spec or render.default_spec(c))
    spec2["start"], spec2["end"] = at, c.end
    spec2["captions"]["overrides"] = None
    second.edit_spec = spec2
    spec1 = copy.deepcopy(c.edit_spec or render.default_spec(c))
    spec1["end"] = at
    spec1["captions"]["overrides"] = None
    c.edit_spec, c.end, c.edited = spec1, at, True
    if t:
        c.transcript_text = tr.text_in_range(t, c.start, at)[:8000]
    db.session.commit()
    return ok({"first": c.to_dict(), "second": second.to_dict()})


@bp.post("/editor/clips/<int:cid>/music")
def upload_music(cid):
    c = _clip(cid)
    f = request.files.get("file")
    if not f:
        raise ApiError("Choose an audio file.", 422)
    if request.form.get("rights_confirmed") not in ("1", "true", "on"):
        raise ApiError("Confirm that you own or have licensed this music for use in your videos.", 422)
    ext = Path(f.filename).suffix.lower()
    if ext not in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"):
        raise ApiError("Supported audio: mp3, wav, m4a, aac, ogg, flac.", 415)
    dest = storage("originals") / f"music_clip{c.id}_{safe_filename(Path(f.filename).stem)}{ext}"
    f.save(dest)
    spec = c.edit_spec or render.default_spec(c)
    spec["audio"]["music"] = {"enabled": True, "path": str(dest), "name": f.filename, "volume": 0.18, "licensed": True}
    c.edit_spec = copy.deepcopy(spec)
    db.session.commit()
    audit("music.upload", c.title, "ok", f.filename)
    return ok({"music": {k: v for k, v in spec["audio"]["music"].items() if k != "path"}})


@bp.get("/captions/<int:cid>")
def captions(cid):
    c = _clip(cid)
    fmt = request.args.get("format", "json")
    spec = c.edit_spec or render.default_spec(c)
    t = tr.load(c.source.transcript_path) if c.source and c.source.transcript_path else None
    capspec = spec.get("captions") or {}
    st = cap.CAPTION_STYLES.get(capspec.get("style") or "bold_viral")
    if capspec.get("overrides"):
        cues = cap.cues_from_overrides(capspec["overrides"], spec["start"], None, float(spec.get("speed", 1)), st["wpl"])
    elif t:
        cues = cap.build_cues(tr.words_in_range(t, spec["start"], spec["end"]), spec["start"], spec["end"], None,
                              float(spec.get("speed", 1)), st["wpl"])
    else:
        raise ApiError("No transcript for this clip, so captions can't be generated. Configure transcription in Settings.", 404)
    if fmt == "srt":
        return cap.to_srt(cues), 200, {"Content-Type": "text/plain; charset=utf-8"}
    if fmt == "vtt":
        return cap.to_vtt(cues), 200, {"Content-Type": "text/vtt; charset=utf-8"}
    return ok({"cues": [{"start": round(x["start"], 2), "end": round(x["end"], 2), "text": x["text"]} for x in cues],
               "note": "Timing shown before silence removal; burned-in captions are re-timed to the final cut."})


@bp.get("/clips/<int:cid>/viral")
def viral(cid):
    c = _clip(cid)
    c.viral = intelligence.viral_score(c)
    db.session.commit()
    return ok(c.viral)


# ------------------------------------------------------------------ enhancement
def _enh_input(d):
    kind = d.get("input_kind")
    iid = int(d.get("input_id") or 0)
    if kind == "clip":
        c = _clip(iid)
        if not c.output_path or not os.path.exists(c.output_path):
            raise ApiError("This Short hasn't been rendered yet.", 409)
        m = c.output_meta or {}
        return kind, iid, m.get("duration") or c.duration, m.get("width"), m.get("height")
    if kind == "source":
        s = _src(iid)
        return kind, iid, s.duration, s.width, s.height
    raise ApiError("input_kind must be 'clip' or 'source'.", 422)


@bp.post("/enhancement/estimate")
def enh_estimate():
    d = body_json()
    kind, iid, dur, w, h = _enh_input(d)
    opts = d.get("options") or {}
    preset = render.ENH_PRESETS.get(opts.get("preset", "balanced"), render.ENH_PRESETS["balanced"])
    eff_dur = min(dur or 0, preset.get("preview_seconds") or dur or 0)
    return ok(render.estimate_cost(eff_dur, w, h, {**opts, "quality": preset["quality"]}))


@bp.post("/enhancement/process")
def enh_process():
    d = body_json()
    kind, iid, dur, w, h = _enh_input(d)
    opts = d.get("options") or {}
    if opts.get("preset", "balanced") not in render.ENH_PRESETS:
        raise ApiError("Unknown quality preset.", 422)
    opts["quality"] = render.ENH_PRESETS[opts.get("preset", "balanced")]["quality"]
    th = int(opts.get("target_height") or 0)
    if th and th not in (720, 1080, 1440, 1920, 2160, 3840):
        raise ApiError("Unsupported target resolution.", 422)
    job, _ = enqueue("enhance", {"input_kind": kind, "input_id": iid, "options": opts},
                     project_id=(_clip(iid).project_id if kind == "clip" else _src(iid).project_id))
    return ok({"job": job.to_dict(), "estimate": render.estimate_cost(dur or 0, w, h, opts)})


@bp.get("/enhancement/results")
def enh_results():
    items = Clip.query.filter_by(kind="enhanced").order_by(Clip.id.desc()).limit(30).all()
    return ok([c.to_dict() for c in items])
