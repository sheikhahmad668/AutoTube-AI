"""API validation, security and YouTube integration (Google APIs are mocked)."""
import io
import json
import os
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

from app.extensions import db
from app.models import Channel, Clip, Project, SourceVideo, Upload


# ------------------------------------------------------------------ helpers
def make_channel(app, title="Test Channel", status="connected"):
    from app.utils import encrypt
    with app.app_context():
        ch = Channel.query.filter_by(channel_id="UC123").first() or Channel(channel_id="UC123")
        ch.title, ch.status, ch.is_active = title, status, True
        ch.enc_token = encrypt(json.dumps({"token": "ya29.fake", "refresh_token": "1//r", "client_id": "x", "client_secret": "y",
                                           "token_uri": "https://oauth2.googleapis.com/token"}))
        ch.uploads_playlist = "UU123"
        db.session.add(ch)
        db.session.commit()
        return ch.id


def make_ready_clip(app, tmp_path):
    with app.app_context():
        p = Project(name="API test")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, path=str(tmp_path / "src.mp4"), duration=120, width=1920, height=1080)
        db.session.add(s)
        db.session.flush()
        from app.utils import storage
        out = storage("renders") / f"apitest_{p.id}.mp4"
        out.write_bytes(b"\x00" * 2048)
        c = Clip(project_id=p.id, source_id=s.id, title="A Short", start=1, end=30, status="ready", output_path=str(out),
                 transcript_text="python decorators wrap functions")
        db.session.add(c)
        db.session.commit()
        return c.id


# ------------------------------------------------------------------ security
def test_csrf_required_for_api_writes(app):
    app.config["SKIP_CSRF"] = False
    try:
        c = app.test_client()
        r = c.put("/api/settings", json={"theme": "light"})
        assert r.status_code == 403 and r.json["error"]["code"] == "csrf_failed"
        c.get("/")  # obtains a session token
        with c.session_transaction() as s:
            tok = s["_csrf"]
        r = c.put("/api/settings", json={"theme": "light"}, headers={"X-ELEX-CSRF": tok})
        assert r.status_code == 200
    finally:
        app.config["SKIP_CSRF"] = True


def test_media_route_blocks_path_traversal(app, client):
    with app.app_context():
        p = Project(name="trav")
        db.session.add(p)
        db.session.flush()
        s = SourceVideo(project_id=p.id, path="/etc/passwd", thumb_path="/etc/passwd")
        db.session.add(s)
        db.session.commit()
        sid = s.id
    assert client.get(f"/media/source/{sid}/thumb").status_code == 404
    assert client.get(f"/media/source/{sid}/original").status_code == 404


def test_secrets_are_write_only_and_encrypted(app, client):
    r = client.put("/api/settings/credentials", json={"openai_api_key": "sk-testsecret1234567890"})
    assert r.status_code == 200
    body = client.get("/api/settings").get_data(as_text=True)
    assert "sk-testsecret" not in body
    with app.app_context():
        from app.models import Secret
        row = db.session.get(Secret, "openai_api_key")
        assert "sk-test" not in row.enc_value
        from app.utils import get_secret
        assert get_secret("openai_api_key") == "sk-testsecret1234567890"
    client.put("/api/settings/credentials", json={"openai_api_key": ""})


def test_settings_validation(client):
    assert client.put("/api/settings", json={"timezone": "Mars/Olympus"}).status_code == 422
    r = client.put("/api/settings", json={"timezone": "Asia/Karachi", "max_concurrent_jobs": "99", "unknown_key": 1})
    assert r.status_code == 200 and r.json["data"]["max_concurrent_jobs"] == 8 and "unknown_key" not in r.json["data"]


def test_import_validation(client):
    r = client.post("/api/imports", data={"file": (io.BytesIO(b"x"), "notes.txt"), "rights_confirmed": "1"},
                    content_type="multipart/form-data")
    assert r.status_code == 415
    r = client.post("/api/imports", data={"file": (io.BytesIO(b"x"), "clip.mp4")}, content_type="multipart/form-data")
    assert r.status_code == 422 and "permission" in r.json["error"]["message"]


