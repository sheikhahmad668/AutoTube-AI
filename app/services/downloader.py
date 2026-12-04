"""YouTube link import (yt-dlp).

Downloads the best available original streams (up to 4K/8K, HDR and high frame
rates when present) and merges them losslessly with FFmpeg — no re-encoding.
Only YouTube URLs are accepted (SSRF protection); the user must confirm they own
the video or have permission to reuse it, and ELEX shows ownership / Creative
Commons hints from the video's metadata before downloading."""
import os
import re
import time
from urllib.parse import parse_qs, urlparse

from ..jobs import JobCancelled, JobFailed
from . import media

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
                 "www.youtube-nocookie.com", "youtube-nocookie.com"}
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def available():
    try:
        import yt_dlp  # noqa: F401
        return True
    except Exception:
        return False


def status():
    out = {"installed": available(), "version": None, "js_runtime": None}
    if out["installed"]:
        import yt_dlp
        out["version"] = yt_dlp.version.__version__
        try:
            from yt_dlp.utils._jsruntime import DenoJsRuntime
            info = DenoJsRuntime().info
            out["js_runtime"] = f"deno {info.version}" if info else None
        except Exception:
            out["js_runtime"] = None
    return out


def normalize_url(url):
    """Return (canonical_watch_url, video_id) for a single YouTube video, else raise ValueError."""
    url = (url or "").strip()
    if not url:
        raise ValueError("Paste a YouTube video link.")
    if _ID_RE.match(url):
        return f"https://www.youtube.com/watch?v={url}", url
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise ValueError("Only YouTube links are supported (youtube.com or youtu.be).")
    vid = None
    if host == "youtu.be":
        vid = p.path.strip("/").split("/")[0]
    elif p.path == "/watch":
        vid = (parse_qs(p.query).get("v") or [None])[0]
    else:
        m = re.match(r"^/(?:shorts|live|embed|v)/([^/?#]+)", p.path)
        if m:
            vid = m.group(1)
    if not vid or not _ID_RE.match(vid):
        if "list" in parse_qs(p.query):
            raise ValueError("That's a playlist link. Open one video from it and paste that video's link.")
        raise ValueError("That doesn't look like a link to a single YouTube video.")
    return f"https://www.youtube.com/watch?v={vid}", vid


def explain_error(exc):
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    low = msg.lower()
    if "sign in to confirm" in low or "not a bot" in low:
        return ("YouTube asked for a sign-in to confirm you're not a bot. Wait a few minutes and try again; "
                "if it keeps happening, restart ELEX (it updates the downloader on start).")
    if "private video" in low:
        return "This video is private. Make it unlisted or public, or download it from YouTube Studio and upload the file."
    if "members-only" in low or "join this channel" in low:
        return "This is a members-only video and can't be imported by link."
    if "age" in low and ("restricted" in low or "confirm your age" in low):
        return "This video is age-restricted and needs a signed-in account; download it from YouTube Studio if it's yours."
    if "drm" in low:
        return "This video is DRM-protected and cannot be downloaded."
    if "live event will begin" in low or "is live" in low or "premieres in" in low:
        return "This is a live stream or premiere that hasn't finished. Import it after it ends."
    if "video unavailable" in low or "has been removed" in low:
        return "The video is unavailable (removed, region-blocked or the link is wrong)."
    if "http error 403" in low or "nsig" in low or "signature" in low or "challenge" in low:
        return ("YouTube rejected the download request. The downloader may need an update: close ELEX and run "
                "start_elex.bat again (it updates yt-dlp automatically).")
    if "requested format is not available" in low:
        return "No stream matches the chosen quality. Pick 'Original (best available)'."
    if "getaddrinfo" in low or "timed out" in low or "connection" in low or "network" in low:
        return "Network problem while downloading. Check your internet connection and retry the job — it resumes where it stopped."
    if "no space left" in low:
        return "The disk is full."
    return msg.replace("ERROR: ", "")[:400]


def _ydl(opts):
    from yt_dlp import YoutubeDL
    base = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 30,
            "windowsfilenames": True, "retries": 10, "fragment_retries": 10, "extractor_retries": 3}
    ff = media.ffmpeg_bin()
    if os.path.isabs(ff) and os.path.exists(ff):
        base["ffmpeg_location"] = os.path.dirname(ff)
    base.update(opts)
    return YoutubeDL(base)


