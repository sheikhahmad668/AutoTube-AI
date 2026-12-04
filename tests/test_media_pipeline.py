"""Media validation, analysis, captions and real FFmpeg rendering."""
import json
import os

from conftest import needs_ffmpeg

from app.services import analysis as an
from app.services import captions as cap
from app.services import media, render
from app.services.textutil import hook_score, keywords, sentences_from_transcript


@needs_ffmpeg
def test_probe_and_validate(ctx, sample_video):
    info = media.summarize_probe(media.probe(sample_video))
    assert info["width"] == 640 and info["height"] == 360
    assert 39 <= info["duration"] <= 41
    assert info["has_audio"] and info["vcodec"] == "h264"
    errors, warnings = media.validate(info, info["size"], 10 ** 12)
    assert errors == []


@needs_ffmpeg
def test_corrupt_file_is_rejected(ctx, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video at all" * 100)
    import pytest
    from app.jobs import JobFailed
    with pytest.raises(JobFailed) as e:
        media.probe(str(bad))
    assert "corrupted" in str(e.value) or "could not read" in str(e.value)


def test_validate_rules():
    errors, warnings = media.validate({"has_video": False, "duration": 0, "vcodec": None, "has_audio": False,
                                       "width": None, "height": None}, 100, 10 ** 9)
    assert any("No video stream" in e for e in errors)
    assert any("zero duration" in e for e in errors)
    assert any("No audio" in w for w in warnings)


@needs_ffmpeg
def test_silence_and_loudness(ctx, sample_video):
    sil = an.detect_silences(sample_video, 40)
    assert len(sil) >= 5  # tone is muted 2s out of every 6s
    loud = an.loudness_profile(sample_video, 40)
    assert len(loud["db"]) >= 75
    vis = an.visual_profile(sample_video, 640, 360, 40)
    assert len(vis["motion"]) >= 38 and "luma" in vis


def test_speech_intervals_cut_long_pauses():
    keep = an.speech_intervals([[2.0, 4.0], [6.0, 6.3]], 0, 10)
    assert keep[0][0] == 0 and keep[0][1] < 2.2 and keep[1][0] > 3.8
    assert sum(e - s for s, e in keep) < 10


def test_transcript_candidates_end_on_sentences():
    words, t = [], 0.0
    text = ("Why do most beginners fail at Python? They skip the basics. Here is the secret of decorators. "
            "A decorator wraps a function. It adds behavior without changing code. That is why it matters. ") * 6
    for w in text.split():
        words.append({"start": round(t, 2), "end": round(t + 0.35, 2), "word": w})
        t += 0.4
    transcript = {"segments": [{"start": 0, "end": t, "text": text, "words": words}]}
    a = {"duration": t, "scenes": [], "silences": [], "loudness": {"db": [-20] * int(t * 2), "window": 0.5},
         "visual": {}, "keywords": keywords(text)}
    cands = an.generate_candidates(a, transcript, 20, 3)
    assert 1 <= len(cands) <= 3
    for c in cands:
        assert 14 <= c["end"] - c["start"] <= 26
        assert c["sub"]["completeness"] >= 70
        assert "not a prediction" in c["explanation"]
    # non-overlapping
    cs = sorted(cands, key=lambda c: c["start"])
    for x, y in zip(cs, cs[1:]):
        assert y["start"] >= x["end"] - 0.15 * (x["end"] - x["start"])


def test_hook_score_signals():
    strong, _ = hook_score("Why do 90% of people fail at this?")
    weak, reasons = hook_score("um so yeah anyway we were talking about the stuff from before and some other things")
    assert strong > weak
    assert any("filler" in r for r in reasons)


def test_caption_remap_and_exports():
    words = [{"start": 10 + i * 0.5, "end": 10 + i * 0.5 + 0.4, "word": w} for i, w in enumerate("one two three four five six".split())]
    keep = [[0, 1.2], [2.0, 3.0]]  # relative to clip start 10
    cues = cap.build_cues(words, 10, 13, keep, 1.0, wpl=3)
    texts = " ".join(c["text"] for c in cues)
    assert "one" in texts and "six" in texts
    assert "four" not in texts  # word inside the removed pause is dropped
    srt = cap.to_srt(cues)
    assert srt.startswith("1\n00:00:00,000 -->")
    assert cap.to_vtt(cues).startswith("WEBVTT")
    for style in cap.CAPTION_STYLES:
        ass = cap.to_ass(cues, style, "lower", 1.0, None, "Hook!")
        assert "[Events]" in ass and "Dialogue:" in ass


def test_face_crop_expression_is_clamped():
    track = [(t, 0.95 if t > 5 else 0.1) for t in range(12)]
    expr = render._face_crop_expr(track, 1280, 404, 12)
    assert expr.startswith("if(lt(t,")
    nums = [float(x) for x in __import__("re").findall(r"(?<![\w.])(\d+\.\d+)(?=\+)", expr)]
    assert all(0 <= n <= 1280 - 404 for n in nums)


def test_spec_validation_limits():
    import pytest
    from app.jobs import JobFailed
    spec = {"start": 0, "end": 200, "speed": 1.0}
    with pytest.raises(JobFailed):
        render.validate_spec(spec, 300)
    spec = {"start": 0, "end": 200, "speed": 1.2}  # 166s output is OK
    render.validate_spec(spec, 300)
    with pytest.raises(JobFailed):
        render.validate_spec({"start": 5, "end": 4, "speed": 1}, 300)


@needs_ffmpeg
def test_full_render_9x16_with_captions(app, client, sample_video, sync_ctx):
    """Import -> analyze -> render, executed synchronously through the real handlers."""
    from app import tasks
    from app.extensions import db
    from app.models import Clip, Project, SourceVideo
    with app.app_context():
        p = Project(name="Render test")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, path=sample_video, original_name="sample.mp4", rights_confirmed=True)
        db.session.add(s)
        db.session.commit()
        tasks.import_job(sync_ctx, {"source_id": s.id})
        s = db.session.get(SourceVideo, s.id)
        assert s.thumb_path and os.path.exists(s.thumb_path)
        a, created = tasks.run_analysis(sync_ctx, s, 15, 2)
        assert created, "analysis should produce candidates"
        clip = created[0]
        spec = render.default_spec(clip, "viral_podcast")
        spec["captions"]["overrides"] = [{"start": clip.start + 0.2, "end": clip.start + 2.5, "text": "Captions are burned in"}]
        spec["hook_overlay"] = {"enabled": True, "text": "Watch this"}
        clip.edit_spec = spec
        db.session.commit()
        meta = tasks.do_render(sync_ctx, clip)
        clip = db.session.get(Clip, clip.id)
        assert clip.status == "ready"
        assert meta["width"] == 1080 and meta["height"] == 1920
        assert meta["captions"] >= 1
        info = media.summarize_probe(media.probe(clip.output_path))
        assert info["vcodec"] == "h264" and info["acodec"] == "aac"
        assert clip.viral and 0 <= clip.viral["overall"] <= 100 and "NOT" in clip.viral["disclaimer"]
        r = client.get(f"/media/clip/{clip.id}/video", headers={"Range": "bytes=0-99"})
        assert r.status_code == 206  # seekable streaming


