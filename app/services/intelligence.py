"""SEO studio, viral-potential estimate, hook builder and AI auto-edit.

Every function works without an AI provider (transparent heuristics grounded
in the transcript) and uses the configured LLM when one is available. Outputs
always say which method produced them."""
import copy
import re
import statistics

from ..models import Clip, AnalyticsSnapshot
from ..utils import get_setting
from . import ai, textutil
from . import analysis as an
from .transcription import load as load_transcript
from .transcription import words_in_range

LANG_NAMES = {"en": "English", "ur": "Urdu", "hi": "Hindi", "ar": "Arabic", "es": "Spanish", "fr": "French",
              "de": "German", "pt": "Portuguese", "id": "Indonesian", "tr": "Turkish", "bn": "Bengali"}
TITLE_STYLES = ["curiosity", "search", "educational", "emotional", "professional", "tutorial", "question", "short"]
STYLE_LABELS = {"curiosity": "Curiosity-Based", "search": "Search Optimized", "educational": "Educational",
                "emotional": "Emotional", "professional": "Professional", "tutorial": "Tutorial",
                "question": "Question-Based", "short": "Short and Punchy"}
TITLE_WEAK = {"learn", "use", "make", "get", "know", "need", "want", "start", "try", "find", "show", "tell", "give",
              "fast", "good", "great", "new", "big", "little", "people", "time", "today", "video", "guys", "every"}
CLICKBAIT = ["you won't believe", "won't believe", "shocking", "insane", "gone wrong", "guaranteed", "100%",
             "must watch", "mind blowing", "mind-blowing", "unbelievable", "nobody tells you", "doctors hate"]


def clip_context(clip):
    src = clip.source
    transcript = load_transcript(src.transcript_path) if src and src.transcript_path else None
    text = clip.transcript_text or (textutil.trim_to(" ".join(w["word"] for w in words_in_range(transcript, clip.start, clip.end)), 6000) if transcript else "")
    return {"text": text, "project": clip.project.name if clip.project else "", "duration": clip.duration,
            "language": (transcript or {}).get("language"), "source_title": src.original_name if src else ""}


def attribution_for(clip):
    """Credit line for Shorts made from an imported YouTube video (required for Creative Commons reuse)."""
    src = clip.source if clip else None
    yt = ((src.meta or {}).get("youtube") or {}) if src else {}
    if not yt.get("id"):
        return ""
    url = yt.get("webpage_url") or f"https://www.youtube.com/watch?v={yt['id']}"
    from ..models import Channel
    if yt.get("channel_id") and Channel.query.filter_by(channel_id=yt["channel_id"]).first():
        return f"Full video: {url}"
    lic = yt.get("license") or ""
    if "creative commons" in lic.lower():
        short = "CC BY" if "attribution" in lic.lower() else "Creative Commons"
        return f"Credit: “{yt.get('title')}” by {yt.get('channel')} — {url} (licensed {short})"
    return f"Source: “{yt.get('title')}” by {yt.get('channel')} — {url} (used with permission)"


def with_attribution(description, clip):
    line = attribution_for(clip)
    if not line or line in (description or ""):
        return description
    return (description.rstrip() + "\n\n" + line).strip()