def _summarize(info):
    fmts = info.get("formats") or []
    vids = [f for f in fmts if f.get("vcodec") not in (None, "none") and f.get("height")]
    best = max(vids, key=lambda f: (f.get("height") or 0, f.get("fps") or 0), default={})
    heights = sorted({f["height"] for f in vids}, reverse=True)
    auds = [f for f in fmts if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")]
    best_a = max(auds, key=lambda f: f.get("abr") or 0, default={})
    size = (best.get("filesize") or best.get("filesize_approx") or 0) + (best_a.get("filesize") or best_a.get("filesize_approx") or 0)
    lic = info.get("license") or ""
    return {
        "id": info.get("id"), "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
        "channel_id": info.get("channel_id"), "channel_url": info.get("channel_url"),
        "duration": info.get("duration"), "thumbnail": info.get("thumbnail"),
        "upload_date": info.get("upload_date"), "view_count": info.get("view_count"),
        "license": lic or "Standard YouTube License", "creative_commons": "creative commons" in lic.lower(),
        "is_live": bool(info.get("is_live")), "live_status": info.get("live_status"),
        "availability": info.get("availability"), "age_limit": info.get("age_limit") or 0,
        "max_height": best.get("height"), "max_fps": best.get("fps"),
        "hdr": (best.get("dynamic_range") or "SDR") != "SDR", "video_codec": best.get("vcodec"),
        "heights": heights, "estimated_bytes": size or None,
        "webpage_url": info.get("webpage_url") or f"https://www.youtube.com/watch?v={info.get('id')}",
    }


def quality_label(height, fps=None, hdr=False):
    if not height:
        return "unknown"
    name = {4320: "8K", 2160: "4K", 1440: "2K"}.get(height, f"{height}p")
    if name.endswith("K"):
        name += f" ({height}p)"
    if fps and fps > 30:
        name += f" {int(round(fps))}fps"
    return name + (" HDR" if hdr else "")


def inspect(url):
    canonical, vid = normalize_url(url)
    if not available():
        raise JobFailed("The YouTube downloader (yt-dlp) is not installed. Close ELEX and run start_elex.bat again.")
    try:
        with _ydl({"skip_download": True}) as ydl:
            info = ydl.extract_info(canonical, download=False)
    except Exception as exc:
        raise JobFailed(explain_error(exc)) from exc
    s = _summarize(info)
    s["quality_label"] = quality_label(s["max_height"], s["max_fps"], s["hdr"])
    return s


def format_selector(max_height=None):
    """Best video + best audio (original streams, no re-encode), optional height cap.
    The SDR stream at the highest resolution is preferred: HDR sources would look washed out after
    editing for Shorts, and YouTube serves an SDR version at the same resolution."""
    cap = f"[height<={int(max_height)}]" if max_height else ""
    return (f"bv*{cap}[dynamic_range=SDR]+ba/bv*{cap}+ba/b{cap}"
            + ("/bv*+ba/b" if cap else ""))


def download(url, dest_dir, basename, max_height=None, ctx=None, pct=(0, 100)):
    if not available():
        raise JobFailed("The YouTube downloader (yt-dlp) is not installed. Close ELEX and run start_elex.bat again.")
    media.require_ffmpeg()
    canonical, vid = normalize_url(url)
    lo, hi = pct
    state = {"stream": 0, "streams": 1, "last": 0.0}

    def hook(d):
        if ctx and ctx.cancelled():
            raise JobCancelled()
        if d.get("status") == "downloading" and ctx:
            now = time.time()
            if now - state["last"] < 0.8:
                return
            state["last"] = now
            done = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = done / total if total else 0
            fmt = d.get("info_dict") or {}
            kind = "audio" if fmt.get("vcodec") in (None, "none") else f"video {quality_label(fmt.get('height'), fmt.get('fps'))}"
            overall = (state["stream"] + frac) / max(1, state["streams"])
            speed = d.get("speed")
            eta = d.get("eta")
            msg = (f"Downloading {kind}: {frac * 100:.0f}% ({done / 1e6:,.0f} of {total / 1e6:,.0f} MB"
                   + (f", {speed / 1e6:.1f} MB/s" if speed else "") + (f", {int(eta) // 60}:{int(eta) % 60:02d} left" if eta else "") + ")")
            ctx.progress(lo + (hi - lo) * 0.95 * overall, msg)
        elif d.get("status") == "finished":
            state["stream"] = min(state["streams"], state["stream"] + 1)

    def pp_hook(d):
        if ctx and d.get("status") == "started" and d.get("postprocessor") in ("Merger", "FFmpegMerger"):
            ctx.progress(lo + (hi - lo) * 0.96, "Merging original video and audio streams (no re-encoding)", force=True)

    outtmpl = os.path.join(str(dest_dir), f"{basename}.%(ext)s")
    opts = {"format": format_selector(max_height), "outtmpl": outtmpl, "merge_output_format": "mkv",
            "progress_hooks": [hook], "postprocessor_hooks": [pp_hook], "continuedl": True,
            "concurrent_fragment_downloads": 4,
            # Prefer H.264 at the chosen resolution: it decodes many times faster than AV1/VP9 on most PCs,
            # which makes the preview proxy, analysis and every render faster.
            "format_sort": ["res", "fps", "vcodec:h264"]}
    try:
        with _ydl(opts) as ydl:
            info = ydl.extract_info(canonical, download=False)
            if info.get("is_live") or info.get("live_status") in ("is_upcoming", "is_live"):
                raise JobFailed("This is a live stream or upcoming premiere. Import it after it has ended.")
            requested = info.get("requested_formats") or [info]
            state["streams"] = max(1, len(requested))
            if ctx:
                v = next((f for f in requested if f.get("vcodec") not in (None, "none")), {})
                ctx.log(f"Selected {quality_label(v.get('height'), v.get('fps'), (v.get('dynamic_range') or 'SDR') != 'SDR')} "
                        f"[{v.get('vcodec')}] + audio [{next((f.get('acodec') for f in requested if f.get('acodec') not in (None, 'none')), '?')}]")
            info = ydl.process_ie_result(info, download=True)
            path = None
            for item in (info.get("requested_downloads") or []):
                path = item.get("filepath") or path
            path = path or info.get("filepath") or ydl.prepare_filename(info)
    except (JobCancelled, JobFailed):
        raise
    except Exception as exc:
        raise JobFailed(explain_error(exc)) from exc
    if not path or not os.path.exists(path):
        cand = [os.path.join(dest_dir, f) for f in os.listdir(dest_dir) if f.startswith(basename + ".")
                and not f.endswith((".part", ".ytdl", ".temp"))]
        path = max(cand, key=os.path.getsize) if cand else None
    if not path or not os.path.exists(path):
        raise JobFailed("The download finished but the merged video file was not found.")
    return path, _summarize(info)
