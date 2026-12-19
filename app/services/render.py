"""Deterministic FFmpeg renderer for Shorts and enhancement.

An edit specification (JSON stored on the clip) fully describes the edit, so
nothing is flattened until export and every render is reproducible."""
import copy
import math
import os
import shutil
import tempfile

from ..jobs import JobFailed
from ..utils import get_setting, storage
from . import analysis as an
from . import captions as cap
from . import media
from .transcription import load as load_transcript
from .transcription import words_in_range

# How a landscape video is placed in the 9:16 frame.
# "blur" and "fit" keep the WHOLE picture (nothing is cut off); "face" and "center" crop the sides.
FRAMING = {
    "blur": "Full video + blurred background (no crop)",
    "fit": "Full video + black bars (no crop)",
    "face": "Face tracking crop (cuts the sides)",
    "center": "Centre crop (cuts the sides)",
}
FULL_FRAME_MODES = ("blur", "fit")


def default_reframe():
    mode = get_setting("default_reframe")
    return mode if mode in FRAMING else "blur"


EDIT_PRESETS = {
    "viral_podcast": {"label": "Viral Podcast", "desc": "Punch-in zooms every few seconds, bold highlighted captions, jump-cut silences, vivid color, loud and clean voice.",
                      "caption_style": "bold_viral", "zoom": "punch_in", "grade": "vivid", "sharpen": 0.4, "remove_silence": True, "fade": 0.12, "vignette": False, "speed": 1.0, "denoise_audio": True},
    "cinematic": {"label": "Cinematic Storytelling", "desc": "Slow push-in, teal-orange grade, vignette, elegant subtitles, longer fades and natural pauses kept.",
                  "caption_style": "cinematic", "zoom": "slow_push", "grade": "cinematic", "sharpen": 0.2, "remove_silence": False, "fade": 0.5, "vignette": True, "speed": 1.0, "denoise_audio": False},
    "motivational": {"label": "Motivational", "desc": "Warm grade, slow push, word-by-word pop captions, tightened pauses.",
                     "caption_style": "word_pop", "zoom": "slow_push", "grade": "warm", "sharpen": 0.3, "remove_silence": True, "fade": 0.3, "vignette": True, "speed": 1.0, "denoise_audio": True},
    "educational": {"label": "Educational", "desc": "Clean color, no distracting zoom, karaoke captions for readability, silences tightened.",
                    "caption_style": "karaoke", "zoom": "none", "grade": "clean", "sharpen": 0.3, "remove_silence": True, "fade": 0.2, "vignette": False, "speed": 1.0, "denoise_audio": True},
    "gaming": {"label": "Gaming Highlights", "desc": "Whole gameplay frame kept, punch-in emphasis, vivid color, neon captions; game audio pauses kept.",
               "caption_style": "neon_accent", "zoom": "punch_in", "grade": "vivid", "sharpen": 0.5, "remove_silence": False, "fade": 0.1, "vignette": False, "speed": 1.0, "denoise_audio": False},
    "comedy": {"label": "Comedy", "desc": "Fast pacing with jump cuts, punch-ins on beats, pop captions.",
               "caption_style": "word_pop", "zoom": "punch_in", "grade": "vivid", "sharpen": 0.3, "remove_silence": True, "fade": 0.1, "vignette": False, "speed": 1.0, "denoise_audio": True},
    "business": {"label": "Business & Finance", "desc": "Cool, credible grade, subtle push, corporate boxed captions.",
                 "caption_style": "corporate", "zoom": "slow_push", "grade": "cool", "sharpen": 0.3, "remove_silence": True, "fade": 0.25, "vignette": False, "speed": 1.0, "denoise_audio": True},
    "technology": {"label": "Technology", "desc": "Cool grade, crisp sharpening, highlight-box captions.",
                   "caption_style": "podcast_highlight", "zoom": "slow_push", "grade": "cool", "sharpen": 0.5, "remove_silence": True, "fade": 0.2, "vignette": False, "speed": 1.0, "denoise_audio": True},
    "luxury": {"label": "Luxury Lifestyle", "desc": "Cinematic grade, vignette, slow push, long fades, refined subtitles.",
               "caption_style": "cinematic", "zoom": "slow_push", "grade": "cinematic", "sharpen": 0.2, "remove_silence": False, "fade": 0.6, "vignette": True, "speed": 1.0, "denoise_audio": False},
    "minimal": {"label": "Minimal Professional", "desc": "No effects beyond reframing, clean white captions, natural audio levels.",
                "caption_style": "minimal_white", "zoom": "none", "grade": "clean", "sharpen": 0.0, "remove_silence": False, "fade": 0.15, "vignette": False, "speed": 1.0, "denoise_audio": False},
    "fast_action": {"label": "Fast-Paced Action", "desc": "10% speed-up, jump cuts, punch-ins, vivid grade, bold captions.",
                    "caption_style": "bold_viral", "zoom": "punch_in", "grade": "vivid", "sharpen": 0.5, "remove_silence": True, "fade": 0.08, "vignette": False, "speed": 1.1, "denoise_audio": True},
    "interview": {"label": "Social Media Interview", "desc": "Speaker-focused edit, warm grade, highlight-box captions, tightened pauses.",
                  "caption_style": "podcast_highlight", "zoom": "none", "grade": "warm", "sharpen": 0.3, "remove_silence": True, "fade": 0.2, "vignette": False, "speed": 1.0, "denoise_audio": True},
}