@needs_ffmpeg
def test_enhancement_preview(app, sample_video, sync_ctx):
    from app import tasks
    from app.extensions import db
    from app.models import Clip, Project, SourceVideo
    with app.app_context():
        p = Project(name="Enh test")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, path=sample_video, original_name="s.mp4", duration=40, width=640, height=360,
                        acodec="aac")
        db.session.add(s)
        db.session.commit()
        res = tasks.enhance_job(sync_ctx, {"input_kind": "source", "input_id": s.id, "options": {
            "preset": "fast_preview", "quality": "fast", "denoise": 0.5, "sharpen": 0.6, "brightness": 0.05,
            "temperature": 5600, "auto_levels": True, "stabilize": True, "audio_denoise": True, "target_height": 720}})
        out = db.session.get(Clip, res["clip_id"])
        assert out.kind == "enhanced" and out.status == "ready"
        assert out.output_meta["height"] == 720 and out.output_meta["preview_only"]
        assert os.path.exists(sample_video)  # original untouched


@needs_ffmpeg
def test_face_detector_available_and_scans(ctx, sample_video):
    """OpenCV 4.x (Haar or YuNet) and 5.x (YuNet) must both give a working detector."""
    backend = an.face_backend()
    assert backend in ("yunet", "haar")
    vis = an.visual_profile(sample_video, 640, 360, 40)
    assert vis["faces_available"] and len(vis["faces"]) >= 38


def test_transcription_failure_does_not_stop_analysis(app, sample_video, sync_ctx):
    from unittest import mock
    from app import tasks
    from app.extensions import db
    from app.models import Project, SourceVideo
    with app.app_context():
        p = Project(name="no-net")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, path=sample_video, original_name="s.mp4", rights_confirmed=True)
        db.session.add(s)
        db.session.commit()
        tasks.import_job(sync_ctx, {"source_id": s.id})
        s = db.session.get(SourceVideo, s.id)
        with mock.patch("app.services.transcription.transcribe", side_effect=OSError("network unreachable")):
            a, created = tasks.run_analysis(sync_ctx, s, 15, 2)
        assert s.transcript_status == "failed" and created
        assert any("Transcription failed" in m for m in sync_ctx.logs)


@needs_ffmpeg
def test_single_pass_scan_matches_separate_passes(app, sample_video):
    from app.services import analysis as an
    with app.app_context():
        scenes_old = an.detect_scenes(sample_video, 40)
        vis_old = an.visual_profile(sample_video, 640, 360, 40)
        scenes_new, vis_new = an.scan_video(sample_video, 640, 360, 40)
    assert scenes_new == scenes_old
    assert vis_new["motion"] == vis_old["motion"] and vis_new["blank"] == vis_old["blank"]
    assert len(vis_new["faces"]) == len(vis_old["faces"])


@needs_ffmpeg
def test_transcription_audio_is_decoded_without_pyav(app, sample_video, tmp_path):
    """faster-whisper gets a numpy array (not a path), so the PyAV 'metadata_errors' crash cannot happen."""
    from app.services import media
    from app.services import transcription as tr
    with app.app_context():
        wav = str(tmp_path / "a.wav")
        media.extract_audio(sample_video, wav)
        audio = tr._read_wav_16k(wav)
    assert audio.dtype.name == "float32" and 39 * 16000 < len(audio) < 41 * 16000
    assert float(abs(audio).max()) <= 1.0


@needs_ffmpeg
def test_reanalysis_reuses_signals(app, sample_video, sync_ctx):
    from app import tasks
    from app.extensions import db
    from app.models import Project, SourceVideo
    with app.app_context():
        p = Project(name="reuse", status="ready")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, source_type="upload", original_name="s.mp4", path=sample_video,
                        proxy_path=sample_video, duration=40.0, width=640, height=360, acodec="aac", vcodec="h264")
        db.session.add(s)
        db.session.commit()
        a1, _ = tasks.run_analysis(sync_ctx, s, 15, 2)
        a2, created = tasks.run_analysis(sync_ctx, s, 20, 1)
    assert a1["signal_signature"] and a2["scenes"] == a1["scenes"]
    assert any("Reusing scene" in m for m in sync_ctx.logs) and created
