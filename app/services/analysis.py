"""Video analysis engine: scene changes, silence, loudness, motion/blank frames,
faces, content understanding and explainable clip-candidate scoring.

All scores are heuristic estimates for decision support. They are not
predictions of views or virality."""
import json
import math
import re
import statistics
import subprocess
from collections import Counter

import numpy as np

from ..jobs import JobFailed
from . import media, textutil

_HERE = __import__("os").path.dirname(__file__)
_YUNET = __import__("os").path.join(_HERE, "face_detection_yunet_2023mar.onnx")
_HAAR = __import__("os").path.join(_HERE, "haarcascade_frontalface_default.xml")


def face_backend():
    """Which face detector this installation can use: 'yunet' (OpenCV DNN, works on OpenCV 4.5.4+ and 5.x),
    'haar' (classic cascade, OpenCV 4.x), or None (OpenCV missing -> centre-crop fallback)."""
    import os
    try:
        import cv2
    except Exception:
        return None
    if hasattr(cv2, "FaceDetectorYN") and os.path.exists(_YUNET):
        try:
            cv2.FaceDetectorYN.create(_YUNET, "", (320, 180), 0.6, 0.3, 20)
            return "yunet"
        except Exception:
            pass
    if hasattr(cv2, "CascadeClassifier"):
        for path in (_HAAR,):
            try:
                if os.path.exists(path) and not cv2.CascadeClassifier(path).empty():
                    return "haar"
            except Exception:
                pass
    return None


def _make_detector(w, h):
    """Returns a function frame_bgr -> list of [cx, cy, wnorm] (normalized), or None.
    A fresh detector per scan keeps concurrent analysis jobs thread-safe."""
    backend = face_backend()
    if backend is None:
        return None
    import cv2
    if backend == "yunet":
        det = cv2.FaceDetectorYN.create(_YUNET, "", (w, h), 0.6, 0.3, 20)

        def detect(frame):
            _, faces = det.detect(frame)
            if faces is None:
                return []
            return [[round((x + fw / 2) / w, 3), round((y + fh / 2) / h, 3), round(fw / w, 3)]
                    for x, y, fw, fh in faces[:, :4].tolist()]
        return detect
    cas = cv2.CascadeClassifier(_HAAR)

    def detect(frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        found = cas.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(int(w * 0.06), int(w * 0.06)))
        return [[round((x + fw / 2) / w, 3), round((y + fh / 2) / h, 3), round(fw / w, 3)] for (x, y, fw, fh) in found]
    return detect


# ------------------------------------------------------------------ signals
def detect_scenes(src, duration, ctx=None, pct=(0, 100), threshold=0.32):
    err = media.run_ffmpeg(["-i", src, "-an", "-vf", f"scale=192:-2,select='gt(scene,{threshold})',showinfo",
                            "-f", "null", "-"], ctx, duration, pct, "Detecting scene changes", loglevel="info")
    times = [float(m) for m in re.findall(r"pts_time:([0-9.]+)", err)]
    return sorted(set(round(t, 2) for t in times))


def detect_silences(src, duration, ctx=None, pct=(0, 100), noise="-35dB", min_d=0.45):
    err = media.run_ffmpeg(["-i", src, "-vn", "-af", f"silencedetect=noise={noise}:d={min_d}", "-f", "null", "-"],
                           ctx, duration, pct, "Detecting silence", loglevel="info")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", err)]
    out = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else duration
        out.append([round(max(0, s), 2), round(e, 2)])
    return out