GRADES = {
    "clean": [],
    "warm": ["colorbalance=rs=0.06:gs=0.01:bs=-0.06:rm=0.04:bm=-0.04"],
    "cool": ["colorbalance=rs=-0.05:bs=0.07:bm=0.04"],
    "cinematic": ["colorbalance=rs=-0.05:bs=0.07:rh=0.06:bh=-0.06", "eq=contrast=1.07:saturation=0.9"],
    "vivid": ["eq=saturation=1.25:contrast=1.05"],
    "bw": ["hue=s=0", "eq=contrast=1.1"],
}

QUALITY = {"fast": ("veryfast", 24), "balanced": ("veryfast", 20), "high": ("medium", 18), "max": ("slow", 16)}
HW = {"nvenc": "h264_nvenc", "qsv": "h264_qsv", "amf": "h264_amf"}


def default_spec(clip, preset_key=None, overrides=None):
    preset_key = preset_key if preset_key in EDIT_PRESETS else (get_setting("default_edit_preset") or "viral_podcast")
    p = EDIT_PRESETS[preset_key]
    spec = {
        "preset": preset_key, "start": clip.start, "end": clip.end, "speed": p["speed"],
        "reframe": p.get("reframe") or default_reframe(), "resolution": get_setting("default_resolution") or "1080x1920",
        "fps": int(get_setting("default_fps") or 30), "quality": get_setting("default_quality") or "balanced",
        "captions": {"enabled": True, "style": p["caption_style"], "position": "auto", "font_scale": 1.0,
                     "highlight": None, "overrides": None},
        "hook_overlay": {"enabled": False, "text": clip.hook or ""},
        "color": {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "gamma": 1.0, "grade": p["grade"]},
        "effects": {"zoom": p["zoom"], "vignette": p["vignette"], "sharpen": p["sharpen"], "denoise": 0},
        "audio": {"normalize": True, "denoise": p["denoise_audio"], "volume": 1.0, "fade_in": 0.08, "fade_out": 0.25,
                  "remove_silence": p["remove_silence"], "music": None},
        "transition": {"in": "fade" if p["fade"] >= 0.2 else "none", "out": "fade", "duration": p["fade"]},
    }
    if overrides:
        deep_merge(spec, overrides)
    return spec


def apply_preset(spec, preset_key):
    p = EDIT_PRESETS[preset_key]
    spec = copy.deepcopy(spec)
    spec["preset"] = preset_key
    spec["speed"] = p["speed"]
    spec["reframe"] = p.get("reframe") or spec.get("reframe") or default_reframe()
    spec["captions"]["style"] = p["caption_style"]
    spec["color"]["grade"] = p["grade"]
    spec["effects"].update({"zoom": p["zoom"], "vignette": p["vignette"], "sharpen": p["sharpen"]})
    spec["audio"].update({"remove_silence": p["remove_silence"], "denoise": p["denoise_audio"]})
    spec["transition"].update({"in": "fade" if p["fade"] >= 0.2 else "none", "duration": p["fade"]})
    return spec