# ------------------------------------------------------------------ SEO
def seo_generate(text, context_title="", language="en", duration=None, branding="", links="", original_url="",
                 styles=None, is_short=True):
    styles = [s for s in (styles or TITLE_STYLES) if s in TITLE_STYLES] or TITLE_STYLES
    lang_name = LANG_NAMES.get(language, language)
    if not (text or "").strip() and not context_title.strip():
        raise ValueError("Provide a transcript or a topic description to generate metadata from.")
    if ai.available():
        prompt = (
            f"Write YouTube {'Shorts ' if is_short else ''}metadata in {lang_name} for the content below.\n"
            f"Title styles needed (one title each): {', '.join(STYLE_LABELS[s] for s in styles)}.\n"
            "Rules: every title must describe what is actually said in the content; no misleading clickbait; "
            "titles under 70 characters; description 2-4 short paragraphs grounded in the content"
            f"{' plus a line referencing the original full video' if original_url else ''}; "
            "3-5 relevant hashtags (include #Shorts for Shorts); 8-15 keyword tags, total under 450 characters.\n"
            f"Channel branding line to include if given: {branding or '(none)'}\n"
            f"Links to include if given: {links or '(none)'}\nOriginal video: {original_url or '(none)'}\n"
            f"Context title: {context_title}\nContent:\n{ai.untrusted(text, 8000)}\n"
            'Return JSON: {"titles":[{"style":"<one of: ' + ", ".join(styles) + '>","text":"..."}],'
            '"description":"...","hashtags":["#..."],"tags":["..."]}'
        )
        res = ai.chat_json(prompt, max_tokens=1400)
        titles = [{"style": t.get("style", ""), "label": STYLE_LABELS.get(t.get("style"), t.get("style", "")),
                   "text": str(t.get("text", "")).strip()} for t in res.get("titles", []) if t.get("text")]
        out = {"titles": titles, "description": res.get("description", ""),
               "hashtags": [h if h.startswith("#") else "#" + h for h in res.get("hashtags", [])][:8],
               "tags": [str(t)[:100] for t in res.get("tags", [])]}
        out["tags"] = _limit_tags(out["tags"])
        out["method"] = f"AI ({ai.provider_status()['provider']})"
        return out
    return _seo_heuristic(text, context_title, duration, branding, links, original_url, styles, is_short, language)


def _limit_tags(tags, limit=450):
    out, total = [], 0
    for t in dict.fromkeys(t.strip() for t in tags if t and t.strip()):
        cost = len(t) + (2 if " " in t else 0) + 1
        if total + cost > limit:
            break
        out.append(t)
        total += cost
    return out


def _seo_heuristic(text, context_title, duration, branding, links, original_url, styles, is_short, language):
    base = text or context_title
    kws = textutil.keywords(base, top=12)
    phrases = [k for k in kws if k.split()[-1] not in TITLE_WEAK and k.split()[0] not in TITLE_WEAK]
    sents = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text or "") if len(s.split()) >= 4]
    tc = textutil.title_case
    k1 = tc(phrases[0]) if phrases else tc(textutil.trim_to(context_title, 40) or "This Topic")
    k2 = next((tc(k) for k in phrases[1:] if " " in k and k.lower() not in k1.lower()
               and not any(w in k1.lower().split() for w in k.lower().split())), "")
    question = next((s for s in sents if s.endswith("?") and len(s) <= 90), None)
    hooky = max(sents, key=lambda s: textutil.hook_score(s)[0]) if sents else ""
    howto = re.search(r"\bhow to ([a-z0-9' ]{3,40})", (text or "").lower())
    titles = {}
    titles["curiosity"] = textutil.trim_to(hooky.rstrip("."), 70) if hooky else f"Why {k1} Matters"
    titles["search"] = f"{k1}{' and ' + k2 if k2 else ''} — Key Points"
    titles["educational"] = f"Understanding {k1}" + (f": {k2}" if k2 else "")
    titles["emotional"] = textutil.trim_to(hooky.rstrip("."), 70) if hooky else f"The Truth About {k1}"
    titles["professional"] = f"{k1}: Insights{' on ' + k2 if k2 else ''}"
    if howto:
        titles["tutorial"] = textutil.trim_to("How to " + howto.group(1).strip(), 70)
    titles["question"] = textutil.trim_to(question, 90) if question else f"What Should You Know About {k1}?"
    if duration and duration <= 90:
        titles["short"] = f"{k1} in {int(round(duration))} Seconds"
    else:
        titles["short"] = k1
    hashtags = (["#Shorts"] if is_short else []) + ["#" + re.sub(r"[^A-Za-z0-9]", "", tc(k)) for k in kws[:4] if re.sub(r"[^A-Za-z0-9]", "", k)]
    hashtags = list(dict.fromkeys(h for h in hashtags if len(h) > 2))[:5]
    summary = " ".join(sents[:2]) if sents else ""
    desc = []
    if hooky:
        desc.append(textutil.trim_to(hooky, 150))
    if summary and summary != hooky:
        desc.append(textutil.trim_to(summary, 400))
    if original_url:
        desc.append(f"Watch the full video: {original_url}")
    if links:
        desc.append(links.strip())
    if branding:
        desc.append(branding.strip())
    desc.append(" ".join(hashtags))
    out_titles = [{"style": s, "label": STYLE_LABELS[s], "text": titles[s]} for s in styles if titles.get(s)]
    note = "Heuristic mode (no AI provider configured): titles are built from keywords and sentences in your transcript."
    if language not in ("en", None, ""):
        note += " Non-English output needs an AI provider; heuristic text stays in the transcript's language."
    return {"titles": out_titles, "description": "\n\n".join(desc), "hashtags": hashtags,
            "tags": _limit_tags(kws + [k1.lower()]), "method": "heuristic", "note": note}