def loudness_profile(src, duration, window=0.5, rate=8000):
    """RMS level (dBFS) per window, streamed so long videos never load fully into memory."""
    cmd = [media.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", src, "-vn", "-ac", "1",
           "-ar", str(rate), "-f", "s16le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=media.CREATE_FLAGS)
    n = int(rate * window)
    levels, peaks = [], []
    buf = b""
    while True:
        chunk = proc.stdout.read(n * 2 * 64)
        if not chunk:
            break
        buf += chunk
        usable = len(buf) // (n * 2) * (n * 2)
        if usable:
            arr = np.frombuffer(buf[:usable], dtype=np.int16).astype(np.float32).reshape(-1, n) / 32768.0
            rms = np.sqrt(np.mean(arr ** 2, axis=1)) + 1e-9
            levels.extend((20 * np.log10(rms)).round(2).tolist())
            peaks.extend(np.max(np.abs(arr), axis=1).round(4).tolist())
            buf = buf[usable:]
    proc.wait()
    clipped = sum(1 for p in peaks if p >= 0.999)
    return {"window": window, "db": levels, "clipping_windows": clipped}


def visual_profile(src, width, height, duration, ctx=None, pct=(0, 100)):
    """1 frame/sec scan: motion, blank frames, brightness and (if OpenCV is installed) faces."""
    w = 320
    h = max(2, int(round(w * height / max(width, 1) / 2) * 2))
    cmd = [media.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", src, "-an",
           "-vf", f"fps=1,scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=media.CREATE_FLAGS)
    frame_bytes = w * h * 3
    try:
        detect = _make_detector(w, h)
    except Exception:
        detect = None
    motion, blank, faces, luma = [], [], [], []
    prev = None
    i = 0
    while True:
        raw = proc.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break
        bgr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)
        f = (bgr[:, :, 2] * 0.299 + bgr[:, :, 1] * 0.587 + bgr[:, :, 0] * 0.114).astype(np.uint8)
        motion.append(round(float(np.mean(np.abs(f.astype(np.int16) - prev.astype(np.int16)))) if prev is not None else 0.0, 2))
        blank.append(bool(f.mean() < 14 or f.std() < 4))
        luma.append(round(float(f.mean()), 1))
        if detect is not None:
            try:
                fl = detect(np.ascontiguousarray(bgr))
            except Exception:
                fl = []
            faces.append(sorted(fl, key=lambda q: -q[2])[:4])
        else:
            faces.append(None)
        prev = f
        i += 1
        if ctx and i % 15 == 0:
            ctx.progress(pct[0] + (pct[1] - pct[0]) * min(1, i / max(duration, 1)), f"Scanning frames: {i}s of {duration:,.0f}s")
            if ctx.cancelled():
                proc.kill()
                ctx.check()
    proc.wait()
    return {"motion": motion, "blank": blank, "faces": faces, "luma": luma, "faces_available": detect is not None,
            "face_backend": face_backend() if detect is not None else None}



def scan_video(src, width, height, duration, ctx=None, pct=(0, 100), threshold=0.32):
    """Scene changes AND the 1 frame/sec visual scan in ONE decode of the video (previously two full
    passes). Returns (scenes, visual) in the same formats as detect_scenes() / visual_profile()."""
    import threading
    w = 320
    h = max(2, int(round(w * height / max(width, 1) / 2) * 2))
    graph = (f"[0:v]split=2[s][v];[s]scale=192:-2,select='eq(n\\,0)+gt(scene,{threshold})',showinfo[so];"
             f"[v]fps=1,scale={w}:{h},format=bgr24[vo]")
    cmd = [media.ffmpeg_bin(), "-hide_banner", "-nostdin", "-loglevel", "info", "-i", src, "-an",
           "-filter_complex", graph, "-map", "[vo]", "-f", "rawvideo", "pipe:1", "-map", "[so]", "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=media.CREATE_FLAGS)
    if ctx:
        ctx.proc = proc
    err_lines = []

    def _drain():
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace")
            if "pts_time:" in line or len(err_lines) < 400:
                err_lines.append(line)
    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    frame_bytes = w * h * 3
    try:
        detect = _make_detector(w, h)
    except Exception:
        detect = None
    motion, blank, faces, luma = [], [], [], []
    prev = None
    i = 0
    try:
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            bgr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)
            f = (bgr[:, :, 2] * 0.299 + bgr[:, :, 1] * 0.587 + bgr[:, :, 0] * 0.114).astype(np.uint8)
            motion.append(round(float(np.mean(np.abs(f.astype(np.int16) - prev.astype(np.int16)))) if prev is not None else 0.0, 2))
            blank.append(bool(f.mean() < 14 or f.std() < 4))
            luma.append(round(float(f.mean()), 1))
            if detect is not None:
                try:
                    fl = detect(np.ascontiguousarray(bgr))
                except Exception:
                    fl = []
                faces.append(sorted(fl, key=lambda q: -q[2])[:4])
            else:
                faces.append(None)
            prev = f
            i += 1
            if ctx and i % 15 == 0:
                ctx.progress(pct[0] + (pct[1] - pct[0]) * min(1, i / max(duration, 1)),
                             f"Scanning scenes and frames: {i:,}s of {duration:,.0f}s")
                if ctx.cancelled():
                    proc.kill()
                    ctx.check()
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
        t.join(timeout=5)
        if ctx:
            ctx.proc = None
    if proc.returncode != 0 or i == 0:
        raise JobFailed("Combined scene/frame scan failed: " + " / ".join(l.strip() for l in err_lines[-3:])[:400])
    # The first frame is always passed through (eq(n,0)) so the scene output is never empty: FFmpeg 7+
    # fails the whole command when an output receives no packets. Drop that forced frame (output n:0).
    times = []
    for line in err_lines:
        m = re.search(r"\bn:\s*(\d+)\s.*?pts_time:([0-9.]+)", line)
        if m and int(m.group(1)) > 0:
            times.append(float(m.group(2)))
    scenes = sorted(set(round(x, 2) for x in times))
    visual = {"motion": motion, "blank": blank, "faces": faces, "luma": luma, "faces_available": detect is not None,
              "face_backend": face_backend() if detect is not None else None}
    return scenes, visual

# ------------------------------------------------------------------ helpers
def _slice(arr, start, end, per_sec=1.0):
    a, b = int(start * per_sec), max(int(start * per_sec) + 1, int(math.ceil(end * per_sec)))
    return arr[a:b]


def silence_in(silences, start, end):
    total = 0.0
    for s, e in silences:
        ov = min(e, end) - max(s, start)
        if ov > 0:
            total += ov
    return total


def speech_intervals(silences, start, end, min_gap=0.7, pad=0.12):
    """Intervals inside [start,end] that are NOT long silences (used for jump-cut silence removal)."""
    cuts = []
    for s, e in silences:
        if e - s < min_gap:
            continue
        s2, e2 = max(start, s + pad), min(end, e - pad)
        if e2 - s2 > 0.2:
            cuts.append((s2, e2))
    keep, cur = [], start
    for s, e in sorted(cuts):
        if s > cur:
            keep.append([round(cur, 3), round(s, 3)])
        cur = max(cur, e)
    if end > cur:
        keep.append([round(cur, 3), round(end, 3)])
    return [k for k in keep if k[1] - k[0] > 0.15]


def face_track(analysis, start, end):
    """Per-second normalized face centre x within [start,end] (None where no face)."""
    faces = (analysis.get("visual") or {}).get("faces") or []
    out = []
    for t in range(int(start), int(math.ceil(end)) + 1):
        f = faces[t] if t < len(faces) else None
        if f:
            if len(f) > 1 and abs(f[0][0] - f[1][0]) < 0.35:
                out.append((t - start, (f[0][0] + f[1][0]) / 2))   # two people close together: frame both
            else:
                out.append((t - start, f[0][0]))
        else:
            out.append((t - start, None))
    return out


# ------------------------------------------------------------------ scoring
WEIGHTS = {"hook": 0.22, "clarity": 0.15, "audio_energy": 0.13, "visual_interest": 0.12,
           "completeness": 0.15, "relevance": 0.13, "originality": 0.10}
LABELS = {"hook": "Opening hook", "clarity": "Speech continuity", "audio_energy": "Audio energy",
          "visual_interest": "Visual interest", "completeness": "Narrative completeness",
          "relevance": "Topic relevance", "originality": "Low repetition"}


def _clamp(x):
    return int(max(0, min(100, round(x))))


def score_window(a, start, end, first_sentence, text, terminal_end, starts_clean, global_kws):
    dur = max(0.1, end - start)
    reasons = []
    # hook
    if first_sentence:
        hook, hreasons = textutil.hook_score(first_sentence)
        reasons += hreasons
    else:
        hook = 45
    db = a.get("loudness", {}).get("db") or []
    per = 1 / (a.get("loudness", {}).get("window") or 0.5)
    med = statistics.median(db) if db else -30
    open_db = _slice(db, start, start + 3, per)
    if open_db:
        diff = statistics.mean(open_db) - med
        hook += max(-8, min(8, diff * 2))
    # clarity
    sil = silence_in(a.get("silences", []), start, end)
    speech_ratio = 1 - sil / dur
    words = len(textutil.tokens(text)) if text else 0
    wps = words / dur if text else None
    clarity = 60 * speech_ratio
    if wps is not None:
        clarity += 40 if 1.8 <= wps <= 3.8 else max(0, 40 - 25 * min(abs(wps - 2.8), 2))
    else:
        clarity += 25
    if speech_ratio < 0.7:
        reasons.append(f"{int((1 - speech_ratio) * 100)}% of the clip is silence")
    # audio energy
    win = _slice(db, start, end, per)
    energy = 50
    if win:
        diff = statistics.mean(win) - med
        energy = 60 + diff * 6
        hot = sum(1 for x in win if x > med + 6)
        energy += min(15, hot)
    # visual
    scenes = [t for t in a.get("scenes", []) if start <= t <= end]
    cpm = len(scenes) / (dur / 60)
    visual = 55 + (25 if 2 <= cpm <= 14 else (-10 if cpm > 25 else 0))
    vis = a.get("visual") or {}
    mot = _slice(vis.get("motion") or [], start, end)
    if mot:
        visual += min(15, statistics.mean(mot) * 1.5)
    faces = _slice(vis.get("faces") or [], start, end)
    if faces and vis.get("faces_available"):
        ratio = sum(1 for f in faces if f) / len(faces)
        visual += 10 * ratio
        if ratio > 0.6:
            reasons.append("a face is on screen most of the time (good for vertical reframing)")
    blanks = _slice(vis.get("blank") or [], start, end)
    if blanks and sum(blanks) / len(blanks) > 0.2:
        visual -= 30
        reasons.append("contains blank/black frames")
    # completeness
    completeness = (50 if starts_clean else 20) + (50 if terminal_end else 20)
    # relevance + originality
    toks = textutil.content_tokens(text)
    if toks and global_kws:
        hits = sum(1 for k in global_kws[:20] if k in " ".join(toks))
        relevance = 35 + 65 * min(1, hits / 5)
    else:
        relevance = 50
    allt = textutil.tokens(text)
    originality = 60 if not allt else 100 * min(1, (len(set(allt)) / len(allt)) / 0.65)
    sub = {"hook": _clamp(hook), "clarity": _clamp(clarity), "audio_energy": _clamp(energy),
           "visual_interest": _clamp(visual), "completeness": _clamp(completeness),
           "relevance": _clamp(relevance), "originality": _clamp(originality)}
    total = sum(sub[k] * w for k, w in WEIGHTS.items())
    return round(total, 1), sub, reasons, {"speech_ratio": round(speech_ratio, 3), "words_per_sec": round(wps, 2) if wps else None,
                                           "scene_cuts": len(scenes)}


def explain(sub, reasons, has_transcript):
    ranked = sorted(sub.items(), key=lambda kv: kv[1], reverse=True)
    strong = [LABELS[k].lower() for k, v in ranked[:2] if v >= 60]
    weak = [LABELS[k].lower() for k, v in ranked[-2:] if v < 55]
    parts = []
    if strong:
        parts.append("Strongest signals: " + " and ".join(strong) + ".")
    if weak:
        parts.append("Weaker: " + " and ".join(weak) + ".")
    if reasons:
        parts.append("Notes: " + "; ".join(dict.fromkeys(reasons)) + ".")
    if not has_transcript:
        parts.append("No transcript was available, so this clip was chosen from audio, scene and motion signals only.")
    parts.append("Heuristic estimate for comparison — not a prediction of views.")
    return " ".join(parts)


def _overlap(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


def select_non_overlapping(cands, n):
    chosen = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if all(_overlap(c["start"], c["end"], o["start"], o["end"]) < 0.15 * (c["end"] - c["start"]) for o in chosen):
            chosen.append(c)
        if len(chosen) >= n:
            break
    return sorted(chosen, key=lambda c: c["start"])


def generate_candidates(a, transcript, target, count, max_len=180):
    target = max(10, min(float(target), max_len))
    lo, hi = target * 0.75, min(max_len, target * 1.2)
    duration = a["duration"]
    kws = a.get("keywords") or []
    cands = []
    if transcript and transcript.get("segments"):
        sents = textutil.sentences_from_transcript(transcript)
        for i in range(len(sents)):
            s0 = sents[i]["start"]
            best = None
            for j in range(i, len(sents)):
                d = sents[j]["end"] - s0
                if d > hi:
                    break
                if d >= lo:
                    pref = (0 if sents[j].get("terminal") else 4) + abs(d - target) / target * 10
                    if best is None or pref < best[0]:
                        best = (pref, j)
            if best is None:
                continue
            j = best[1]
            start = max(0.0, s0 - 0.15)
            end = min(duration, sents[j]["end"] + 0.35)
            text = " ".join(s["text"] for s in sents[i:j + 1])
            prev_terminal = i == 0 or sents[i - 1].get("terminal") or (s0 - sents[i - 1]["end"] > 0.9)
            score, sub, reasons, stats = score_window(a, start, end, sents[i]["text"], text,
                                                      bool(sents[j].get("terminal")), bool(prev_terminal), kws)
            hook_sent = max(sents[i:j + 1][:4], key=lambda s: textutil.hook_score(s["text"])[0])["text"]
            title_src = max(sents[i:j + 1], key=lambda s: textutil.hook_score(s["text"])[0] +
                            sum(5 for k in kws[:10] if k in s["text"].lower()))["text"]
            cands.append({"start": round(start, 2), "end": round(end, 2), "score": score, "sub": sub,
                          "reasons": reasons, "stats": stats, "text": text,
                          "hook": textutil.trim_to(hook_sent, 120),
                          "title": textutil.trim_to(title_src.rstrip(".!"), 70)})
    else:
        anchors = sorted(set([0.0] + a.get("scenes", []) + [e for s, e in a.get("silences", [])]))
        ends = sorted(set(a.get("scenes", []) + [s for s, e in a.get("silences", [])] + [duration]))
        for st in anchors:
            if st + lo > duration:
                break
            options = [e for e in ends if st + lo <= e <= st + hi]
            end = min(options, key=lambda e: abs(e - st - target)) if options else min(duration, st + target)
            clean_end = bool(options)
            score, sub, reasons, stats = score_window(a, st, end, None, "", clean_end, True, [])
            mm, ss = divmod(int(st), 60)
            cands.append({"start": round(st, 2), "end": round(end, 2), "score": score, "sub": sub, "reasons": reasons,
                          "stats": stats, "text": "", "hook": "", "title": f"Highlight at {mm}:{ss:02d}"})
    chosen = select_non_overlapping(cands, count)
    for c in chosen:
        c["explanation"] = explain(c["sub"], c["reasons"], bool(transcript))
    return chosen


# ------------------------------------------------------------------ content understanding
def content_understanding(transcript, duration):
    if not transcript or not transcript.get("segments"):
        return {"keywords": [], "summary": "", "topics": [], "hooks": [], "topic_changes": [],
                "summary_method": "unavailable (no transcript)"}
    full = " ".join(s["text"] for s in transcript["segments"])
    kws = textutil.keywords(full, top=30)
    sents = textutil.sentences_from_transcript(transcript)
    summary = textutil.summarize_extractive(sents, kws)
    hooks = []
    for s in sents:
        hs, _ = textutil.hook_score(s["text"])
        if hs >= 68 and 4 <= len(s["text"].split()) <= 25:
            hooks.append({"time": round(s["start"], 2), "text": s["text"], "score": hs})
    hooks = sorted(hooks, key=lambda h: -h["score"])[:10]
    changes, prev = [], None
    for w0 in range(0, int(duration), 60):
        txt = " ".join(s["text"] for s in sents if w0 <= s["start"] < w0 + 60)
        cur = set(textutil.keywords(txt, top=8))
        if prev is not None and cur and prev:
            jac = len(cur & prev) / len(cur | prev)
            if jac < 0.1:
                changes.append({"time": w0, "new_keywords": sorted(cur)[:5]})
        prev = cur or prev
    opening = sents[0]["text"] if sents else ""
    closing = sents[-1]["text"] if sents else ""
    return {"keywords": kws, "summary": summary, "summary_method": "extractive (sentences taken from the transcript)",
            "topics": [k for k in kws if " " in k][:6] or kws[:6], "hooks": hooks, "topic_changes": changes,
            "opening": opening, "closing": closing, "sentence_count": len(sents),
            "word_count": len(full.split())}


def save(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, TypeError):
        return None


def require_analysis(src):
    a = load(src.analysis_path) if src.analysis_path else None
    if not a:
        raise JobFailed("This video has not been analyzed yet. Run 'Analyze video' in AI Shorts Creator first.")
    return a