def deep_merge(base, extra):
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def validate_spec(spec, source_duration):
    s, e = float(spec["start"]), float(spec["end"])
    if s < 0 or e <= s:
        raise JobFailed("Invalid clip range: end must be after start.")
    if source_duration and e > source_duration + 0.5:
        raise JobFailed("Clip end is beyond the end of the source video.")
    out_len = (e - s) / max(0.25, float(spec.get("speed", 1)))
    if out_len > 180.5 and not spec.get("allow_long"):
        raise JobFailed(f"Output would be {out_len:.0f}s. YouTube Shorts can be at most 3 minutes — shorten the clip or raise speed.")
    speed = float(spec.get("speed", 1))
    if not 0.5 <= speed <= 2.0:
        raise JobFailed("Speed must be between 0.5x and 2x.")


def _even(x):
    return int(x) // 2 * 2


def _face_crop_expr(track, W, cw, dur):
    """Smoothed, piecewise-linear crop x(t) that follows the main face."""
    if not track:
        return None
    xs, last = [], None
    known = [x for _, x in track if x is not None]
    if not known:
        return None
    default = sum(known) / len(known)
    for t, x in track:
        last = x if x is not None else (last if last is not None else default)
        xs.append((t, last))
    sm = []  # moving average (window 5s) for smooth, non-jittery pans
    for i, (t, _) in enumerate(xs):
        win = [v for _, v in xs[max(0, i - 2): i + 3]]
        sm.append((t, sum(win) / len(win)))
    step = max(1, math.ceil(len(sm) / 50))
    keys = sm[::step]
    if keys[-1][0] < sm[-1][0]:
        keys.append(sm[-1])
    maxx = W - cw

    def px(v):
        return round(min(max(v * W - cw / 2, 0), maxx), 1)
    if len(keys) == 1 or max(px(v) for _, v in keys) - min(px(v) for _, v in keys) < 8:
        return str(px(keys[0][1]))
    expr = str(px(keys[-1][1]))
    for (t0, v0), (t1, v1) in reversed(list(zip(keys, keys[1:]))):
        x0, x1 = px(v0), px(v1)
        span = max(0.01, t1 - t0)
        expr = f"if(lt(t,{t1}),{x0}+({x1}-{x0})*(t-{t0})/{span},{expr})"
    return expr


