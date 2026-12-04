"""Official YouTube integration: Google OAuth 2.0, Data API v3 and Analytics API v2.

Uploading, analytics and comment management require OAuth (an API key alone
cannot act on a channel). Tokens are encrypted at rest with Fernet and never
leave the backend."""
import json
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone

from flask import current_app

from ..extensions import db
from ..models import AnalyticsSnapshot, Channel, utcnow
from ..utils import ApiError, audit, decrypt, encrypt, get_secret, notify

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
SCOPE_LABELS = {
    SCOPES[0]: "Upload videos", SCOPES[1]: "Read channel & videos",
    SCOPES[2]: "Manage comments, update video settings", SCOPES[3]: "Read YouTube Analytics",
}


class YouTubeAuthError(Exception):
    pass


# ------------------------------------------------------------------ OAuth
def client_config():
    path = current_app.config["GOOGLE_CLIENT_SECRETS_FILE"]
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        if "web" in cfg or "installed" in cfg:
            return cfg
    cid, secret = get_secret("google_client_id"), get_secret("google_client_secret")
    if cid and secret:
        return {"web": {"client_id": cid, "client_secret": secret,
                        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                        "token_uri": "https://oauth2.googleapis.com/token"}}
    return None


def redirect_uri():
    return current_app.config["PUBLIC_BASE_URL"].rstrip("/") + "/api/youtube/callback"


