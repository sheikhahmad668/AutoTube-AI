"""Speech-to-text behind a provider-independent interface.

Providers:
  faster_whisper  local model (pip install faster-whisper); free, runs on CPU/GPU
  openai          OpenAI audio transcription API (needs OpenAI API key)
  none            transcription disabled; analysis falls back to audio + scene signals

Output format (stored as JSON):
  {"language": "en", "provider": "...", "word_timing": true,
   "segments": [{"start": 0.0, "end": 3.2, "text": "...", "words": [{"start":..,"end":..,"word":".."}]}]}
"""
import json
import os
import tempfile

import requests

from ..jobs import JobFailed
from ..utils import get_secret, get_setting
from . import media


def available_providers():
    out = {"faster_whisper": False, "openai": bool(get_secret("openai_api_key"))}
    try:
        import faster_whisper  # noqa: F401
        out["faster_whisper"] = True
    except Exception:
        pass
    return out


def resolve_provider():
    choice = get_setting("transcription_provider") or "auto"
    avail = available_providers()
    if choice == "none":
        return None
    if choice in avail:
        if not avail[choice]:
            raise JobFailed(f"Transcription provider '{choice}' is selected but not available. "
                            + ("Install it with: pip install faster-whisper" if choice == "faster_whisper"
                               else "Add an OpenAI API key in Settings > Credentials."))
        return choice
    if avail["faster_whisper"]:
        return "faster_whisper"
    if avail["openai"]:
        return "openai"
    return None


def transcribe(src_path, duration, ctx=None, language=None):
    provider = resolve_provider()
    if provider is None:
        return None
    if provider == "faster_whisper":
        return _faster_whisper(src_path, duration, ctx, language)
    return _openai(src_path, duration, ctx, language)


_MODEL_CACHE = {}


def _faster_whisper(src, duration, ctx, language):
    from faster_whisper import WhisperModel
    size = get_setting("whisper_model") or "base"
    if size not in _MODEL_CACHE:
        if ctx:
            ctx.progress(None, f"Loading Whisper '{size}' model (first run downloads it)", force=True)
        threads = max(1, (os.cpu_count() or 4) - 1)
        loaded = None
        # Already-downloaded model: load it offline (no Hugging Face network round-trips on every start).
        for kw in ({"device": "auto", "compute_type": "auto", "local_files_only": True},
                   {"device": "auto", "compute_type": "auto"}):
            try:
                loaded = WhisperModel(size, cpu_threads=threads, **kw)
                break
            except Exception:
                continue
        if loaded is None:
            try:
                loaded = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=threads)
            except Exception as exc:
                raise JobFailed(f"Could not load the Whisper '{size}' speech model ({exc.__class__.__name__}: {str(exc)[:200]}). "
                                "The first use downloads it from Hugging Face (base is about 150 MB) — check your internet "
                                "connection and retry, pick a smaller model (tiny) or use OpenAI in Settings > AI.") from exc
        _MODEL_CACHE[size] = loaded
    model = _MODEL_CACHE[size]
    with tempfile.TemporaryDirectory() as td:
        wav = os.path.join(td, "audio.wav")
        media.extract_audio(src, wav)
        # Pass decoded samples, not a file path: faster-whisper's own file decoder calls
        # av.open(..., metadata_errors=...), which PyAV 14+ no longer accepts ("unexpected keyword
        # argument 'metadata_errors'"). Our WAV is already 16 kHz mono, exactly what Whisper needs.
        audio = _read_wav_16k(wav)
        segments_iter, info = model.transcribe(audio, language=language or None, word_timestamps=True,
                                               vad_filter=True, beam_size=_beam_size(model))
        segments = []
        for seg in segments_iter:
            words = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word.strip()}
                     for w in (seg.words or [])]
            segments.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": seg.text.strip(),
                             "words": words})
            if ctx:
                ctx.progress(5 + 45 * min(1, seg.end / max(duration, 1)), f"Transcribing: {seg.end:,.0f}s of {duration:,.0f}s")
                ctx.check()
    return {"language": info.language, "language_probability": round(info.language_probability, 3),
            "provider": f"faster-whisper ({size})", "word_timing": True, "segments": segments}