def build_filters(spec, src_w, src_h, track, keep_rel, out_dur, has_audio, ass_name=None, music=False, fps=30):
    OW, OH = [int(v) for v in spec["resolution"].split("x")]
    mode = spec.get("reframe") if spec.get("reframe") in FRAMING else "blur"
    vf, graph = [f"fps={fps}"], []
    target_ratio = OW / OH
    src_ratio = src_w / max(1, src_h)
    eff = spec["effects"]
    detail = []  # denoise + sharpen (applied to the picture only, not the blurred background)
    if float(eff.get("denoise") or 0) > 0:
        d = min(1.0, float(eff["denoise"]))
        detail.append(f"hqdn3d={2 * d:.2f}:{2 * d:.2f}:{6 * d:.2f}:{6 * d:.2f}")
    if float(eff.get("sharpen") or 0) > 0:
        detail.append(f"unsharp=5:5:{min(1.2, float(eff['sharpen'])):.2f}:5:5:0")
    cut = []
    if keep_rel:
        sel = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in keep_rel)
        cut.append(f"select='{sel}',setpts=N/({fps}*TB)")
    fit = f"scale={OW}:{OH}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
    if mode == "blur":
        # Full screen Short without cropping: the WHOLE video is scaled to the frame width and placed
        # in the middle; a blurred, zoomed copy of the same video fills the rest of the 9:16 screen.
        bw, bh = _even(OW / 4), _even(OH / 4)  # blur at quarter size: same look, far less CPU
        graph.append(f"[0:v]{','.join([f'fps={fps}'] + cut)},split[bgsrc][fgsrc]")
        graph.append(f"[bgsrc]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
                     f"boxblur=10:3,scale={OW}:{OH},setsar=1,eq=brightness=-0.1:saturation=1.1[bg]")
        graph.append(f"[fgsrc]{','.join([fit, 'setsar=1'] + detail)}[fg]")
        graph.append("[bg][fg]overlay=(W-w)/2:(H-h)/2[base]")
        vf, base_label = [], "[base]"
    else:
        base_label = "[0:v]"
        if mode == "fit":
            vf.append(f"{fit},pad={OW}:{OH}:(ow-iw)/2:(oh-ih)/2:black,setsar=1")
        elif src_ratio > target_ratio + 0.01:
            cw = _even(src_h * target_ratio)
            xexpr = _face_crop_expr(track, src_w, cw, out_dur) if mode == "face" else None
            xexpr = xexpr or str((src_w - cw) // 2)
            vf.append(f"crop={cw}:{_even(src_h)}:'{xexpr}':0")
            vf.append(f"scale={OW}:{OH}:flags=lanczos")
        else:
            vf.append(f"scale={OW}:{OH}:force_original_aspect_ratio=increase:flags=lanczos,crop={OW}:{OH}")
        vf += cut
    # Zoom always crops the edges, so it is only used with the crop framings.
    zoom = "none" if mode in FULL_FRAME_MODES else eff.get("zoom", "none")
    if zoom != "none":
        if zoom == "slow_push":
            z = f"(1+0.08*min(t/{max(out_dur, 1):.2f},1))"
        else:
            z = "(1+0.09*mod(floor(t/3.5),2))"
        vf.append(f"scale=w='trunc({OW}*{z}/2)*2':h='trunc({OH}*{z}/2)*2':eval=frame,crop={OW}:{OH}")
    c = spec["color"]
    b, ct, sa, g = (float(c.get(k, d)) for k, d in (("brightness", 0), ("contrast", 1), ("saturation", 1), ("gamma", 1)))
    b, ct, sa, g = max(-0.3, min(0.3, b)), max(0.6, min(1.6, ct)), max(0, min(2.0, sa)), max(0.6, min(1.6, g))
    if (b, ct, sa, g) != (0, 1, 1, 1):
        vf.append(f"eq=brightness={b}:contrast={ct}:saturation={sa}:gamma={g}")
    vf += GRADES.get(c.get("grade", "clean"), [])
    if mode != "blur":
        vf += detail
    if eff.get("vignette"):
        vf.append("vignette=PI/5")
    speed = float(spec.get("speed", 1))
    if abs(speed - 1) > 0.001:
        vf.append(f"setpts=PTS/{speed}")
    if ass_name:
        vf.append(f"ass={ass_name}")
    tr = spec.get("transition", {})
    fd = min(float(tr.get("duration") or 0.2), max(0.05, out_dur / 4))
    if tr.get("in") == "fade":
        vf.append(f"fade=t=in:st=0:d={fd:.2f}")
    if tr.get("out") == "fade":
        vf.append(f"fade=t=out:st={max(0, out_dur - fd):.2f}:d={fd:.2f}")
    vf.append("format=yuv420p")
    graph.append(f"{base_label}{','.join(vf)}[vout]" if vf else f"{base_label}null[vout]")

    if has_audio:
        af = []
        if keep_rel:
            sel = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in keep_rel)
            af.append(f"aselect='{sel}',asetpts=N/SR/TB")
        if abs(speed - 1) > 0.001:
            af.append(f"atempo={speed}")
        a = spec["audio"]
        if a.get("denoise"):
            af += ["highpass=f=70", "afftdn=nr=10:nf=-40"]
        if a.get("normalize", True):
            af.append("loudnorm=I=-14:TP=-1.5:LRA=11")
        vol = max(0.0, min(2.5, float(a.get("volume", 1))))
        if abs(vol - 1) > 0.001:
            af.append(f"volume={vol}")
        if float(a.get("fade_in") or 0) > 0:
            af.append(f"afade=t=in:st=0:d={float(a['fade_in']):.2f}")
        if float(a.get("fade_out") or 0) > 0:
            af.append(f"afade=t=out:st={max(0, out_dur - float(a['fade_out'])):.2f}:d={float(a['fade_out']):.2f}")
        af.append("aresample=48000")
        if music:
            mv = max(0.0, min(1.0, float((a.get("music") or {}).get("volume", 0.18))))
            graph.append(f"[0:a]{','.join(af)},asplit[voice][key]")
            graph.append(f"[1:a]volume={mv},afade=t=out:st={max(0, out_dur - 1.2):.2f}:d=1.2,aresample=48000[mus]")
            graph.append("[mus][key]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=350[ducked]")
            graph.append("[voice][ducked]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]")
        else:
            graph.append(f"[0:a]{','.join(af)}[aout]")
    return ";".join(graph)


