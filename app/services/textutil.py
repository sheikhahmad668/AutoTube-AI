"""Lightweight, dependency-free text analysis used when no AI provider is set
and as grounding data for AI prompts."""
import math
import re
from collections import Counter

STOPWORDS = set("""
a about above after again against all also am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each few
for from further get got gonna had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers
herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself just know let's like
me more most mustn't my myself no nor not now of off on once only or other ought our ours ourselves out over own
really right same say says said see shan't she she'd she'll she's should shouldn't so some such than that that's
the their theirs them themselves then there there's these they they'd they'll they're they've thing things think
this those through to too um uh under until up very was wasn't we we'd we'll we're we've were weren't what what's
when when's where where's which while who who's whom why why's will with won't would wouldn't yeah yes you you'd
you'll you're you've your yours yourself yourselves okay ok go going want one two also actually basically
literally kind sort lot lots mean well oh hey guys gonna wanna gotta stuff way make made much many even still
back thing come came take took look looking hai ka ki ke ko se mein main aur ye yeh woh wo bhi tha thi the na nahi
hain ho kya
""".split())

HOOK_WORDS = {"secret", "secrets", "mistake", "mistakes", "never", "always", "why", "how", "truth", "nobody",
              "everyone", "best", "worst", "biggest", "simple", "easy", "fast", "stop", "warning", "surprising",
              "shocking", "important", "reason", "trick", "hack", "free", "money", "learn", "discover", "actually",
              "problem", "solution", "wrong", "real", "first", "only", "exactly", "changed", "imagine", "here's"}
HOOK_STARTS = ("you ", "your ", "imagine", "here's", "here is", "the secret", "the truth", "what if", "did you",
               "have you", "this is why", "the reason", "stop ", "never ", "most people")
FILLER_STARTS = ("um", "uh", "so", "and", "but", "like", "yeah", "okay", "ok", "well", "anyway", "also", "because")

WORD_RE = re.compile(r"[A-Za-zÀ-ɏ؀-ۿऀ-ॿ][A-Za-z0-9'À-ɏ؀-ۿऀ-ॿ\-]*")


def tokens(text):
    return [t.lower().strip("'-") for t in WORD_RE.findall(text or "")]


def content_tokens(text):
    return [t for t in tokens(text) if t not in STOPWORDS and len(t) > 2 and not t.isdigit()]


def keywords(text, top=20, ref_counts=None, ref_total=None):
    toks = content_tokens(text)
    if not toks:
        return []
    uni = Counter(toks)
    bi = Counter(f"{a} {b}" for a, b in zip(toks, toks[1:]) if a != b)
    scored = {}
    for w, c in uni.items():
        idf = 1.0
        if ref_counts is not None and ref_total:
            idf = math.log(1 + ref_total / (1 + ref_counts.get(w, 0)))
        scored[w] = c * idf
    for p, c in bi.items():
        if c >= 2:
            scored[p] = c * 1.8
    ranked = sorted(scored.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for k, _ in ranked:
        if any(k in o.split() for o in out if " " in o):
            continue
        out.append(k)
        if len(out) >= top:
            break
    return out


def split_sentences_from_words(words, max_words=32, gap=0.9):
    sents, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end_punct = w["word"].rstrip().endswith((".", "?", "!", "۔", "؟", "।"))
        long_gap = nxt is not None and nxt["start"] - w["end"] > gap
        if end_punct or long_gap or len(cur) >= max_words or nxt is None:
            text = " ".join(x["word"] for x in cur).strip()
            if text:
                sents.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": text,
                              "terminal": end_punct})
            cur = []
    return sents


def sentences_from_transcript(transcript):
    words = []
    for seg in transcript.get("segments", []):
        if seg.get("words"):
            words.extend(seg["words"])
        else:
            toks = seg["text"].split()
            if toks:
                step = (seg["end"] - seg["start"]) / len(toks)
                words.extend({"start": seg["start"] + i * step, "end": seg["start"] + (i + 1) * step, "word": t}
                             for i, t in enumerate(toks))
    return split_sentences_from_words(words)


def hook_score(sentence):
    s = (sentence or "").strip()
    low = s.lower()
    toks = tokens(s)
    score = 40
    reasons = []
    if "?" in s:
        score += 15
        reasons.append("opens with a question")
    if re.search(r"\d", s):
        score += 10
        reasons.append("includes a specific number")
    hw = [t for t in toks if t in HOOK_WORDS]
    if hw:
        score += min(15, 6 * len(hw))
        reasons.append(f"uses attention words ({', '.join(sorted(set(hw))[:3])})")
    if low.startswith(HOOK_STARTS):
        score += 10
        reasons.append("speaks directly to the viewer")
    if 4 <= len(toks) <= 18:
        score += 8
    elif len(toks) > 28:
        score -= 10
        reasons.append("opening sentence is long")
    if toks and toks[0] in FILLER_STARTS:
        score -= 15
        reasons.append(f"starts with a filler word ('{toks[0]}')")
    return max(0, min(100, score)), reasons


def summarize_extractive(sentences, kws, n=4):
    if not sentences:
        return ""
    kwset = set(k for k in kws[:25])
    scored = []
    for i, s in enumerate(sentences):
        toks = content_tokens(s["text"])
        if len(toks) < 4:
            continue
        hit = sum(1 for t in toks if t in kwset)
        scored.append((hit / math.sqrt(len(toks)), i))
    best = sorted(sorted(scored, reverse=True)[:n], key=lambda x: x[1])
    return " ".join(sentences[i]["text"] for _, i in best)


def title_case(s):
    small = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by"}
    words = s.split()
    return " ".join(w if (i and w.lower() in small) else (w[:1].upper() + w[1:]) for i, w in enumerate(words))


def trim_to(s, n):
    s = (s or "").strip()
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",;:-") + "…"