def seo_review(title, description, tags, hashtags, source_text, exclude_clip_id=None):
    checks = []
    src_tokens = set(textutil.content_tokens(source_text or ""))
    t = (title or "").strip()

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})
    if not t:
        add("Title present", "fail", "Title is empty.")
    else:
        L = len(t)
        add("Title length", "fail" if L > 100 else ("warn" if L > 70 else "pass"),
            f"{L} characters (YouTube max 100; under ~60–70 stays fully visible on Shorts).")
        tt = textutil.content_tokens(t)
        if src_tokens and tt:
            rel = sum(1 for x in tt if x in src_tokens) / len(tt)
            add("Topic relevance", "pass" if rel >= 0.5 else ("warn" if rel >= 0.25 else "fail"),
                f"{int(rel * 100)}% of the title's key words appear in the video content.")
        elif not src_tokens:
            add("Topic relevance", "warn", "No transcript available to verify the title against.")
        nums = re.findall(r"\d+", t)
        unsupported = [n for n in nums if n not in (source_text or "")]
        if unsupported:
            add("Unsupported claims", "warn", f"Number(s) {', '.join(unsupported)} in the title do not appear in the content — check accuracy.")
        bait = [c for c in CLICKBAIT if c in t.lower()]
        add("Misleading phrasing", "warn" if bait else "pass",
            f"Clickbait phrases found: {', '.join(bait)}" if bait else "No common clickbait phrases.")
        letters = [c for c in t if c.isalpha()]
        caps = sum(1 for c in letters if c.isupper()) / max(1, len(letters))
        add("Readability", "warn" if caps > 0.5 or "!!" in t or "??" in t else "pass",
            "Mostly uppercase or repeated punctuation reduces readability." if caps > 0.5 or "!!" in t or "??" in t
            else "Clear capitalization and punctuation.")
        q = Clip.query.filter(Clip.seo.isnot(None))
        if exclude_clip_id:
            q = q.filter(Clip.id != exclude_clip_id)
        dup = None
        tset = set(textutil.tokens(t))
        for c in q.limit(500).all():
            other = ((c.seo or {}).get("selected") or {}).get("title") or ""
            oset = set(textutil.tokens(other))
            if oset and tset and len(tset & oset) / len(tset | oset) > 0.8:
                dup = other
                break
        add("Duplication", "warn" if dup else "pass", f"Very similar to an existing title: “{dup}”" if dup else "Title is unique in your library.")
    d = description or ""
    add("Description", "fail" if len(d) > 5000 else ("warn" if len(d) < 60 else "pass"),
        f"{len(d)} characters (max 5000).")
    hs = hashtags or re.findall(r"#\w+", d)
    add("Hashtags", "warn" if len(hs) > 8 or len(hs) == 0 else "pass",
        f"{len(hs)} hashtag(s); 3–5 relevant hashtags work best (YouTube ignores all if more than 60).")
    total = sum(len(x) + (2 if " " in x else 0) + 1 for x in (tags or []))
    add("Tags", "fail" if total > 500 else "pass", f"{len(tags or [])} tags, {total} of 500 characters.")
    pts = {"pass": 1, "warn": 0.5, "fail": 0}
    score = round(100 * sum(pts[c["status"]] for c in checks) / max(1, len(checks)))
    return {"score": score, "checks": checks}


