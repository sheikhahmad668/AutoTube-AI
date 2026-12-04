"""Caption engine: builds timed cues from the transcript, exports SRT/VTT and
renders animated ASS subtitles that FFmpeg burns in (libass)."""

CAPTION_STYLES = {
    "bold_viral": {"label": "Bold Viral Captions", "font": "Arial Black", "size": 84, "bold": 1, "upper": True,
                   "primary": "#FFFFFF", "outline_color": "#000000", "outline": 6, "shadow": 2,
                   "mode": "highlight", "highlight": "#FFD400", "wpl": 3},
    "minimal_white": {"label": "Minimal White", "font": "Arial", "size": 60, "bold": 0, "primary": "#FFFFFF",
                      "outline_color": "#000000", "outline": 3, "shadow": 0, "mode": "line", "wpl": 6},
    "cinematic": {"label": "Cinematic Subtitles", "font": "Georgia", "size": 56, "italic": 1, "primary": "#F5F1E8",
                  "outline_color": "#000000", "outline": 1, "shadow": 3, "mode": "line", "wpl": 7},
    "podcast_highlight": {"label": "Podcast Highlight", "font": "Arial", "size": 70, "bold": 1, "primary": "#FFFFFF",
                          "outline_color": "#111111", "back": "#111111", "border_style": 3, "outline": 14,
                          "shadow": 0, "mode": "highlight", "highlight": "#7CFFB2", "wpl": 4},
    "word_pop": {"label": "Word-by-Word Pop", "font": "Arial Black", "size": 112, "bold": 1, "upper": True,
                 "primary": "#FFFFFF", "outline_color": "#000000", "outline": 7, "shadow": 3, "mode": "word", "wpl": 1},
    "karaoke": {"label": "Karaoke Highlight", "font": "Arial", "size": 74, "bold": 1, "primary": "#00E5FF",
                "secondary": "#FFFFFF", "outline_color": "#000000", "outline": 5, "shadow": 1, "mode": "karaoke", "wpl": 5},
    "neon_accent": {"label": "Neon Accent", "font": "Arial", "size": 80, "bold": 1, "primary": "#FFFFFF",
                    "outline_color": "#9D4EDD", "outline": 4, "shadow": 0, "blur": 3, "mode": "highlight",
                    "highlight": "#00F0FF", "wpl": 3},
    "corporate": {"label": "Professional Corporate", "font": "Segoe UI", "size": 58, "bold": 0, "primary": "#FFFFFF",
                  "outline_color": "#1A1F36", "back": "#1A1F36", "border_style": 3, "outline": 12, "shadow": 0,
                  "mode": "line", "wpl": 6},
}

POSITIONS = {"lower": (2, 430), "middle": (5, 0), "upper": (8, 300)}


def ass_color(hex_color, alpha=0):
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def remap(t, keep, speed):
    """Map a time relative to clip start into output time after silence removal and speed change.
    `keep` is a list of [s,e] intervals relative to clip start; returns None if t was cut."""
    if keep:
        acc = 0.0
        for s, e in keep:
            if t < s:
                return None
            if t <= e:
                return (acc + t - s) / speed
            acc += e - s
        return None
    return t / speed


def build_cues(words, clip_start, clip_end, keep=None, speed=1.0, wpl=3, upper=False):
    """Group words into on-screen lines (cues), in output time."""
    mapped = []
    for w in words:
        s = remap(w["start"] - clip_start, keep, speed)
        e = remap(w["end"] - clip_start, keep, speed)
        if s is None and e is None:
            continue
        if s is None:
            s = e - 0.05
        if e is None:
            e = s + max(0.1, (w["end"] - w["start"]) / speed)
        txt = w["word"].strip()
        if not txt:
            continue
        mapped.append({"start": max(0, s), "end": max(s + 0.05, e), "word": txt.upper() if upper else txt})
    cues, cur = [], []
    for i, w in enumerate(mapped):
        cur.append(w)
        nxt = mapped[i + 1] if i + 1 < len(mapped) else None
        brk = (len(cur) >= wpl or w["word"].endswith((".", "?", "!", ",", "۔", "؟")) or nxt is None
               or (nxt and nxt["start"] - w["end"] > 0.6) or sum(len(x["word"]) + 1 for x in cur) > 26)
        if brk:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": " ".join(x["word"] for x in cur),
                         "words": cur})
            cur = []
    for i in range(len(cues) - 1):  # hold each line until the next starts (no flicker) when gap is small
        if 0 < cues[i + 1]["start"] - cues[i]["end"] < 0.35:
            cues[i]["end"] = cues[i + 1]["start"]
    return cues


def cues_from_overrides(overrides, clip_start, keep=None, speed=1.0, wpl=3, upper=False):
    """User-edited caption lines ({start,end,text} in source time). Word timing is spread evenly."""
    words = []
    for o in overrides:
        toks = (o.get("text") or "").split()
        if not toks:
            continue
        step = (o["end"] - o["start"]) / len(toks)
        words += [{"start": o["start"] + i * step, "end": o["start"] + (i + 1) * step, "word": t}
                  for i, t in enumerate(toks)]
    return build_cues(words, clip_start, clip_start + 10 ** 6, keep, speed, wpl, upper)