def _allow_local_http():
    base = current_app.config["PUBLIC_BASE_URL"]
    if base.startswith("http://127.0.0.1") or base.startswith("http://localhost"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"


def make_flow(state=None):
    from google_auth_oauthlib.flow import Flow
    cfg = client_config()
    if not cfg:
        raise ApiError("Google OAuth client is not configured. In Settings > YouTube, upload your client_secret.json "
                       "(see the setup guide in README).", 400, "oauth_not_configured")
    _allow_local_http()
    return Flow.from_client_config(cfg, scopes=SCOPES, state=state, redirect_uri=redirect_uri())


def authorization_url():
    flow = make_flow()
    url, state = flow.authorization_url(access_type="offline", prompt="consent select_account",
                                        include_granted_scopes="true")
    return url, state, getattr(flow, "code_verifier", None)


def finish_oauth(authorization_response, state, code_verifier=None):
    flow = make_flow(state=state)
    if code_verifier:
        flow.code_verifier = code_verifier
    flow.fetch_token(authorization_response=authorization_response)
    creds = flow.credentials
    if not creds.refresh_token:
        audit("youtube.connect", "", "warning", "No refresh token returned")
    yt = _build("youtube", "v3", creds)
    res = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    items = res.get("items") or []
    if not items:
        raise ApiError("This Google account has no YouTube channel. Create a channel first, then connect again.",
                       400, "no_channel")
    connected = []
    for item in items:
        ch = Channel.query.filter_by(channel_id=item["id"]).first() or Channel(channel_id=item["id"])
        _apply_channel(ch, item)
        ch.enc_token = encrypt(creds.to_json())
        ch.scopes = list(creds.scopes or SCOPES)
        ch.token_expiry = creds.expiry
        ch.status, ch.status_detail = "connected", None
        ch.connected_at = ch.connected_at or utcnow()
        db.session.add(ch)
        connected.append(ch)
    if not Channel.query.filter_by(is_active=True).first():
        connected[0].is_active = True
    db.session.commit()
    for ch in connected:
        audit("youtube.connect", ch.title, "ok", f"channel {ch.channel_id}")
    return connected


def _apply_channel(ch, item):
    sn, stt = item.get("snippet", {}), item.get("statistics", {})
    ch.title = sn.get("title")
    ch.custom_url = sn.get("customUrl")
    ch.thumbnail = ((sn.get("thumbnails") or {}).get("default") or {}).get("url")
    ch.hidden_subscribers = bool(stt.get("hiddenSubscriberCount"))
    ch.subscriber_count = None if ch.hidden_subscribers else _int(stt.get("subscriberCount"))
    ch.video_count = _int(stt.get("videoCount"))
    ch.view_count = _int(stt.get("viewCount"))
    ch.uploads_playlist = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    ch.last_sync = utcnow()


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def credentials_for(ch):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not ch or not ch.enc_token:
        raise YouTubeAuthError("This channel is not connected. Connect it in Settings > YouTube.")
    info = json.loads(decrypt(ch.enc_token))
    creds = Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
    if not creds.valid:
        if creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                ch.status, ch.status_detail = "expired", f"Google rejected the stored authorization: {exc}"
                db.session.commit()
                notify(f"YouTube authorization for '{ch.title}' expired or was revoked. Reconnect the channel.",
                       "error", "auth", "/settings#youtube", dedupe_key=f"auth-expired-{ch.id}-{utcnow():%Y%m%d}")
                raise YouTubeAuthError(f"YouTube authorization for '{ch.title}' has expired or was revoked. "
                                       "Reconnect the channel in Settings > YouTube.") from exc
            ch.enc_token = encrypt(creds.to_json())
            ch.token_expiry = creds.expiry
            ch.status, ch.status_detail = "connected", None
            db.session.commit()
        else:
            ch.status = "expired"
            db.session.commit()
            raise YouTubeAuthError("Access token expired and no refresh token is stored. Reconnect the channel.")
    return creds


def _build(api, version, creds=None, developer_key=None):
    from googleapiclient.discovery import build
    return build(api, version, credentials=creds, developerKey=developer_key, cache_discovery=False)


def yt(ch):
    return _build("youtube", "v3", credentials_for(ch))


def yta(ch):
    return _build("youtubeAnalytics", "v2", credentials_for(ch))


def active_channel(required=True):
    ch = Channel.query.filter_by(is_active=True).first() or Channel.query.first()
    if required and not ch:
        raise ApiError("No YouTube channel is connected yet. Go to Settings > YouTube and click Connect YouTube Channel.",
                       400, "no_channel")
    return ch


def public_client():
    """For public data (trending, search). Uses the API key if set, otherwise the connected channel's OAuth."""
    key = get_secret("youtube_api_key")
    if key:
        return _build("youtube", "v3", developer_key=key), "api_key"
    ch = active_channel(required=False)
    if ch and ch.enc_token:
        return yt(ch), "oauth"
    raise ApiError("Trending Explorer needs a YouTube Data API key (Settings > Credentials) or a connected channel.",
                   400, "no_youtube_access")


def sync_channel(ch):
    res = yt(ch).channels().list(part="snippet,statistics,contentDetails", id=ch.channel_id).execute()
    items = res.get("items") or []
    if items:
        _apply_channel(ch, items[0])
        db.session.commit()
    return ch


def revoke(ch):
    import requests
    revoked = False
    try:
        info = json.loads(decrypt(ch.enc_token)) if ch.enc_token else {}
        token = info.get("refresh_token") or info.get("token")
        if token:
            r = requests.post("https://oauth2.googleapis.com/revoke", params={"token": token},
                              headers={"content-type": "application/x-www-form-urlencoded"}, timeout=20)
            revoked = r.status_code == 200
    except Exception:
        revoked = False
    return revoked


def token_health(ch):
    out = {"status": ch.status, "detail": ch.status_detail, "expiry": ch.token_expiry.isoformat() + "Z" if ch.token_expiry else None,
           "scopes": [{"scope": s, "label": SCOPE_LABELS.get(s, s), "granted": s in (ch.scopes or [])} for s in SCOPES]}
    try:
        info = json.loads(decrypt(ch.enc_token)) if ch.enc_token else {}
        out["has_refresh_token"] = bool(info.get("refresh_token"))
    except ApiError:
        out["has_refresh_token"] = False
    return out


# ------------------------------------------------------------------ errors
def explain_http_error(exc):
    from googleapiclient.errors import HttpError
    if not isinstance(exc, HttpError):
        return str(exc)
    status = exc.resp.status if exc.resp else 0
    try:
        body = json.loads(exc.content.decode())
        err = body.get("error", {})
        reason = (err.get("errors") or [{}])[0].get("reason", "")
        message = err.get("message", "")
    except Exception:
        reason, message = "", str(exc)
    friendly = {
        "quotaExceeded": "YouTube API daily quota exhausted. Quota resets at midnight Pacific Time; uploads cost ~1,600 units each.",
        "uploadLimitExceeded": "This channel has reached YouTube's upload limit for now. Try again later.",
        "forbidden": "Google refused this action for this channel (check permissions / channel verification).",
        "insufficientPermissions": "The connected authorization lacks the needed permission. Reconnect the channel to grant all scopes.",
        "invalidPublishAt": "Invalid scheduled time: it must be in the future and the video must be private.",
        "mediaBodyRequired": "Upload contained no video data.",
        "videoNotFound": "That video was not found on YouTube (it may have been deleted).",
        "commentsDisabled": "Comments are disabled on this video.",
        "accessNotConfigured": "The YouTube API is not enabled in your Google Cloud project. Enable 'YouTube Data API v3' "
                               "and 'YouTube Analytics API' in the Cloud Console.",
        "keyInvalid": "The YouTube API key is invalid.",
    }
    if reason in friendly:
        return friendly[reason]
    if status == 401:
        return "YouTube authorization is no longer valid. Reconnect the channel."
    return f"YouTube API error {status}{' (' + reason + ')' if reason else ''}: {message}"


def is_quota(exc):
    return "quotaExceeded" in str(getattr(exc, "content", b"")) or "dailyLimitExceeded" in str(getattr(exc, "content", b""))


# ------------------------------------------------------------------ upload
RETRIABLE_STATUS = {500, 502, 503, 504}


def upload_video(up, ctx=None):
    """Resumable upload with exponential backoff; verifies final state via videos.list."""
    import socket

    from googleapiclient.errors import HttpError, ResumableUploadError
    from googleapiclient.http import MediaFileUpload
    clip = up.clip
    if not clip or not clip.output_path or not os.path.exists(clip.output_path):
        raise ApiError("The rendered video file is missing. Render the Short again before uploading.", 400)
    ch = up.channel
    client = yt(ch)
    size = os.path.getsize(clip.output_path)
    up.total_bytes, up.bytes_sent, up.state, up.error = size, 0, "uploading", None
    up.add_history("upload_started", f"to {ch.title}")
    db.session.commit()
    status = {"privacyStatus": up.privacy, "selfDeclaredMadeForKids": bool(up.made_for_kids)}
    if up.publish_at:
        status["privacyStatus"] = "private"  # YouTube requirement for scheduled publishing
        status["publishAt"] = up.publish_at.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    snippet = {"title": up.title[:100], "description": (up.description or "")[:5000],
               "tags": up.tags or [], "categoryId": str(up.category_id or "22")}
    if up.language:
        snippet["defaultLanguage"] = up.language
        snippet["defaultAudioLanguage"] = up.language
    body = {"snippet": snippet, "status": status}
    media_body = MediaFileUpload(clip.output_path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = client.videos().insert(part="snippet,status", body=body, media_body=media_body, notifySubscribers=True)
    response, retry = None, 0
    while response is None:
        if ctx:
            ctx.check()
        try:
            st, response = request.next_chunk()
            if st:
                up.bytes_sent = int(st.resumable_progress)
                db.session.commit()
                if ctx:
                    ctx.progress(5 + 85 * st.progress(), f"Uploading {st.progress() * 100:.0f}% ({up.bytes_sent / 1e6:.1f} of {size / 1e6:.1f} MB)")
            retry = 0
        except HttpError as exc:
            if exc.resp.status in RETRIABLE_STATUS:
                err = exc
            elif exc.resp.status == 401:
                credentials_for(ch)  # force refresh, then rebuild request is required -> fail clearly
                raise ApiError("Authorization expired mid-upload. Retry the upload job to resume.", 401) from exc
            else:
                raise ApiError(explain_http_error(exc), exc.resp.status) from exc
        except (ResumableUploadError,) as exc:
            raise ApiError(explain_http_error(exc), 400) from exc
        except (socket.timeout, ConnectionError, OSError, TimeoutError) as exc:
            err = exc
        else:
            continue
        retry += 1
        if retry > 8:
            raise ApiError(f"Upload failed after repeated network/server errors: {err}", 503)
        wait = min(64, 2 ** retry) + random.random()
        if ctx:
            ctx.log(f"Transient error ({err}); retrying in {wait:.0f}s (attempt {retry}/8)")
            ctx.progress(None, f"Connection problem — retrying in {wait:.0f}s", force=True)
        time.sleep(wait)
    vid = response.get("id")
    if not vid:
        raise ApiError("YouTube did not return a video ID; the upload cannot be confirmed.", 502)
    up.youtube_video_id = vid
    up.bytes_sent = size
    up.state = "processing"
    up.add_history("uploaded", f"video id {vid}")
    db.session.commit()
    if up.thumbnail_mode != "none":
        set_thumbnail(up, client, ctx)
    verify_upload(up, client)
    return up


def set_thumbnail(up, client, ctx=None):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    path = up.thumbnail_path if up.thumbnail_mode == "custom" else (up.clip.thumb_path if up.clip else None)
    if not path or not os.path.exists(path):
        return
    try:
        client.thumbnails().set(videoId=up.youtube_video_id, media_body=MediaFileUpload(path)).execute()
        up.add_history("thumbnail_set", os.path.basename(path))
    except HttpError as exc:
        msg = explain_http_error(exc)
        if exc.resp.status == 403:
            msg = "Custom thumbnail rejected — the channel may need phone verification to use custom thumbnails."
        up.add_history("thumbnail_failed", msg)
        if ctx:
            ctx.log("Thumbnail: " + msg)
    db.session.commit()


def verify_upload(up, client=None):
    client = client or yt(up.channel)
    res = client.videos().list(part="status,snippet,processingDetails", id=up.youtube_video_id).execute()
    items = res.get("items") or []
    if not items:
        up.state = "failed"
        up.error = "Upload returned an ID but YouTube cannot find the video (it may have been rejected)."
        db.session.commit()
        return up
    st = items[0].get("status", {})
    proc = items[0].get("processingDetails", {})
    up.verified = {"checked_at": utcnow().isoformat() + "Z", "privacyStatus": st.get("privacyStatus"),
                   "uploadStatus": st.get("uploadStatus"), "publishAt": st.get("publishAt"),
                   "rejectionReason": st.get("rejectionReason"), "failureReason": st.get("failureReason"),
                   "processingStatus": proc.get("processingStatus"), "title": items[0]["snippet"].get("title")}
    if st.get("uploadStatus") in ("rejected", "failed", "deleted"):
        up.state = "failed"
        up.error = f"YouTube reports upload status '{st.get('uploadStatus')}' ({st.get('rejectionReason') or st.get('failureReason') or 'no reason given'})."
    elif st.get("publishAt") and st.get("privacyStatus") == "private":
        up.state = "scheduled"
    elif st.get("privacyStatus") == "public" and st.get("uploadStatus") == "processed":
        up.state = "published"
    elif st.get("uploadStatus") == "processed":
        up.state = "uploaded"
    else:
        up.state = "processing"
    up.add_history("verified", f"{st.get('uploadStatus')}/{st.get('privacyStatus')}")
    db.session.commit()
    return up


def reschedule(up, new_publish_at_utc):
    client = yt(up.channel)
    cur = client.videos().list(part="status", id=up.youtube_video_id).execute().get("items") or []
    if not cur:
        raise ApiError("Video not found on YouTube.", 404)
    st = cur[0]["status"]
    if st.get("privacyStatus") != "private" or not st.get("publishAt"):
        raise ApiError("Only private videos that are still scheduled (not yet published) can be rescheduled.", 409)
    body = {"id": up.youtube_video_id, "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(up.made_for_kids),
                                                  "publishAt": new_publish_at_utc.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")}}
    client.videos().update(part="status", body=body).execute()
    up.publish_at = new_publish_at_utc
    up.add_history("rescheduled", up.publish_at.isoformat() + "Z")
    db.session.commit()
    return verify_upload(up, client)


# ------------------------------------------------------------------ channel content
def iso_duration_seconds(d):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def my_videos(ch, limit=50):
    client = yt(ch)
    if not ch.uploads_playlist:
        sync_channel(ch)
    ids, token = [], None
    while len(ids) < limit:
        res = client.playlistItems().list(part="contentDetails", playlistId=ch.uploads_playlist,
                                          maxResults=min(50, limit - len(ids)), pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in res.get("items", [])]
        token = res.get("nextPageToken")
        if not token:
            break
    out = []
    for i in range(0, len(ids), 50):
        res = client.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids[i:i + 50])).execute()
        for v in res.get("items", []):
            out.append(_video_row(v))
    return out


def _video_row(v):
    sn, stt, cd = v.get("snippet", {}), v.get("statistics", {}), v.get("contentDetails", {})
    dur = iso_duration_seconds(cd.get("duration"))
    views = _int(stt.get("viewCount"))
    return {"id": v["id"], "title": sn.get("title"), "channel_title": sn.get("channelTitle"), "channel_id": sn.get("channelId"),
            "published_at": sn.get("publishedAt"), "thumbnail": ((sn.get("thumbnails") or {}).get("medium") or {}).get("url"),
            "description": (sn.get("description") or "")[:500], "tags": sn.get("tags") or [],
            "category_id": sn.get("categoryId"), "duration": dur, "is_short_length": dur <= 180,
            "views": views, "likes": _int(stt.get("likeCount")), "comments": _int(stt.get("commentCount")),
            "privacy": (v.get("status") or {}).get("privacyStatus"),
            "license": (v.get("status") or {}).get("license"),
            "creative_commons": (v.get("status") or {}).get("license") == "creativeCommon",
            "url": f"https://www.youtube.com/watch?v={v['id']}"}


# ------------------------------------------------------------------ analytics
def _cached(ch, kind, key, max_age_min, fetch, force=False):
    snap = AnalyticsSnapshot.query.filter_by(channel_db_id=ch.id, kind=kind, params_key=key) \
        .order_by(AnalyticsSnapshot.id.desc()).first()
    if snap and not force and snap.fetched_at > utcnow() - timedelta(minutes=max_age_min):
        return snap.data, snap.fetched_at, True
    data = fetch()
    db.session.add(AnalyticsSnapshot(channel_db_id=ch.id, kind=kind, params_key=key, data=data))
    db.session.commit()
    return data, utcnow(), False


def _report(client, start, end, metrics, dimensions=None, sort=None, max_results=None, filters=None):
    from googleapiclient.errors import HttpError
    params = {"ids": "channel==MINE", "startDate": start, "endDate": end, "metrics": metrics}
    if dimensions:
        params["dimensions"] = dimensions
    if sort:
        params["sort"] = sort
    if max_results:
        params["maxResults"] = max_results
    if filters:
        params["filters"] = filters
    try:
        res = client.reports().query(**params).execute()
    except HttpError as exc:
        return {"available": False, "reason": explain_http_error(exc)}
    cols = [h["name"] for h in res.get("columnHeaders", [])]
    return {"available": True, "columns": cols, "rows": [dict(zip(cols, r)) for r in res.get("rows", []) or []]}


def analytics_overview(ch, start, end, force=False):
    key = f"{start}:{end}"

    def fetch():
        client = yta(ch)
        daily = _report(client, start, end, "views,likes,comments,subscribersGained,subscribersLost,"
                        "estimatedMinutesWatched,averageViewDuration,shares", "day", "day")
        totals = _report(client, start, end, "views,likes,comments,subscribersGained,subscribersLost,"
                         "estimatedMinutesWatched,averageViewDuration,averageViewPercentage,shares")
        top = _report(client, start, end, "views,likes,comments,estimatedMinutesWatched,averageViewDuration,"
                      "averageViewPercentage,subscribersGained", "video", "-views", 25)
        traffic = _report(client, start, end, "views,estimatedMinutesWatched", "insightTrafficSourceType", "-views")
        geo = _report(client, start, end, "views,estimatedMinutesWatched", "country", "-views", 10)
        device = _report(client, start, end, "views,estimatedMinutesWatched", "deviceType", "-views")
        ctype = _report(client, start, end, "views,estimatedMinutesWatched,likes", "creatorContentType", "-views")
        ids = [r["video"] for r in (top.get("rows") or []) if r.get("video")] if top.get("available") else []
        if ids:
            meta = {}
            res = yt(ch).videos().list(part="snippet,contentDetails", id=",".join(ids[:50])).execute()
            for v in res.get("items", []):
                meta[v["id"]] = {"title": v["snippet"]["title"],
                                 "thumbnail": ((v["snippet"].get("thumbnails") or {}).get("default") or {}).get("url"),
                                 "published_at": v["snippet"].get("publishedAt"),
                                 "duration": iso_duration_seconds(v["contentDetails"].get("duration"))}
            for r in top["rows"]:
                r.update(meta.get(r.get("video"), {}))
        return {"daily": daily, "totals": totals, "top_videos": top, "traffic": traffic, "geography": geo,
                "devices": device, "content_type": ctype, "range": {"start": start, "end": end}}
    data, fetched_at, cached = _cached(ch, "overview", key, 60, fetch, force)
    top = data.get("top_videos")
    if top and top.get("available"):
        db.session.add(AnalyticsSnapshot(channel_db_id=ch.id, kind="top_videos", params_key=key, data=top))
        db.session.commit()
    data["meta"] = {"fetched_at": fetched_at.isoformat() + "Z", "from_cache": cached, "source": "YouTube Analytics API v2",
                    "delay_note": "YouTube Analytics data is usually delayed by 1–3 days; the most recent days may be incomplete."}
    return data


def video_analytics(ch, video_ids, start, end):
    client = yta(ch)
    return _report(client, start, end, "views,likes,comments,estimatedMinutesWatched,averageViewDuration,"
                   "averageViewPercentage,subscribersGained", "video", "-views", 200,
                   filters="video==" + ",".join(video_ids[:200]))


# ------------------------------------------------------------------ comments
def comment_threads(ch, video_id=None, moderation="published", search=None, page_token=None):
    client = yt(ch)
    params = {"part": "snippet,replies", "maxResults": 30, "textFormat": "plainText", "order": "time"}
    if video_id:
        params["videoId"] = video_id
    else:
        params["allThreadsRelatedToChannelId"] = ch.channel_id
    if moderation and moderation != "published":
        params["moderationStatus"] = moderation
    if search:
        params["searchTerms"] = search
    if page_token:
        params["pageToken"] = page_token
    res = client.commentThreads().list(**params).execute()
    out = []
    for t in res.get("items", []):
        top = t["snippet"]["topLevelComment"]
        s = top["snippet"]
        replies = [{"id": r["id"], "author": r["snippet"].get("authorDisplayName"),
                    "author_channel_id": (r["snippet"].get("authorChannelId") or {}).get("value"),
                    "text": r["snippet"].get("textDisplay"), "published_at": r["snippet"].get("publishedAt"),
                    "likes": r["snippet"].get("likeCount")} for r in (t.get("replies") or {}).get("comments", [])]
        out.append({"thread_id": t["id"], "comment_id": top["id"], "video_id": t["snippet"].get("videoId"),
                    "author": s.get("authorDisplayName"), "author_image": s.get("authorProfileImageUrl"),
                    "author_channel_id": (s.get("authorChannelId") or {}).get("value"),
                    "text": s.get("textDisplay"), "likes": s.get("likeCount"), "published_at": s.get("publishedAt"),
                    "reply_count": t["snippet"].get("totalReplyCount"), "replies": replies,
                    "can_reply": t["snippet"].get("canReply"), "moderation": moderation or "published"})
    return {"items": out, "next_page_token": res.get("nextPageToken")}


def reply_comment(ch, parent_id, text):
    client = yt(ch)
    return client.comments().insert(part="snippet", body={"snippet": {"parentId": parent_id, "textOriginal": text}}).execute()


def moderate_comment(ch, comment_id, status, ban=False):
    client = yt(ch)
    client.comments().setModerationStatus(id=comment_id, moderationStatus=status, banAuthor=bool(ban and status == "rejected")).execute()


def delete_comment(ch, comment_id):
    yt(ch).comments().delete(id=comment_id).execute()


# ------------------------------------------------------------------ trending
REGIONS = {"PK": "Pakistan", "IN": "India", "US": "United States", "GB": "United Kingdom", "CA": "Canada",
           "AU": "Australia", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "BD": "Bangladesh",
           "DE": "Germany", "FR": "France", "ID": "Indonesia", "TR": "Turkey", "EG": "Egypt", "BR": "Brazil",
           "MX": "Mexico", "JP": "Japan", "KR": "South Korea", "NG": "Nigeria", "PH": "Philippines",
           "MY": "Malaysia", "QA": "Qatar", "KW": "Kuwait", "ES": "Spain", "IT": "Italy", "NL": "Netherlands",
           "ZA": "South Africa", "SG": "Singapore", "NZ": "New Zealand", "IE": "Ireland"}
_TREND_CACHE = {}


def _cache_get(key, ttl=900):
    hit = _TREND_CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    return None


def _cache_put(key, val):
    if len(_TREND_CACHE) > 300:
        _TREND_CACHE.clear()
    _TREND_CACHE[key] = (time.time(), val)


def categories(region):
    key = f"cats:{region}"
    c = _cache_get(key, 86400)
    if c:
        return c
    client, _ = public_client()
    res = client.videoCategories().list(part="snippet", regionCode=region).execute()
    out = [{"id": i["id"], "title": i["snippet"]["title"], "assignable": i["snippet"].get("assignable")}
           for i in res.get("items", [])]
    _cache_put(key, out)
    return out


def most_popular(region, category=None, page_token=None, max_results=24):
    key = f"pop:{region}:{category}:{page_token}"
    c = _cache_get(key)
    if c:
        return {**c, "cached": True}
    client, via = public_client()
    params = {"part": "snippet,statistics,contentDetails,status", "chart": "mostPopular", "regionCode": region,
              "maxResults": max_results}
    if category:
        params["videoCategoryId"] = category
    if page_token:
        params["pageToken"] = page_token
    res = client.videos().list(**params).execute()
    out = {"items": [_video_row(v) for v in res.get("items", [])], "next_page_token": res.get("nextPageToken"),
           "kind": "official_most_popular", "via": via, "fetched_at": utcnow().isoformat() + "Z",
           "label": "Official YouTube 'Most Popular' chart (videos.list chart=mostPopular)"}
    _cache_put(key, out)
    _remember_trending_titles(out["items"])
    return {**out, "cached": False}


def search_topic(q, region, order="viewCount", published_after_days=None, duration=None, page_token=None,
                 category=None, max_results=24, creative_commons=False):
    key = f"search:{q}:{region}:{order}:{published_after_days}:{duration}:{page_token}:{category}:{creative_commons}"
    c = _cache_get(key)
    if c:
        return {**c, "cached": True}
    client, via = public_client()
    params = {"part": "id", "q": q, "type": "video", "regionCode": region, "order": order, "maxResults": max_results}
    if published_after_days:
        params["publishedAfter"] = (datetime.now(timezone.utc) - timedelta(days=int(published_after_days))).isoformat().replace("+00:00", "Z")
    if duration in ("short", "medium", "long"):
        params["videoDuration"] = duration
    if category:
        params["videoCategoryId"] = category
    if creative_commons:
        params["videoLicense"] = "creativeCommon"  # official API filter: only videos whose owners allow reuse
    if page_token:
        params["pageToken"] = page_token
    res = client.search().list(**params).execute()
    ids = [i["id"]["videoId"] for i in res.get("items", []) if i.get("id", {}).get("videoId")]
    items = []
    if ids:
        vres = client.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids)).execute()
        items = [_video_row(v) for v in vres.get("items", [])]
    out = {"items": items, "next_page_token": res.get("nextPageToken"), "kind": "search_discovery", "via": via,
           "fetched_at": utcnow().isoformat() + "Z",
           "label": (f"Creative Commons videos for “{q}” — their owners allow reuse with credit" if creative_commons else
                     f"Search-based topic discovery for “{q}” — NOT the official Trending chart") + " (search costs 100 quota units)"}
    _cache_put(key, out)
    return {**out, "cached": False}