# ------------------------------------------------------------------ viral potential
def viral_score(clip):
    a = an.load(clip.source.analysis_path) if clip.source and clip.source.analysis_path else {}
    a = a or {}
    spec = clip.edit_spec or {}
    bd = clip.score_breakdown or {}
    sub = {}
    avail = {}

    def put(key, val, ok=True):
        avail[key] = ok
        if ok and val is not None:
            sub[key] = int(max(0, min(100, round(val))))
    put("hook_clarity", bd.get("hook"), "hook" in bd)
    put("completeness", bd.get("completeness"), "completeness" in bd)
    stats = (clip.output_meta or {})
    pacing = bd.get("clarity")
    if pacing is not None and spec.get("audio", {}).get("remove_silence"):
        pacing = min(100, pacing + 10)
    put("pacing", pacing, pacing is not None)
    capspec = spec.get("captions") or {}
    put("caption_readability", (85 if capspec.get("style") in ("bold_viral", "podcast_highlight", "karaoke", "word_pop") else 72)
        if capspec.get("enabled") and clip.source and clip.source.transcript_path else 25, True)
    loud = a.get("loudness") or {}
    if loud.get("db"):
        clipping = loud.get("clipping_windows", 0)
        aq = 80 - min(40, clipping * 2) + (10 if spec.get("audio", {}).get("normalize", True) else 0)
        put("audio_quality", aq, True)
    else:
        put("audio_quality", None, False)
    if clip.source and clip.source.height:
        h = min(clip.source.height, clip.source.width or clip.source.height)
        vq = 90 if h >= 1080 else 75 if h >= 720 else 50
        put("video_quality", vq, True)
    seo = (clip.seo or {}).get("review")
    put("metadata_relevance", seo.get("score") if seo else None, bool(seo))
    hist = AnalyticsSnapshot.query.filter_by(kind="top_videos").order_by(AnalyticsSnapshot.id.desc()).first()
    put("channel_history", None, False)
    if hist and hist.data and hist.data.get("rows"):
        avail["channel_history"] = "limited"
    trend = AnalyticsSnapshot.query.filter_by(kind="trending_titles").order_by(AnalyticsSnapshot.id.desc()).first()
    if trend and trend.data and clip.transcript_text:
        tw = set(textutil.content_tokens(" ".join(trend.data.get("titles", []))))
        cw = set(textutil.content_tokens(clip.transcript_text))
        overlap = len(tw & cw)
        put("trend_signal", 40 + min(50, overlap * 8), True)
    else:
        put("trend_signal", None, False)
    weights = {"hook_clarity": 0.22, "pacing": 0.14, "caption_readability": 0.12, "completeness": 0.16,
               "audio_quality": 0.1, "video_quality": 0.08, "metadata_relevance": 0.1, "trend_signal": 0.08}
    used = {k: w for k, w in weights.items() if k in sub}
    overall = round(sum(sub[k] * w for k, w in used.items()) / max(0.01, sum(used.values())))
    n_avail = len(sub)
    confidence = "high" if n_avail >= 7 else "medium" if n_avail >= 5 else "low"
    labels = {"hook_clarity": "Hook clarity", "pacing": "Pacing", "caption_readability": "Caption readability",
              "completeness": "Clip completeness", "audio_quality": "Audio quality", "video_quality": "Video quality",
              "metadata_relevance": "Metadata relevance", "trend_signal": "Recent trend overlap",
              "channel_history": "Similar past channel performance"}
    tips = {"hook_clarity": "Start on a stronger first sentence — use Hook Builder or trim the opening.",
            "pacing": "Enable silence removal or tighten the clip range.",
            "caption_readability": "Enable captions with a high-contrast style (Bold Viral or Podcast Highlight).",
            "completeness": "End the clip on a complete sentence so the idea lands.",
            "audio_quality": "Turn on loudness normalization and noise reduction.",
            "video_quality": "Use a higher-resolution source if you have one.",
            "metadata_relevance": "Generate and review metadata in AI SEO Studio.",
            "trend_signal": "Check Trending Explorer for related topics in your region."}
    strengths = [labels[k] for k, v in sub.items() if v >= 72]
    weaknesses = [labels[k] for k, v in sub.items() if v < 55]
    suggestions = [tips[k] for k, v in sub.items() if v < 60 and k in tips]
    return {"overall": overall, "subscores": {labels[k]: v for k, v in sub.items()},
            "availability": {labels[k]: (v if isinstance(v, str) else ("available" if v else "unavailable"))
                             for k, v in avail.items()},
            "strengths": strengths, "weaknesses": weaknesses, "suggestions": suggestions, "confidence": confidence,
            "disclaimer": "Decision-support estimate from content signals. A score of 90 does NOT mean a 90% chance "
                          "of going viral; ELEX does not predict views, subscribers or revenue."}