def _read_wav_16k(path):
    """16 kHz mono PCM16 WAV -> float32 numpy array in [-1, 1] (what faster-whisper expects)."""
    import wave

    import numpy as np
    with wave.open(path, "rb") as wf:
        if wf.getsampwidth() != 2 or wf.getnchannels() != 1 or wf.getframerate() != 16000:
            raise JobFailed("Unexpected audio format for transcription.")
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _beam_size(model):
    """Beam search 5 on a GPU; greedy-ish (2) on CPU, which is roughly twice as fast with little accuracy loss."""
    try:
        return 5 if getattr(model.model, "device", "cpu") == "cuda" else 2
    except Exception:
        return 2


def _openai(src, duration, ctx, language):
    key = get_secret("openai_api_key")
    chunk = 600.0  # 10-minute chunks keep each request well under the 25 MB API limit
    segments = []
    lang = None
    with tempfile.TemporaryDirectory() as td:
        n = int(duration // chunk) + 1
        for i in range(n):
            start = i * chunk
            if start >= duration:
                break
            if ctx:
                ctx.check()
                ctx.progress(5 + 45 * i / n, f"Transcribing chunk {i + 1} of {n} (OpenAI)", force=True)
            mp3 = os.path.join(td, f"c{i}.mp3")
            media.extract_audio(src, mp3, start=start, length=min(chunk, duration - start), codec="mp3")
            with open(mp3, "rb") as fh:
                data = [("model", "whisper-1"), ("response_format", "verbose_json"),
                        ("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")]
                if language:
                    data.append(("language", language))
                try:
                    r = requests.post("https://api.openai.com/v1/audio/transcriptions",
                                      headers={"Authorization": f"Bearer {key}"},
                                      files={"file": ("audio.mp3", fh, "audio/mpeg")}, data=data, timeout=600)
                except requests.RequestException as exc:
                    raise JobFailed(f"Could not reach the OpenAI transcription API: {exc}") from exc
            if r.status_code != 200:
                raise JobFailed(f"OpenAI transcription failed (HTTP {r.status_code}): {r.text[:300]}")
            js = r.json()
            lang = lang or js.get("language")
            words = js.get("words") or []
            for seg in js.get("segments") or []:
                s0, s1 = seg["start"] + start, seg["end"] + start
                seg_words = [{"start": round(w["start"] + start, 3), "end": round(w["end"] + start, 3),
                              "word": w["word"].strip()} for w in words
                             if seg["start"] - 0.05 <= w["start"] < seg["end"] + 0.05]
                segments.append({"start": round(s0, 3), "end": round(s1, 3), "text": seg["text"].strip(),
                                 "words": seg_words})
    return {"language": lang, "provider": "openai whisper-1", "word_timing": True, "segments": segments}


def load(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def words_in_range(transcript, start, end):
    """All words between start and end (source time). Falls back to evenly spaced
    words inside each segment if the provider gave no word timing."""
    out = []
    if not transcript:
        return out
    for seg in transcript.get("segments", []):
        if seg["end"] < start or seg["start"] > end:
            continue
        words = seg.get("words") or []
        if not words:
            toks = seg["text"].split()
            if not toks:
                continue
            step = (seg["end"] - seg["start"]) / len(toks)
            words = [{"start": seg["start"] + i * step, "end": seg["start"] + (i + 1) * step, "word": t, "approx": True}
                     for i, t in enumerate(toks)]
        for w in words:
            mid = (w["start"] + w["end"]) / 2
            if start <= mid <= end:
                out.append(dict(w))
    return out


def text_in_range(transcript, start, end):
    return " ".join(w["word"] for w in words_in_range(transcript, start, end)).strip()