def encoder_args(quality, preview=False):
    preset, crf = QUALITY.get(quality, QUALITY["balanced"])
    if preview:
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"]
    hw = get_setting("hw_encoder") or "none"
    enc = HW.get(hw)
    if enc and enc in media.caps()["encoders"]:
        if enc == "h264_nvenc":
            return ["-c:v", enc, "-preset", "p5", "-cq", str(crf + 1), "-b:v", "0"]
        if enc == "h264_qsv":
            return ["-c:v", enc, "-global_quality", str(crf + 1)]
        return ["-c:v", enc, "-quality", "quality", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf + 2)]
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high"]


def render_clip(clip, spec, ctx=None, preview=False, pct=(5, 95)):
    """Render a clip according to its edit spec. Returns output path and metadata."""
    media.require_ffmpeg()
    src = clip.source
    if not src or not src.path or not os.path.exists(src.path):
        raise JobFailed("The original source video for this clip is missing from storage. Re-import it.")
    validate_spec(spec, src.duration)
    a = an.load(src.analysis_path) if src.analysis_path else {}
    a = a or {}
    start, end = float(spec["start"]), float(spec["end"])
    seg = end - start
    speed = float(spec.get("speed", 1))
    fps = int(spec.get("fps") or 30)
    keep_rel = None
    log = (lambda m: ctx.log(m)) if ctx else (lambda m: None)
    if spec["audio"].get("remove_silence") and a.get("silences"):
        keep_abs = an.speech_intervals(a["silences"], start, end)
        if keep_abs and sum(e - s for s, e in keep_abs) < seg - 0.3:
            keep_rel = [[round(s - start, 3), round(e - start, 3)] for s, e in keep_abs]
            log(f"Silence removal keeps {len(keep_rel)} segment(s), cutting {seg - sum(e - s for s, e in keep_rel):.1f}s")
    kept = sum(e - s for s, e in keep_rel) if keep_rel else seg
    out_dur = kept / speed
    use_src = src.path
    sw, sh = src.width, src.height
    if preview:
        spec = copy.deepcopy(spec)
        spec["resolution"] = "540x960"
        if src.proxy_path and os.path.exists(src.proxy_path):
            use_src = src.proxy_path
            sh = 480
            sw = _even(480 * src.width / max(1, src.height))
    track = an.face_track(a, start, end) if spec.get("reframe") == "face" else None
    if spec.get("reframe") == "face" and not (a.get("visual") or {}).get("faces_available"):
        log("Face tracking unavailable (OpenCV not installed or video not analyzed) — using centre crop.")
    transcript = load_transcript(src.transcript_path) if src.transcript_path else None
    OW, OH = [int(v) for v in spec["resolution"].split("x")]
    full_frame = (spec.get("reframe") if spec.get("reframe") in FRAMING else "blur") in FULL_FRAME_MODES
    if full_frame:
        log("Framing: full video, nothing cropped" + (" (blurred background fills the 9:16 screen)" if spec.get("reframe") != "fit" else ""))
        if (spec.get("effects") or {}).get("zoom", "none") != "none":
            log("Zoom effect skipped: zooming would cut off the edges of the full video.")
    # height the full video takes up inside the 9:16 frame (empty bands above/below hold captions)
    fg_h = OH if not full_frame else min(OH, OW * (src.height or OH) / max(1, src.width or OW))
    tmp = tempfile.mkdtemp(prefix="elex_render_", dir=str(storage("temporary")))
    try:
        ass_name = None
        cue_list = []
        capspec = spec.get("captions") or {}
        st = cap.CAPTION_STYLES.get(capspec.get("style") or "bold_viral", cap.CAPTION_STYLES["bold_viral"])
        if capspec.get("enabled"):
            if capspec.get("overrides"):
                cue_list = cap.cues_from_overrides(capspec["overrides"], start, keep_rel, speed, st["wpl"], st.get("upper"))
            elif transcript:
                words = words_in_range(transcript, start, end)
                cue_list = cap.build_cues(words, start, end, keep_rel, speed, st["wpl"], st.get("upper"))
            else:
                log("Captions requested but no transcript is available — rendering without captions.")
        hook = spec.get("hook_overlay") or {}
        hook_text = hook.get("text") if hook.get("enabled") and hook.get("text") else None
        if cue_list or hook_text:
            if "ass" not in media.caps()["filters"]:
                log("Your FFmpeg build has no libass ('ass' filter); captions exported as SRT/VTT only.")
            else:
                position = capspec.get("position") or "auto"
                if position == "auto" and fg_h < OH * 0.8:
                    position = "lower"  # full video sits in the middle: captions go in the band below it
                elif position == "auto":
                    faces = (a.get("visual") or {}).get("faces") or []
                    ys = [f[0][1] for f in faces[int(start):int(end) + 1] if f]
                    position = "upper" if ys and sum(ys) / len(ys) > 0.62 else "lower"
                ass = cap.to_ass(cue_list, capspec.get("style") or "bold_viral", position,
                                 capspec.get("font_scale", 1.0), capspec.get("highlight"), hook_text,
                                 # caption sizes are designed for a 1080-wide canvas; libass scales
                                 # them to the real output, so 720p and 4K keep the same layout
                                 width=1080, height=round(1080 * OH / OW))
                with open(os.path.join(tmp, "cap.ass"), "w", encoding="utf-8") as fh:
                    fh.write(ass)
                ass_name = "cap.ass"
        music = (spec["audio"].get("music") or {})
        music_path = music.get("path") if music.get("enabled") else None
        if music_path and not os.path.exists(music_path):
            log("Background music file is missing — rendering without music.")
            music_path = None
        has_audio = bool(src.acodec)
        graph = build_filters(spec, sw, sh, track, keep_rel, out_dur, has_audio, ass_name, bool(music_path and has_audio), fps)
        out_name = f"clip_{clip.id}{'_preview' if preview else ''}.mp4"
        out_tmp = os.path.join(tmp, out_name)
        args = ["-ss", f"{start:.3f}", "-t", f"{seg:.3f}", "-i", os.path.abspath(use_src)]
        if music_path and has_audio:
            args += ["-stream_loop", "-1", "-i", os.path.abspath(music_path)]
        args += ["-filter_complex", graph, "-map", "[vout]"]
        if has_audio:
            args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        else:
            args += ["-an"]
        args += encoder_args(spec.get("quality", "balanced"), preview)
        args += ["-r", str(fps), "-t", f"{out_dur:.3f}", "-movflags", "+faststart", out_tmp]
        log(f"Rendering {out_dur:.1f}s at {spec['resolution']} ({'preview' if preview else spec.get('quality')})")
        media.run_ffmpeg(args, ctx, out_dur, pct, "Rendering Short", cwd=tmp)
        final_dir = storage("renders")
        final = str(final_dir / out_name)
        shutil.move(out_tmp, final)
        info = media.summarize_probe(media.probe(final))
        if info["duration"] < min(1.0, out_dur * 0.5):
            raise JobFailed("Rendered file is unexpectedly short; the render did not complete correctly.")
        # sidecar caption files for export
        if cue_list and not preview:
            cdir = storage("captions")
            with open(cdir / f"clip_{clip.id}.srt", "w", encoding="utf-8") as fh:
                fh.write(cap.to_srt(cue_list))
            with open(cdir / f"clip_{clip.id}.vtt", "w", encoding="utf-8") as fh:
                fh.write(cap.to_vtt(cue_list))
        return final, {"duration": info["duration"], "width": info["width"], "height": info["height"],
                       "size": info["size"], "vcodec": info["vcodec"], "acodec": info["acodec"],
                       "captions": len(cue_list), "silence_cut_s": round(seg - kept, 2),
                       "approx_word_timing": any(w.get("approx") for c in cue_list for w in c["words"])}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ enhancement
