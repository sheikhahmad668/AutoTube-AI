"""YouTube link import: URL safety, quality selection, download->import->auto chain (YouTube simulated)."""
import os
import shutil
from unittest import mock

import pytest
from conftest import needs_ffmpeg

from app.extensions import db
from app.models import Job, Project, SourceVideo, Upload
from app.services import downloader


@pytest.mark.parametrize("url,vid", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("youtube.com/watch?v=dQw4w9WgXcQ&list=PL123&t=42", "dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ?si=abc", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://m.youtube.com/live/dQw4w9WgXcQ?feature=share", "dQw4w9WgXcQ"),
    ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
])
def test_accepts_youtube_video_links(url, vid):
    canonical, got = downloader.normalize_url(url)
    assert got == vid and canonical == f"https://www.youtube.com/watch?v={vid}"


@pytest.mark.parametrize("url", ["https://evil.example.com/watch?v=dQw4w9WgXcQ", "http://127.0.0.1:5000/api/settings",
                                 "file:///C:/Windows/win.ini", "https://www.youtube.com/playlist?list=PL123",
                                 "https://youtube.com.evil.net/watch?v=dQw4w9WgXcQ", ""])
def test_rejects_non_youtube_and_playlists(url):
    with pytest.raises(ValueError):
        downloader.normalize_url(url)


def test_quality_labels_and_error_messages():
    assert downloader.quality_label(2160, 60) == "4K (2160p) 60fps"
    assert downloader.quality_label(1080, 30) == "1080p"
    assert "bot" in downloader.explain_error(Exception("ERROR: Sign in to confirm you're not a bot"))
    assert "private" in downloader.explain_error(Exception("ERROR: Private video")).lower()


def _fake_info(vid="abcdefghijk"):
    return {"id": vid, "title": "My Python Talk", "channel": "Elex Tech", "channel_id": "UC123", "duration": 40,
            "license": "Creative Commons Attribution license (reuse allowed)", "webpage_url": f"https://www.youtube.com/watch?v={vid}",
            "formats": [{"format_id": "401", "height": 2160, "fps": 60, "vcodec": "av01", "acodec": "none", "dynamic_range": "SDR", "filesize": 900_000_000},
                        {"format_id": "137", "height": 1080, "fps": 30, "vcodec": "avc1", "acodec": "none", "dynamic_range": "SDR"},
                        {"format_id": "251", "vcodec": "none", "acodec": "opus", "abr": 160, "filesize": 9_000_000}],
            "requested_formats": [{"height": 2160, "fps": 60, "vcodec": "av01", "acodec": "none"}, {"vcodec": "none", "acodec": "opus"}]}


class FakeYDL:
    def __init__(self, source_video, opts):
        self.src, self.opts = source_video, opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return _fake_info()

    def process_ie_result(self, info, download=True):
        out = self.opts["outtmpl"].replace("%(ext)s", "mkv")
        for hook in self.opts.get("progress_hooks", []):
            hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "info_dict": {"height": 2160, "fps": 60, "vcodec": "av01"}})
            hook({"status": "finished"})
        shutil.copy(self.src, out)
        return {**info, "requested_downloads": [{"filepath": out}]}

    def prepare_filename(self, info):
        return self.opts["outtmpl"].replace("%(ext)s", "mkv")


def test_inspect_summary_reports_4k_and_licence(app, client):
    with mock.patch.object(downloader, "available", return_value=True), \
         mock.patch.object(downloader, "_ydl", side_effect=lambda opts: FakeYDL(None, opts)):
        r = client.post("/api/imports/url/inspect", json={"url": "https://youtu.be/abcdefghijk"})
    d = r.json["data"]
    assert r.status_code == 200 and d["max_height"] == 2160 and d["quality_label"] == "4K (2160p) 60fps"
    assert d["creative_commons"] and d["estimated_bytes"] == 909_000_000 and d["heights"][0] == 2160