# ------------------------------------------------------------------ hooks
HOOK_TYPES = ["Curiosity question", "Surprising statement", "Problem and solution", "Contrasting claim",
              "Direct tutorial promise", "Important reveal"]


def hook_suggestions(clip):
    ctx = clip_context(clip)
    text = ctx["text"]
    if not text:
        return {"method": "unavailable", "hooks": [], "note": "No transcript for this clip — hooks need speech content."}
    if ai.available():
        res = ai.chat_json(
            "Suggest 5 short on-screen opening hooks (max 10 words each) for this vertical clip. Each must be "
            "supported by what is said in the clip — no invented facts or exaggerated claims. Label each with one "
            f"structure from: {', '.join(HOOK_TYPES)}.\nClip transcript:\n{ai.untrusted(text, 5000)}\n"
            'Return JSON {"hooks":[{"type":"...","text":"..."}]}', max_tokens=500)
        return {"method": f"AI ({ai.provider_status()['provider']})", "hooks": res.get("hooks", [])[:6]}
    sents = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if 3 <= len(s.split()) <= 18]
    ranked = sorted(sents, key=lambda s: -textutil.hook_score(s)[0])[:5]
    hooks = []
    for s in ranked:
        low = s.lower()
        typ = ("Curiosity question" if s.endswith("?") else "Surprising statement" if re.search(r"\d", s)
               else "Direct tutorial promise" if "how to" in low or low.startswith(("here's", "here is"))
               else "Contrasting claim" if " but " in low or "instead" in low else "Important reveal")
        hooks.append({"type": typ, "text": textutil.trim_to(s, 80)})
    return {"method": "heuristic (sentences from the clip itself)", "hooks": hooks}


# ------------------------------------------------------------------ auto edit
PRESET_KEYWORDS = {
    "business": {"money", "business", "market", "invest", "investing", "finance", "revenue", "profit", "startup", "sales", "stock", "company"},
    "technology": {"code", "coding", "software", "python", "javascript", "app", "ai", "computer", "data", "tech", "developer", "programming"},
    "gaming": {"game", "games", "gaming", "level", "boss", "player", "minecraft", "fortnite", "stream"},
    "motivational": {"dream", "success", "discipline", "goals", "mindset", "never", "believe", "life", "fail", "habits"},
    "educational": {"learn", "lesson", "step", "explain", "example", "understand", "study", "science", "history"},
}