def _ts_srt(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(cues):
    return "\n".join(f"{i}\n{_ts_srt(c['start'])} --> {_ts_srt(c['end'])}\n{c['text']}\n"
                     for i, c in enumerate(cues, 1))


def to_vtt(cues):
    body = "\n".join(f"{_ts_srt(c['start']).replace(',', '.')} --> {_ts_srt(c['end']).replace(',', '.')}\n{c['text']}\n"
                     for c in cues)
    return "WEBVTT\n\n" + body


def _ts_ass(t):
    cs = int(round(max(0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text):
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def to_ass(cues, style_key="bold_viral", position="lower", font_scale=1.0, highlight=None, hook_text=None,
           hook_duration=2.8, width=1080, height=1920):
    st = dict(CAPTION_STYLES.get(style_key) or CAPTION_STYLES["bold_viral"])
    if highlight:
        st["highlight"] = highlight
    align, margin_v = POSITIONS.get(position, POSITIONS["lower"])
    size = int(st["size"] * float(font_scale or 1))
    back = ass_color(st.get("back", "#000000"), 0x40 if st.get("border_style") == 3 else 0x80)
    secondary = ass_color(st.get("secondary", st["primary"]))
    style_line = (f"Style: Cap,{st['font']},{size},{ass_color(st['primary'])},{secondary},"
                  f"{ass_color(st['outline_color'])},{back},{-1 if st.get('bold') else 0},{-1 if st.get('italic') else 0},"
                  f"0,0,100,100,0,0,{st.get('border_style', 1)},{st['outline']},{st['shadow']},{align},70,70,{margin_v},1")
    hook_line = (f"Style: Hook,Arial Black,{int(76 * float(font_scale or 1))},&H00FFFFFF,&H00FFFFFF,&H00000000,"
                 f"&H50000000,-1,0,0,0,100,100,0,0,3,18,0,8,80,80,260,1")
    out = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
           "WrapStyle: 0", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
           "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
           "MarginR, MarginV, Encoding", style_line, hook_line, "", "[Events]",
           "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    blur = f"\\blur{st['blur']}" if st.get("blur") else ""
    hl = ass_color(st.get("highlight", "#FFD400"))
    mode = st["mode"]
    for c in cues:
        if mode == "line":
            out.append(f"Dialogue: 0,{_ts_ass(c['start'])},{_ts_ass(c['end'])},Cap,,0,0,0,,{{\\fad(80,80){blur}}}{_esc(c['text'])}")
        elif mode == "karaoke":
            parts, t = [], c["start"]
            for w in c["words"]:
                gap = max(0, w["start"] - t)
                if gap > 0.01:
                    parts.append(f"{{\\k{int(gap * 100)}}}")
                parts.append(f"{{\\kf{max(1, int((w['end'] - w['start']) * 100))}}}{_esc(w['word'])} ")
                t = w["end"]
            out.append(f"Dialogue: 0,{_ts_ass(c['start'])},{_ts_ass(c['end'])},Cap,,0,0,0,,{{{blur}}}{''.join(parts).strip()}")
        elif mode == "word":
            for i, w in enumerate(c["words"]):
                end = c["words"][i + 1]["start"] if i + 1 < len(c["words"]) else max(w["end"], c["end"])
                anim = "\\fscx78\\fscy78\\t(0,90,\\fscx108\\fscy108)\\t(90,170,\\fscx100\\fscy100)"
                out.append(f"Dialogue: 0,{_ts_ass(w['start'])},{_ts_ass(end)},Cap,,0,0,0,,{{{anim}{blur}}}{_esc(w['word'])}")
        else:  # highlight current word
            ws = c["words"]
            for i, w in enumerate(ws):
                s = c["start"] if i == 0 else w["start"]
                e = ws[i + 1]["start"] if i + 1 < len(ws) else c["end"]
                if e <= s:
                    continue
                text = " ".join(
                    (f"{{\\c{hl}\\fscx106\\fscy106}}{_esc(x['word'])}{{\\r}}" if j == i else _esc(x["word"]))
                    for j, x in enumerate(ws))
                fade = "\\fad(60,0)" if i == 0 else ""
                out.append(f"Dialogue: 0,{_ts_ass(s)},{_ts_ass(e)},Cap,,0,0,0,,{{{fade}{blur}}}{text}")
    if hook_text:
        out.append(f"Dialogue: 1,{_ts_ass(0)},{_ts_ass(hook_duration)},Hook,,0,0,0,,{{\\fad(120,200)}}{_esc(hook_text)}")
    return "\n".join(out) + "\n"


def auto_position(face_track):
    ys = [y for _, y in face_track if y is not None]
    if ys and sum(ys) / len(ys) > 0.62:
        return "upper"
    return "lower"