def test_link_import_requires_rights_and_valid_link(client):
    with mock.patch.object(downloader, "available", return_value=True):
        assert client.post("/api/imports/url", json={"url": "https://youtu.be/abcdefghijk"}).status_code == 422
        r = client.post("/api/imports/url", json={"url": "https://vimeo.com/123", "rights_confirmed": True})
        assert r.status_code == 422 and r.json["error"]["code"] == "bad_url"
        r = client.post("/api/imports/url", json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": True, "max_height": 999})
        assert r.status_code == 422


@needs_ffmpeg
def test_download_import_and_auto_chain(app, client, sample_video, sync_ctx):
    from app import tasks
    with mock.patch.object(downloader, "available", return_value=True):
        r = client.post("/api/imports/url", json={"url": "https://www.youtube.com/watch?v=abcdefghijk", "rights_confirmed": True,
                                                  "after": "auto", "auto": {"clip_count": 1, "clip_length": 15, "edit_preset": "minimal",
                                                                            "quality": "fast"}})
    assert r.status_code == 201, r.json
    job_id = r.json["data"]["job"]["id"]
    with mock.patch.object(downloader, "available", return_value=True):
        r2 = client.post("/api/imports/url", json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": True,
                                                   "max_height": "original", "after": "none"})
    assert r2.status_code == 201 and r2.json["data"]["job"]["params"]["max_height"] is None
    with app.app_context():
        job = db.session.get(Job, job_id)
        assert job.type == "import_url" and job.params["max_height"] == 1080  # 1080p by default (Shorts are 1080x1920)
        with mock.patch.object(downloader, "available", return_value=True), \
             mock.patch.object(downloader, "_ydl", side_effect=lambda opts: FakeYDL(sample_video, opts)):
            res = tasks.import_url_job(sync_ctx, job.params)
        src = db.session.get(SourceVideo, job.params["source_id"])
        assert src.path.endswith(".mkv") and os.path.exists(src.path) and src.duration > 30
        assert src.project.name == "My Python Talk" and src.project.status == "ready"
        assert (src.meta["youtube"]["license"] or "").startswith("Creative Commons")
        nxt = db.session.get(Job, res["next_job"])
        assert nxt.type == "workflow" and nxt.params["config"]["clip_count"] == 1 and "preset_id" not in nxt.params
        # run the quick full-auto pipeline synchronously: analyze -> render -> SEO -> drafts (never published)
        out = tasks.workflow_job(sync_ctx, nxt.params)
        assert out["rendered"], sync_ctx.logs
        ups = [db.session.get(Upload, u) for u in out["uploads"]]
        assert ups and all(u.state == "draft" and u.channel_db_id is None for u in ups)


def test_credit_line_for_creative_commons_and_owned_sources(app):
    from app.models import Channel, Clip
    from app.services import intelligence
    with app.app_context():
        p = Project(name="cc")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, source_type="youtube", meta={"youtube": {
            "id": "aqz-KE-bpKQ", "title": "Big Buck Bunny", "channel": "Blender", "channel_id": "UCblender",
            "license": "Creative Commons Attribution license (reuse allowed)", "webpage_url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ"}})
        db.session.add(s)
        db.session.flush()
        c = Clip(project_id=p.id, source_id=s.id, title="x", start=0, end=10)
        db.session.add(c)
        db.session.commit()
        desc = intelligence.with_attribution("Great moment.", c)
        assert desc.endswith("Credit: “Big Buck Bunny” by Blender — https://www.youtube.com/watch?v=aqz-KE-bpKQ (licensed CC BY)")
        assert intelligence.with_attribution(desc, c) == desc  # never duplicated
        db.session.add(Channel(channel_id="UCblender", title="Blender"))
        db.session.commit()
        assert intelligence.attribution_for(c).startswith("Full video:")


def test_creative_commons_search_uses_official_filter(app):
    from app.services import youtube
    client = mock.Mock()
    client.search.return_value.list.return_value.execute.return_value = {"items": [{"id": {"videoId": "aqz-KE-bpKQ"}}]}
    client.videos.return_value.list.return_value.execute.return_value = {"items": [{
        "id": "aqz-KE-bpKQ", "snippet": {"title": "Big Buck Bunny", "channelTitle": "Blender", "channelId": "UCb", "publishedAt": "2014-11-10T00:00:00Z"},
        "statistics": {"viewCount": "100"}, "contentDetails": {"duration": "PT10M35S"}, "status": {"license": "creativeCommon"}}]}
    with app.app_context(), mock.patch.object(youtube, "public_client", return_value=(client, "api_key")):
        res = youtube.search_topic("bunny", "PK", creative_commons=True)
    assert client.search.return_value.list.call_args.kwargs["videoLicense"] == "creativeCommon"
    assert res["items"][0]["creative_commons"] and "Creative Commons" in res["label"]


def test_restart_endpoint_refuses_outside_windows(client):
    import os as _os
    if _os.name == "nt":
        pytest.skip("would really restart on Windows")
    assert client.post("/api/system/restart").status_code == 400