def auto_edit(clip, spec):
    from .render import apply_preset
    a = an.load(clip.source.analysis_path) if clip.source and clip.source.analysis_path else None
    a = a or {}
    transcript = load_transcript(clip.source.transcript_path) if clip.source and clip.source.transcript_path else None
    new = copy.deepcopy(spec)
    changes = []

    def change(field, old, val, reason):
        changes.append({"field": field, "from": old, "to": val, "reason": reason})
    start, end = float(spec["start"]), float(spec["end"])
    if transcript:
        words = words_in_range(transcript, start - 0.5, end + 0.5)
        inside = [w for w in words if w["start"] >= start - 0.05 and w["end"] <= end + 0.3]
        if inside:
            first, last = inside[0], inside[-1]
            if first["start"] - start > 0.6:
                ns = round(max(0, first["start"] - 0.12), 2)
                change("start", start, ns, f"Removed {first['start'] - start:.1f}s of dead air before the first word.")
                new["start"] = ns
            terminal = [w for w in inside if w["word"].rstrip().endswith((".", "?", "!"))]
            if terminal and terminal[-1]["end"] < end - 0.8 and (terminal[-1]["end"] - new["start"]) >= 0.6 * (end - start):
                ne = round(terminal[-1]["end"] + 0.3, 2)
                change("end", end, ne, "Ends on the last complete sentence instead of mid-thought.")
                new["end"] = ne
            elif end - last["end"] > 1.0:
                ne = round(last["end"] + 0.35, 2)
                change("end", end, ne, f"Trimmed {end - last['end']:.1f}s of trailing silence.")
                new["end"] = ne
    text = (clip.transcript_text or "").lower()
    toks = set(textutil.tokens(text))
    best, hits = None, 0
    for key, words in PRESET_KEYWORDS.items():
        h = len(toks & words)
        if h > hits:
            best, hits = key, h
    vis = a.get("visual") or {}
    faces = vis.get("faces") or []
    seg_faces = [f for f in faces[int(start):int(end) + 1]] if faces else []
    face_ratio = (sum(1 for f in seg_faces if f) / len(seg_faces)) if seg_faces and vis.get("faces_available") else 0
    if not best or hits < 2:
        best = "viral_podcast" if face_ratio > 0.5 else "minimal"
    if best != spec.get("preset"):
        new = apply_preset(new, best)
        change("preset", spec.get("preset"), best, f"Content matches the '{best.replace('_', ' ')}' style"
               + (f" ({hits} topic keywords)" if hits >= 2 else (" (speaker on screen)" if face_ratio > 0.5 else "")) + ".")
    sil = an.silence_in(a.get("silences", []), new["start"], new["end"])
    ratio = sil / max(0.1, new["end"] - new["start"])
    if ratio > 0.08 and not new["audio"].get("remove_silence"):
        new["audio"]["remove_silence"] = True
        change("audio.remove_silence", False, True, f"{ratio * 100:.0f}% of the clip is pauses; jump cuts tighten pacing.")
    if face_ratio > 0.4 and new.get("reframe") != "face":
        new["reframe"] = "face"
        change("reframe", spec.get("reframe"), "face", f"A face is visible {face_ratio * 100:.0f}% of the time — tracking keeps the speaker centred.")
    elif face_ratio < 0.15 and new.get("reframe") == "face":
        new["reframe"] = "blur"
        change("reframe", "face", "blur", "Few faces detected — blurred-background framing keeps the full shot visible.")
    if transcript and not new["captions"].get("enabled"):
        new["captions"]["enabled"] = True
        change("captions.enabled", False, True, "Most Shorts are watched without sound; captions keep viewers.")
    luma = vis.get("luma") or []
    seg_l = luma[int(start):int(end) + 1]
    if seg_l:
        avg = statistics.mean(seg_l)
        if avg < 70:
            new["color"]["brightness"], new["color"]["gamma"] = 0.05, 1.12
            change("color", "default", "brighter", f"Footage is dark (average luma {avg:.0f}/255); lifted brightness and gamma.")
        elif avg > 195:
            new["color"]["brightness"] = -0.04
            change("color", "default", "darker", f"Footage is very bright (average luma {avg:.0f}/255); reduced brightness.")
    db = (a.get("loudness") or {}).get("db") or []
    if db and a.get("silences"):
        per = 1 / ((a.get("loudness") or {}).get("window") or 0.5)
        noise = [x for s, e in a["silences"][:50] for x in db[int(s * per):int(e * per)]]
        if noise and statistics.mean(noise) > -48 and not new["audio"].get("denoise"):
            new["audio"]["denoise"] = True
            change("audio.denoise", False, True, f"Background noise floor is high ({statistics.mean(noise):.0f} dBFS during pauses).")
    if clip.hook and not new["hook_overlay"].get("enabled") and textutil.hook_score(clip.hook)[0] >= 65:
        new["hook_overlay"] = {"enabled": True, "text": textutil.trim_to(clip.hook, 60)}
        change("hook_overlay", "off", "on", "The opening line is a strong hook; showing it on screen for the first seconds.")
    new["audio"]["normalize"] = True
    if not changes:
        changes.append({"field": "-", "from": None, "to": None, "reason": "The current edit already matches what the analysis suggests."})
    return {"spec": new, "changes": changes, "method": "analysis-driven rules (transcript, silence, faces, brightness, noise)"}