ENH_PRESETS = {
    "fast_preview": {"label": "Fast Preview", "desc": "First 8 seconds, quick encode — check settings before a full render.",
                     "quality": "fast", "preview_seconds": 8},
    "balanced": {"label": "Balanced", "desc": "Good quality at reasonable speed.", "quality": "balanced"},
    "high": {"label": "High Quality", "desc": "Slower encode, higher bitrate.", "quality": "high"},
    "max": {"label": "Maximum Available Quality", "desc": "Slowest encode, best compression quality, NLMeans denoise when selected.",
            "quality": "max"},
}


def enhancement_filters(opts, src_h):
    f, af = [], []
    caps_f = media.caps()["filters"]
    if opts.get("stabilize"):
        f.append("deshake")
    if opts.get("auto_levels") and "normalize" in caps_f:
        f.append("normalize=blackpt=black:whitept=white:smoothing=24:independence=0.3:strength=0.6")
    temp = int(opts.get("temperature") or 6500)
    if temp != 6500:
        if "colortemperature" in caps_f:
            f.append(f"colortemperature=temperature={max(3000, min(10000, temp))}:mix=0.6")
        else:
            shift = (temp - 6500) / 3500 * 0.08
            f.append(f"colorbalance=rm={-shift:.3f}:bm={shift:.3f}")
    b = max(-0.25, min(0.25, float(opts.get("brightness") or 0)))
    c = max(0.7, min(1.5, float(opts.get("contrast") or 1)))
    s = max(0.0, min(1.8, float(opts.get("saturation") or 1)))
    g = max(0.7, min(1.4, float(opts.get("gamma") or 1)))
    if (b, c, s, g) != (0, 1, 1, 1):
        f.append(f"eq=brightness={b}:contrast={c}:saturation={s}:gamma={g}")
    f += GRADES.get(opts.get("grade") or "clean", [])
    dn = max(0.0, min(1.0, float(opts.get("denoise") or 0)))
    if dn > 0:
        if opts.get("quality") == "max" and "nlmeans" in caps_f:
            f.append(f"nlmeans=s={1 + 3 * dn:.1f}:p=7:r=9")
        else:
            f.append(f"hqdn3d={2.5 * dn:.2f}:{2 * dn:.2f}:{6 * dn:.2f}:{5 * dn:.2f}")
    sh = max(0.0, min(1.0, float(opts.get("sharpen") or 0)))
    if sh > 0:  # capped to avoid halos / over-sharpened skin
        f.append(f"cas=strength={0.6 * sh:.2f}" if "cas" in caps_f else f"unsharp=5:5:{0.9 * sh:.2f}")
    target_h = int(opts.get("target_height") or 0)
    if target_h and target_h != src_h:
        f.append(f"scale=-2:{target_h}:flags=lanczos")
    if opts.get("fps"):
        f.append(f"fps={int(opts['fps'])}")
    f.append("format=yuv420p")
    if opts.get("audio_denoise"):
        af += ["highpass=f=70", "afftdn=nr=12:nf=-40"]
    if opts.get("audio_normalize", True):
        af.append("loudnorm=I=-14:TP=-1.5:LRA=11")
    return f, af


