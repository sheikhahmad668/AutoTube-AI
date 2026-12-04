"""Growth intelligence: explainable, data-grounded recommendations computed
from the channel's real public uploads and (when authorized) Analytics data.
No fake engagement of any kind is ever generated."""
import statistics
from collections import defaultdict
from datetime import datetime, timezone

from . import ai, textutil
from .youtube import my_videos


def _bucket(sec):
    if sec <= 60:
        return "≤60s Shorts"
    if sec <= 180:
        return "61–180s Shorts"
    if sec <= 600:
        return "3–10 min"
    if sec <= 1200:
        return "10–20 min"
    return "20+ min"


def analyze(ch, analytics=None):
    vids = [v for v in my_videos(ch, 100) if v.get("privacy") == "public" and v.get("views") is not None]
    now = datetime.now(timezone.utc)
    for v in vids:
        pub = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
        v["age_days"] = max(1.0, (now - pub).total_seconds() / 86400)
        v["vpd"] = v["views"] / min(v["age_days"], 90)
        v["engagement"] = ((v.get("likes") or 0) + (v.get("comments") or 0)) / v["views"] if v["views"] else 0
        v["_pub"] = pub
    recs, evidence = [], {}
    if len(vids) < 3:
        return {"sample_size": len(vids), "recommendations": [{
            "title": "Publish more to unlock personalised insights",
            "detail": "ELEX needs at least 3 public uploads to compare topics, lengths and timing. Until then, focus on "
                      "a consistent niche, strong first 2 seconds and clear captions.", "evidence": f"{len(vids)} public uploads found",
            "priority": "medium", "category": "consistency"}], "evidence": {}, "method": "rules"}
    med_vpd = statistics.median(v["vpd"] for v in vids)
    # topics
    kw_perf = defaultdict(list)
    for v in vids:
        for k in set(textutil.keywords(v["title"] + " " + " ".join(v.get("tags") or [])[:300], top=6)):
            kw_perf[k].append(v["vpd"])
    topics = sorted(({"topic": k, "videos": len(vs), "median_views_per_day": round(statistics.median(vs), 1),
                      "vs_channel": round(statistics.median(vs) / med_vpd, 2) if med_vpd else None}
                     for k, vs in kw_perf.items() if len(vs) >= 2), key=lambda x: -(x["vs_channel"] or 0))
    evidence["topics"] = topics[:12]
    strong = [t for t in topics if (t["vs_channel"] or 0) >= 1.5][:3]
    weak = [t for t in topics if (t["vs_channel"] or 1) <= 0.6][:3]
    if strong:
        recs.append({"title": f"Make follow-ups on “{strong[0]['topic']}”",
                     "detail": "These topics outperform your channel median. Build a connected series and link the videos to each other.",
                     "evidence": "; ".join(f"{t['topic']}: {t['vs_channel']}× median over {t['videos']} videos" for t in strong),
                     "priority": "high", "category": "topics"})
    if weak:
        recs.append({"title": "Rethink or reframe underperforming topics",
                     "detail": "Try a stronger hook or a different angle before dropping these topics entirely.",
                     "evidence": "; ".join(f"{t['topic']}: {t['vs_channel']}× median" for t in weak),
                     "priority": "medium", "category": "topics"})
    # duration
    by_len = defaultdict(list)
    for v in vids:
        by_len[_bucket(v["duration"])].append(v["vpd"])
    lens = sorted(({"length": k, "videos": len(vs), "median_views_per_day": round(statistics.median(vs), 1)}
                   for k, vs in by_len.items()), key=lambda x: -x["median_views_per_day"])
    evidence["lengths"] = lens
    if len(lens) >= 2 and lens[0]["videos"] >= 2:
        recs.append({"title": f"Your best-performing length is {lens[0]['length']}",
                     "detail": "Favour this length when choosing clip durations in AI Shorts Creator.",
                     "evidence": ", ".join(f"{l['length']}: {l['median_views_per_day']}/day (n={l['videos']})" for l in lens[:3]),
                     "priority": "medium", "category": "format"})
    # consistency
    pubs = sorted(v["_pub"] for v in vids)
    gaps = [(b - a).days for a, b in zip(pubs, pubs[1:])]
    if gaps:
        recent = [g for g in gaps[-10:]]
        med_gap = statistics.median(recent)
        evidence["median_days_between_uploads"] = med_gap
        last_gap = (now - pubs[-1]).days
        if med_gap > 7 or last_gap > 14:
            recs.append({"title": "Publish on a steadier schedule",
                         "detail": "Regular uploads give returning viewers a reason to come back. Use the Smart Scheduler to queue Shorts in advance.",
                         "evidence": f"Median gap between recent uploads: {med_gap:.0f} days; last upload {last_gap} days ago.",
                         "priority": "high", "category": "consistency"})
    # engagement
    eng = [v["engagement"] for v in vids if v["views"] >= 50]
    if eng:
        med_eng = statistics.median(eng)
        evidence["median_engagement_rate"] = round(med_eng * 100, 2)
        low = sorted([v for v in vids if v["views"] >= 50], key=lambda v: v["engagement"])[:3]
        if med_eng < 0.03:
            recs.append({"title": "Invite conversation",
                         "detail": "Ask one specific question near the end of each Short and reply to early comments (Comments page).",
                         "evidence": f"Median (likes+comments)/views is {med_eng * 100:.1f}%.",
                         "priority": "medium", "category": "engagement"})
    # retention from analytics
    top = ((analytics or {}).get("top_videos") or {})
    if top.get("available") and top.get("rows"):
        avp = [r.get("averageViewPercentage") for r in top["rows"] if r.get("averageViewPercentage") is not None]
        if avp:
            m = statistics.median(avp)
            evidence["median_average_view_percentage"] = round(m, 1)
            if m < 60:
                recs.append({"title": "Strengthen the first seconds",
                             "detail": "Open on the most interesting line (Hook Builder), cut pauses (silence removal) and keep captions on.",
                             "evidence": f"Median average view percentage across top videos is {m:.0f}%.",
                             "priority": "high", "category": "retention"})
        subs = [(r.get("subscribersGained") or 0, r.get("views") or 0, r.get("title")) for r in top["rows"]]
        conv = sorted(((s / v if v else 0), t) for s, v, t in subs if v >= 100)
        if conv:
            best = conv[-1]
            recs.append({"title": "Study your best subscriber converter",
                         "detail": "Reuse its structure and end with a direct, honest reason to subscribe.",
                         "evidence": f"“{best[1]}” gained {best[0] * 1000:.1f} subscribers per 1,000 views in this period.",
                         "priority": "medium", "category": "subscribers"})
    # titles
    long_titles = [v for v in vids if len(v["title"]) > 70]
    if len(long_titles) > len(vids) / 3:
        recs.append({"title": "Shorten titles", "detail": "Titles over ~70 characters get truncated, especially on Shorts.",
                     "evidence": f"{len(long_titles)} of {len(vids)} recent titles exceed 70 characters.",
                     "priority": "low", "category": "metadata"})
    narrative = None
    if ai.available():
        try:
            res = ai.chat_json("Given these computed channel statistics (JSON), write a short, honest growth summary "
                               "(3-5 sentences) for the creator. Only reference numbers present in the data; no promises "
                               "of growth and no tactics that manipulate metrics.\n" + ai.untrusted(str({"evidence": evidence, "recommendations": recs}), 6000)
                               + '\nReturn JSON {"summary":"..."}', max_tokens=400)
            narrative = res.get("summary")
        except ai.AIUnavailable:
            narrative = None
    return {"sample_size": len(vids), "channel_median_views_per_day": round(med_vpd, 1), "recommendations": recs,
            "evidence": evidence, "narrative": narrative, "method": "rules over your real channel data" + (" + AI summary" if narrative else ""),
            "top_recent": sorted(({k: v[k] for k in ("id", "title", "views", "vpd", "duration", "thumbnail", "url")} for v in vids),
                                 key=lambda x: -x["vpd"])[:8]}