# ------------------------------------------------------------------ AI enrichment
def enrich_candidates(cands, context_title=""):
    """Ask the LLM for grounded titles/hooks for the chosen candidates (fail-soft)."""
    if not ai.available() or not cands:
        return False
    items = "\n".join(f"[{i}] {textutil.trim_to(c['text'], 900)}" for i, c in enumerate(cands))
    res = ai.chat_json(
        f"For each numbered clip transcript from the video '{context_title}', write a factual Short title (max 65 "
        "characters) and a one-line hook taken from or faithful to what is said.\n"
        f"{ai.untrusted(items, 14000)}\n"
        'Return JSON {"clips":[{"index":0,"title":"...","hook":"..."}]}', max_tokens=1800)
    for item in res.get("clips", []):
        i = item.get("index")
        if isinstance(i, int) and 0 <= i < len(cands):
            if item.get("title"):
                cands[i]["title"] = str(item["title"])[:100]
            if item.get("hook"):
                cands[i]["hook"] = str(item["hook"])[:200]
    return True


def ai_understanding(transcript_text, title=""):
    res = ai.chat_json(
        f"Analyze this video transcript (video: '{title}'). Provide a 3-4 sentence summary, 3-6 main topics, named "
        "entities you are confident about, and a one-paragraph description of the story structure.\n"
        f"{ai.untrusted(transcript_text, 14000)}\n"
        'Return JSON {"summary":"...","topics":["..."],"entities":["..."],"structure":"..."}', max_tokens=900)
    return res


def reply_suggestions(comment_text, video_title, channel_name):
    if not ai.available():
        return {"method": "unavailable", "replies": [], "note": "Configure an AI provider in Settings to get reply drafts."}
    res = ai.chat_json(
        f"Draft 2 short, friendly, genuine replies from the creator of channel '{channel_name}' to this comment on "
        f"the video '{video_title}'. Do not make promises or claims you can't support. Match the comment's language.\n"
        f"Comment:\n{ai.untrusted(comment_text, 2000)}\n"
        'Return JSON {"replies":["...","..."]}', max_tokens=400)
    return {"method": f"AI ({ai.provider_status()['provider']})", "replies": res.get("replies", [])[:3]}