def _remember_trending_titles(items):
    try:
        titles = [i["title"] for i in items if i.get("title")]
        snap = AnalyticsSnapshot(channel_db_id=None, kind="trending_titles", params_key="latest", data={"titles": titles[:100]})
        db.session.add(snap)
        db.session.commit()
    except Exception:
        db.session.rollback()


# ------------------------------------------------------------------ best time
def best_time(ch, tz_name="Asia/Karachi"):
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tz_name)
    vids = my_videos(ch, 100)
    now = datetime.now(timezone.utc)
    rows = []
    for v in vids:
        if v.get("privacy") != "public" or not v.get("published_at") or v.get("views") is None:
            continue
        pub = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
        age_days = max(1.0, (now - pub).total_seconds() / 86400)
        local = pub.astimezone(tz)
        rows.append({"hour": local.hour, "weekday": local.weekday(), "vpd": v["views"] / min(age_days, 90),
                     "short": v["is_short_length"]})
    general = {"method": "general guidance", "windows": [
        {"label": "Weekday evenings", "detail": "18:00–21:00 local time is a common starting point for many audiences."},
        {"label": "Weekend late mornings", "detail": "10:00–13:00 Saturday/Sunday."}],
        "note": "Not enough of your own public uploads to analyze; these are general suggestions, not your channel's data."}
    if len(rows) < 10:
        return {**general, "sample_size": len(rows), "timezone": tz_name}
    by_hour, by_day = {}, {}
    for r in rows:
        by_hour.setdefault(r["hour"] // 3 * 3, []).append(r["vpd"])
        by_day.setdefault(r["weekday"], []).append(r["vpd"])
    import statistics
    med = statistics.median([r["vpd"] for r in rows])
    hours = sorted(({"window": f"{h:02d}:00–{h + 3:02d}:00", "uploads": len(v), "median_views_per_day": round(statistics.median(v), 1),
                     "vs_channel_median": round(statistics.median(v) / med, 2) if med else None}
                    for h, v in by_hour.items() if len(v) >= 2), key=lambda x: -x["median_views_per_day"])
    days_n = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    days = sorted(({"day": days_n[d], "uploads": len(v), "median_views_per_day": round(statistics.median(v), 1)}
                   for d, v in by_day.items() if len(v) >= 2), key=lambda x: -x["median_views_per_day"])
    conf = "medium" if len(rows) >= 30 else "low"
    return {"method": "your channel's public uploads (views per day since publishing, by local publish time)",
            "sample_size": len(rows), "timezone": tz_name, "hours": hours[:5], "days": days[:4], "confidence": conf,
            "note": "Correlation only: publish time is one of many factors and topic/quality usually matter more. "
                    "YouTube does not expose hourly audience-online data through its public APIs."}