def estimate_cost(duration, width, height, opts):
    px = (width or 1920) * (height or 1080) / (1920 * 1080)
    factor = {"fast": 0.25, "balanced": 0.45, "high": 1.1, "max": 2.4}.get(opts.get("quality", "balanced"), 0.5)
    if opts.get("stabilize"):
        factor += 0.4
    if float(opts.get("denoise") or 0) > 0:
        factor += 0.8 if opts.get("quality") == "max" else 0.25
    th = int(opts.get("target_height") or 0)
    if th and height:
        px *= max(1, (th / height) ** 2) * 0.8
    secs = duration * px * factor
    return {"estimated_seconds": round(secs), "basis": "Rough estimate for a typical 4-core CPU; actual time depends on your hardware."}


def run_enhancement(input_path, out_path, opts, duration, src_h, has_audio, ctx=None, start=0.0):
    media.require_ffmpeg()
    vf, af = enhancement_filters(opts, src_h)
    preset = ENH_PRESETS.get(opts.get("preset", "balanced"), ENH_PRESETS["balanced"])
    length = min(duration - start, preset.get("preview_seconds") or duration)
    args = []
    if start or preset.get("preview_seconds"):
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", os.path.abspath(input_path), "-t", f"{length:.3f}", "-map", "0:v:0", "-vf", ",".join(vf)]
    if has_audio:
        args += ["-map", "0:a:0"]
        args += (["-af", ",".join(af)] if af else []) + ["-c:a", "aac", "-b:a", "192k"]
    args += encoder_args(preset["quality"]) + ["-movflags", "+faststart", out_path]
    media.run_ffmpeg(args, ctx, length, (5, 95), "Enhancing video")
    return length
