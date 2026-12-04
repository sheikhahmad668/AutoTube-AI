"""FFmpeg / FFprobe wrappers. Every subprocess call uses an argument list (never
a shell string), so filenames cannot inject commands."""
import json
import os
import re
import shutil
import subprocess
from functools import lru_cache

from flask import current_app

from ..jobs import JobCancelled, JobFailed

CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def ffmpeg_bin():
    return current_app.config.get("FFMPEG_PATH", "ffmpeg")


def ffprobe_bin():
    return current_app.config.get("FFPROBE_PATH", "ffprobe")


def tool_available(binary):
    return shutil.which(binary) is not None or os.path.isfile(binary)


def require_ffmpeg():
    if not tool_available(ffmpeg_bin()) or not tool_available(ffprobe_bin()):
        raise JobFailed("FFmpeg/FFprobe was not found. Install FFmpeg and add it to PATH "
                        "(or set FFMPEG_PATH and FFPROBE_PATH in .env), then retry. Your original media is unchanged.")


@lru_cache(maxsize=8)
def ffmpeg_capabilities(binary):
    caps = {"version": None, "encoders": [], "filters": []}
    try:
        out = subprocess.run([binary, "-hide_banner", "-version"], capture_output=True, text=True, timeout=10,
                             creationflags=CREATE_FLAGS).stdout
        caps["version"] = out.splitlines()[0] if out else None
        enc = subprocess.run([binary, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10,
                             creationflags=CREATE_FLAGS).stdout
        caps["encoders"] = [e for e in ("libx264", "h264_nvenc", "h264_qsv", "h264_amf", "aac") if f" {e} " in enc]
        flt = subprocess.run([binary, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=10,
                             creationflags=CREATE_FLAGS).stdout
        caps["filters"] = [f for f in ("subtitles", "ass", "loudnorm", "afftdn", "deshake", "vidstabdetect",
                                       "colortemperature", "cas", "nlmeans", "hqdn3d", "unsharp", "vignette",
                                       "drawtext", "showwavespic", "normalize")
                           if re.search(rf"\s{f}\s", flt)]
    except Exception:
        pass
    return caps


def caps():
    return ffmpeg_capabilities(ffmpeg_bin())


def probe(path):
    try:
        res = subprocess.run(
            [ffprobe_bin(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120, creationflags=CREATE_FLAGS)
    except FileNotFoundError as exc:
        raise JobFailed("FFprobe is not installed or not on PATH.") from exc
    if res.returncode != 0:
        raise JobFailed(f"FFprobe could not read this file — it may be corrupted or not a video. Details: "
                        f"{res.stderr.strip()[:300]}")
    return json.loads(res.stdout or "{}")


def _fps(rate):
    try:
        n, d = rate.split("/")
        return round(float(n) / float(d), 3) if float(d) else None
    except Exception:
        return None


def summarize_probe(info):
    streams = info.get("streams", [])
    fmt = info.get("format", {})
    v = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    width = v.get("width") if v else None
    height = v.get("height") if v else None
    rotate = 0
    if v:
        rotate = int((v.get("tags") or {}).get("rotate", 0) or 0)
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rotate = int(sd["rotation"])
    if abs(rotate) in (90, 270) and width and height:
        width, height = height, width
    duration = float(fmt.get("duration") or (v or {}).get("duration") or 0)
    return {
        "duration": duration, "width": width, "height": height,
        "fps": _fps((v or {}).get("avg_frame_rate") or (v or {}).get("r_frame_rate") or "0/1"),
        "vcodec": (v or {}).get("codec_name"), "acodec": audios[0].get("codec_name") if audios else None,
        "audio_tracks": len(audios), "container": fmt.get("format_name"), "size": int(fmt.get("size") or 0),
        "bit_rate": int(fmt.get("bit_rate") or 0), "title": (fmt.get("tags") or {}).get("title"),
        "has_video": v is not None, "has_audio": bool(audios),
    }


SUPPORTED_VCODECS = {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "prores", "mjpeg", "mpeg2video", "dnxhd", "h263"}


def validate(summary, size_bytes, free_bytes):
    errors, warnings = [], []
    if not summary["has_video"]:
        errors.append("No video stream was found in this file.")
    if summary["duration"] <= 0:
        errors.append("The file reports zero duration — it is probably truncated or corrupted.")
    if summary["vcodec"] and summary["vcodec"] not in SUPPORTED_VCODECS:
        warnings.append(f"Video codec '{summary['vcodec']}' is unusual; processing will be attempted but may fail.")
    if not summary["has_audio"]:
        warnings.append("No audio track — transcription, captions and audio-based clip scoring will be unavailable.")
    if summary["duration"] and summary["duration"] < 20:
        warnings.append("This video is shorter than 20 seconds; there is little material to cut Shorts from.")
    if free_bytes < size_bytes * 3:
        warnings.append("Free disk space is low relative to this file; rendering may fail.")
    if summary["width"] and summary["height"] and summary["width"] * summary["height"] > 4096 * 2160:
        warnings.append("Resolution above 4K — processing will be slow.")
    return errors, warnings


_TIME_RE = re.compile(r"out_time_(?:us|ms)=(\d+)")


def run_ffmpeg(args, ctx=None, duration=None, pct_range=(0, 100), label="Processing", timeout=None, cwd=None,
               loglevel="error"):
    """Run ffmpeg with machine-readable progress. Returns stderr text.
    Raises JobFailed with an explanation on error."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-y", "-nostdin", "-progress", "pipe:1", "-nostats", "-loglevel", loglevel] + \
        [str(a) for a in args]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", cwd=cwd, creationflags=CREATE_FLAGS)
    except FileNotFoundError as exc:
        raise JobFailed("FFmpeg is not installed or not on PATH.") from exc
    if ctx:
        ctx.proc = proc
    lo, hi = pct_range
    import threading
    err_chunks = []
    t = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)
    t.start()
    try:
        for line in proc.stdout:
            m = _TIME_RE.match(line.strip())
            if m and ctx and duration:
                secs = int(m.group(1)) / 1_000_000
                pct = lo + (hi - lo) * min(1.0, secs / duration)
                ctx.progress(pct, f"{label}: {secs:,.0f}s of {duration:,.0f}s")
                if ctx.cancelled():
                    proc.kill()
                    raise JobCancelled()
        proc.wait(timeout=timeout)
    finally:
        t.join(timeout=5)
        if ctx:
            ctx.proc = None
    if ctx and ctx.cancelled():
        raise JobCancelled()
    err = "".join(err_chunks)
    if proc.returncode != 0:
        raise JobFailed(f"{label} failed — FFmpeg reported: {explain_ffmpeg_error(err.strip())} "
                        f"The original media is unchanged.")
    return err


def explain_ffmpeg_error(err):
    low = err.lower()
    if "no space left" in low:
        return "the disk is full."
    if "invalid data found" in low or "moov atom not found" in low:
        return "the source file is corrupted or incomplete."
    if "decoder" in low and "not found" in low:
        return "a codec in this file is not supported by your FFmpeg build."
    if "no such filter" in low:
        return f"your FFmpeg build is missing a required filter ({err[-200:]})."
    if "unknown encoder" in low:
        return "the selected encoder is not available in your FFmpeg build (check Settings > Video > Hardware acceleration)."
    tail = err.splitlines()[-3:] if err else ["unknown error"]
    return " / ".join(tail)[:400]


def extract_frame(src, at, out, width=480):
    run_ffmpeg(["-ss", f"{max(0, at):.3f}", "-i", src, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", out],
               label="Thumbnail")
    return out


def make_proxy(src, out, duration, ctx=None, pct_range=(0, 100)):
    """480p H.264 proxy for fast in-browser preview and analysis."""
    run_ffmpeg(["-i", src, "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:480", "-c:v", "libx264",
                "-preset", "superfast", "-crf", "28", "-g", "48", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
                "-movflags", "+faststart", out], ctx, duration, pct_range, "Creating preview proxy")
    return out


def make_waveform(src, out, start=None, length=None):
    args = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", src]
    if length is not None:
        args += ["-t", f"{length:.3f}"]
    args += ["-filter_complex", "aformat=channel_layouts=mono,showwavespic=s=1600x120:colors=#8b7cff",
             "-frames:v", "1", out]
    run_ffmpeg(args, label="Waveform")
    return out


def extract_audio(src, out, start=None, length=None, rate=16000, codec="pcm_s16le"):
    args = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", src]
    if length is not None:
        args += ["-t", f"{length:.3f}"]
    args += ["-vn", "-ac", "1", "-ar", str(rate)]
    if codec == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", "48k"]
    else:
        args += ["-c:a", codec]
    run_ffmpeg(args + [out], label="Extracting audio")
    return out