def test_client_secret_upload_and_oauth_url(app, client):
    bad = client.post("/api/settings/client-secret", data={"file": (io.BytesIO(b'{"foo":1}'), "c.json")},
                      content_type="multipart/form-data")
    assert bad.status_code == 422
    cfg = {"web": {"client_id": "123.apps.googleusercontent.com", "client_secret": "abc",
                   "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}}
    r = client.post("/api/settings/client-secret", data={"file": (io.BytesIO(json.dumps(cfg).encode()), "c.json")},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    r = client.get("/api/youtube/connect")
    url = r.json["data"]["url"]
    assert url.startswith("https://accounts.google.com/") and "youtube.upload" in url and "access_type=offline" in url
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A5000%2Fapi%2Fyoutube%2Fcallback" in url
    # callback with a forged state is rejected (CSRF protection)
    r = client.get("/api/youtube/callback?state=forged&code=x")
    assert r.status_code == 302 and "state_mismatch" in r.headers["Location"]


# ------------------------------------------------------------------ uploads
def test_upload_validation_and_confirmation(app, client, tmp_path):
    cid = make_ready_clip(app, tmp_path)
    ch = make_channel(app)
    base = {"clip_id": cid, "channel_id": ch, "title": "Python decorators", "made_for_kids": False, "privacy": "private"}
    assert client.post("/api/uploads", json={**base, "title": "x" * 101, "mode": "draft"}).status_code == 422
    assert client.post("/api/uploads", json={**base, "title": "a <b>", "mode": "draft"}).status_code == 422
    r = client.post("/api/uploads", json={**{k: v for k, v in base.items() if k != "made_for_kids"}, "mode": "draft"})
    assert r.status_code == 422 and "kids" in r.json["error"]["message"]
    r = client.post("/api/uploads", json={**base, "mode": "now"})
    assert r.status_code == 422 and r.json["error"]["code"] == "confirm_channel"
    r = client.post("/api/uploads", json={**base, "privacy": "public", "mode": "now", "confirm_channel_id": ch})
    assert r.status_code == 422 and r.json["error"]["code"] == "confirm_public"
    past = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/api/uploads", json={**base, "mode": "schedule", "datetime": past, "timezone": "Asia/Karachi", "confirm_channel_id": ch})
    assert r.status_code == 422 and "future" in r.json["error"]["message"]


def test_schedule_converts_timezone_and_forces_private(app, client, tmp_path):
    cid = make_ready_clip(app, tmp_path)
    ch = make_channel(app)
    from zoneinfo import ZoneInfo
    local = (datetime.now(ZoneInfo("Asia/Karachi")) + timedelta(days=2)).replace(hour=18, minute=30, second=0, microsecond=0)
    body = {"clip_id": cid, "channel_id": ch, "title": "Scheduled Short", "made_for_kids": False, "privacy": "public",
            "mode": "schedule", "datetime": local.strftime("%Y-%m-%dT%H:%M"), "timezone": "Asia/Karachi", "confirm_channel_id": ch}
    with mock.patch("app.routes.api_youtube.enqueue", return_value=(mock.Mock(to_dict=lambda: {"id": 1}), True)):
        r = client.post("/api/uploads", json=body)
    assert r.status_code == 201, r.json
    up = r.json["data"]["upload"]
    assert up["privacy"] == "private"  # YouTube requires private for publishAt
    assert up["publish_at"].startswith(local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"))  # 13:30 UTC (PKT = UTC+5)
    # duplicate prevention
    with mock.patch("app.routes.api_youtube.enqueue", return_value=(mock.Mock(to_dict=lambda: {"id": 2}), True)):
        r2 = client.post("/api/uploads", json=body)
    assert r2.status_code == 409 and r2.json["error"]["code"] == "duplicate_upload"


class _Status:
    def __init__(self, sent, total):
        self.resumable_progress, self.total = sent, total

    def progress(self):
        return self.resumable_progress / self.total


def _http_error(status, reason="backendError"):
    from googleapiclient.errors import HttpError
    resp = mock.Mock(status=status, reason="x")
    return HttpError(resp, json.dumps({"error": {"errors": [{"reason": reason}], "message": reason}}).encode())


def test_resumable_upload_retries_and_verifies(app, tmp_path, sync_ctx):
    from app.services import youtube
    cid = make_ready_clip(app, tmp_path)
    ch = make_channel(app)
    with app.app_context():
        up = Upload(clip_id=cid, channel_db_id=ch, title="T", privacy="private", state="queued",
                    publish_at=datetime.utcnow() + timedelta(days=1))
        db.session.add(up)
        db.session.commit()
        steps = [(_Status(1024, 2048), None), _http_error(503), (None, {"id": "vid123"})]
        req = mock.Mock()
        req.next_chunk.side_effect = lambda: (lambda s: (_ for _ in ()).throw(s) if isinstance(s, Exception) else s)(steps.pop(0))
        client = mock.Mock()
        client.videos.return_value.insert.return_value = req
        client.videos.return_value.list.return_value.execute.return_value = {"items": [{
            "status": {"uploadStatus": "uploaded", "privacyStatus": "private", "publishAt": "2030-01-01T00:00:00Z"},
            "snippet": {"title": "T"}, "processingDetails": {"processingStatus": "processing"}}]}
        with mock.patch.object(youtube, "yt", return_value=client), mock.patch("time.sleep"):
            youtube.upload_video(db.session.get(Upload, up.id), sync_ctx)
        up = db.session.get(Upload, up.id)
        assert up.youtube_video_id == "vid123" and up.state == "scheduled"
        body = client.videos.return_value.insert.call_args.kwargs["body"]
        assert body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"].endswith("Z")
        assert any("retrying" in l for l in sync_ctx.logs)


def test_quota_error_is_explained(app):
    from app.services.youtube import explain_http_error
    msg = explain_http_error(_http_error(403, "quotaExceeded"))
    assert "quota" in msg.lower() and "midnight" in msg.lower()


def test_analytics_unavailable_metric_is_reported_not_faked(app):
    from app.services import youtube
    ch_id = make_channel(app)
    with app.app_context():
        ch = db.session.get(Channel, ch_id)
        fake = mock.Mock()

        def query(**params):
            m = mock.Mock()
            if params.get("dimensions") == "creatorContentType":
                m.execute.side_effect = _http_error(400, "badRequest")
            else:
                m.execute.return_value = {"columnHeaders": [{"name": "day"}, {"name": "views"}], "rows": [["2026-11-01", 10]]}
            return m
        fake.reports.return_value.query.side_effect = query
        with mock.patch.object(youtube, "yta", return_value=fake), mock.patch.object(youtube, "yt") as yt:
            yt.return_value.videos.return_value.list.return_value.execute.return_value = {"items": []}
            data = youtube.analytics_overview(ch, "2026-11-01", "2026-11-28", force=True)
        assert data["daily"]["available"] and data["daily"]["rows"][0]["views"] == 10
        assert data["content_type"]["available"] is False and data["content_type"]["reason"]
        assert "delayed" in data["meta"]["delay_note"]


def test_best_time_falls_back_to_labelled_general_advice(app):
    from app.services import youtube
    ch_id = make_channel(app)
    with app.app_context():
        with mock.patch.object(youtube, "my_videos", return_value=[]):
            r = youtube.best_time(db.session.get(Channel, ch_id))
        assert r["method"] == "general guidance" and "not your channel" in r["note"]


def test_workflow_publish_authorization_requires_channel_name(app, client):
    ch = make_channel(app, title="Elex Tech")
    cfg = {"clip_count": 2, "clip_length": 30}
    r = client.post("/api/workflows", json={"name": "W", "config": cfg, "channel_db_id": ch, "publish_authorized": True,
                                            "approval_required": True, "confirm_channel_name": "wrong"})
    assert r.status_code == 422 and r.json["error"]["code"] == "confirm_channel"
    r = client.post("/api/workflows", json={"name": "W", "config": cfg, "channel_db_id": ch, "publish_authorized": True,
                                            "approval_required": False, "confirm_channel_name": "Elex Tech"})
    assert r.status_code == 403  # auto-publish without approval disabled in settings by default
    r = client.post("/api/workflows", json={"name": "W", "config": cfg, "channel_db_id": ch, "publish_authorized": True,
                                            "approval_required": True, "confirm_channel_name": "Elex Tech"})
    assert r.status_code == 201 and r.json["data"]["publish_authorized"]


def test_workflow_slots_are_future_and_utc(app):
    from app.tasks import compute_slots
    with app.app_context():
        slots = compute_slots(3, {"times": ["09:00", "18:00"], "every_days": 1}, "Asia/Karachi")
    assert len(slots) == 3 and all(s > datetime.utcnow() for s in slots)
    assert {s.hour for s in slots} <= {4, 13}  # 09:00 / 18:00 PKT in UTC


# ------------------------------------------------------------------ SEO
def test_seo_heuristic_is_content_specific_and_reviewed(app, client):
    text = ("Python decorators wrap a function to add behavior. With decorators you avoid repeating code. "
            "Why do Python decorators matter? Because clean code scales. Use functools wraps in every decorator.")
    r = client.post("/api/seo/generate", json={"text": text, "topic": "Python decorators", "duration": 40})
    d = r.json["data"]
    assert d["method"] == "heuristic"
    assert all("python" in t["text"].lower() or "decorator" in t["text"].lower() for t in d["titles"])
    assert len("".join(d["tags"])) <= 500 and "#Shorts" in d["hashtags"]
    rv = client.post("/api/seo/analyze", json={"text": text, "title": "You WON'T BELIEVE these 7 SHOCKING tricks!!",
                                               "description": "x", "tags": ["a"]}).json["data"]
    statuses = {c["name"]: c["status"] for c in rv["checks"]}
    assert statuses["Misleading phrasing"] == "warn" and statuses["Unsupported claims"] == "warn"
    assert statuses["Readability"] == "warn"


def test_pages_render(client):
    for path in ["/", "/new", "/shorts", "/editor", "/enhance", "/seo", "/trending", "/library", "/publish",
                 "/scheduler", "/analytics", "/growth", "/comments", "/automation", "/jobs", "/settings"]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert b"ELEX" in r.data
