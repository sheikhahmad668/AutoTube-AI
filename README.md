# AutoTube-AI

AutoTube AI is an AI-powered web application that converts long videos into Shorts, automates editing and publishing, and provides YouTube channel analytics.

## Demo

- Demo video (about 3 minutes): [demo_video/ELEX_Automation_Demo_small.mp4](demo_video/ELEX_Automation_Demo_small.mp4)

| Dashboard | New project | Shorts |
|---|---|---|
| ![Dashboard](presentation_screenshots/dashboard.png) | ![New project](presentation_screenshots/new.png) | ![Shorts](presentation_screenshots/shorts.png) |
| **Editor** | **Publish** | **Analytics** |
| ![Editor](presentation_screenshots/editor.png) | ![Publish](presentation_screenshots/publish.png) | ![Analytics](presentation_screenshots/analytics.png) |

More screenshots are in [presentation_screenshots/](presentation_screenshots/).


ELEX turns your long videos into vertical YouTube Shorts and runs the whole pipeline from one dashboard:

**Import → Analyze (speech, scenes, audio, faces) → Pick moments → Render 9:16 Shorts with captions → Enhance → SEO metadata → Upload or schedule → Analytics → Growth recommendations.**

It runs locally on your PC at **http://127.0.0.1:5000** (Python + Flask + FFmpeg) and talks to YouTube only through Google's official APIs.

---

## 1. Quick start (Windows)

1. **Install Python 3.10–3.13** from python.org — tick *“Add python.exe to PATH”* (Python 3.12 is already on this PC).
2. **Double-click `start_elex.bat`** in this folder. On the first run it:
   - creates a private Python environment in `.venv` and installs ELEX's packages (5–10 minutes),
   - installs free local speech-to-text (faster-whisper),
   - downloads a portable FFmpeg into `tools\ffmpeg` if FFmpeg isn't already installed (nothing is installed system-wide),
   - runs a one-minute self-test (`selftest_log.txt`), then opens ELEX in your browser.
   Setup details are written to `install_log.txt`. Keep the black window open while you use ELEX; close it to stop ELEX.

Manual start (any OS):

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-transcription.txt   # optional, free local Whisper
python run.py                   # http://127.0.0.1:5000
```

## 2. Connect your YouTube channel (one-time, ~5 minutes)

Uploading, scheduling, analytics and comments need Google OAuth (an API key alone can't act on a channel). ELEX never sees your Google password — you sign in on Google's own page.

1. Open [Google Cloud Console](https://console.cloud.google.com/projectcreate) and create a project (e.g. *ELEX Automation*).
2. **APIs & Services → Library:** enable **YouTube Data API v3** and **YouTube Analytics API**.
3. **OAuth consent screen:** User type *External*; fill in app name + your email; under **Test users** add the Google account that owns your channel.
4. **Credentials → Create credentials → OAuth client ID → Web application.** Under *Authorized redirect URIs* add exactly:
   `http://127.0.0.1:5000/api/youtube/callback`
5. Download the JSON file.
6. In ELEX open **Settings → YouTube**, upload the JSON, click **Connect YouTube Channel**, sign in and pick your channel.
   Google shows an “unverified app” notice while your app is in *Testing* — choose **Continue** (it's your own app).

Scopes requested: upload videos, read channel/videos, manage comments & video settings (`youtube.force-ssl`), read analytics.
Default quota is 10,000 units/day: an upload costs ~1,600 units (≈6 uploads/day), a trending *search* 100, most reads 1.

## 3. Optional: AI and transcription

ELEX works without any AI service (it says “heuristic mode” wherever that applies). To improve results:

| Feature | Free option | Paid/cloud option |
|---|---|---|
| Transcription (captions, speech-aware clips) | `faster-whisper` (installed by the start script; first run downloads the model) | OpenAI Whisper API key |
| Titles, descriptions, hooks, summaries, multilingual metadata (Urdu, Hindi…) | Local model via Ollama (`ai_provider = ollama`) | OpenAI, Google Gemini or Anthropic Claude key |

Set these in **Settings → AI** and **Settings → Credentials** (keys are encrypted on disk and never sent to the browser).

## 4. What each page does

| Page | What it really does |
|---|---|
| **Dashboard** | Live counts from the database, channel stats, YouTube Analytics chart, running jobs, data-grounded recommended actions, notifications. |
| **New Project** | Two ways in: **upload from your computer** (drag-and-drop with real progress) or **paste a YouTube link**. Links are checked first (title, channel, maximum quality, size, licence, whether it's from your connected channel), then downloaded in the **original best quality — 4K/8K/60fps when available** — by merging the original video and audio streams without re-encoding. Then choose what happens next: **Full auto** (find moments → render Shorts → captions → SEO metadata → drafts ready to publish), find Shorts only, run a saved workflow (which can schedule/publish), or just import. FFprobe validation, thumbnail, waveform and preview proxy; originals stored untouched. |
| **AI Shorts Creator** | Transcription, scene detection, silence detection, loudness profile, motion/blank-frame scan, face detection, keyword/summary/hook extraction. Generates sentence-aligned candidate clips (15–180 s) with an explainable 7-factor score, then batch-renders selected clips with a preset. Editable, searchable transcript. |
| **AI Master Editing Studio** | Live 9:16 preview with safe-zone guides, timeline with waveform, silences and scene markers, draggable in/out, split, undo/redo, keyboard shortcuts. 12 editing presets (each changes framing, zoom, grade, captions, pacing and audio), 8 animated caption styles with editable lines, effects, transitions, audio mastering, licensed background music with auto-ducking, Hook Builder, AI Auto Edit with explained changes, preview & final renders, SRT/VTT export. |
| **AI Video Enhancement** | Brightness/contrast/saturation/gamma, white balance, auto levels, color grades, denoise, sharpening (capped), stabilization, resolution and frame-rate conversion, loudness normalization and noise reduction. Cost estimate and a before/after split/side-by-side comparison with zoom. |
| **AI SEO Studio** | Titles in 8 styles, description, hashtags and tags from the actual transcript, plus a review for relevance, unsupported numbers, clickbait, length limits, duplication and readability. |
| **Trending Explorer** | Official “Most Popular” chart by country (default Pakistan) and category, clearly separated from search-based discovery. Play, open, copy link, save inspiration, related topics, public-metadata analysis, load more. **Creative Commons only** search finds other creators' videos whose owners allow reuse; those (and your own videos) get an **Import & auto-process** button. Shorts made from imported YouTube videos automatically get a credit line (title, channel, link, licence) in their description. |
| **Shorts Library** | 11 categories, search, sort, folders, batch actions, preview, rename, duplicate, download, captions export, archive, delete with clear explanations, storage usage and cleanup. |
| **Upload & Publish** | Resumable uploads with retries and exponential backoff, channel confirmation, public-now confirmation, duplicate prevention, custom thumbnails, upload-now / schedule (YouTube `publishAt`, private until then) / queue / draft, and verification of the final state through the API. |
| **Smart Scheduler** | Calendar in any time zone (UTC stored), reschedule/cancel, upcoming list, best-time analysis from your channel's own uploads (or clearly labelled general guidance). |
| **YouTube Analytics** | Views, watch time, average view duration/percentage, likes, comments, subscribers gained/lost, traffic sources, countries, devices, Shorts vs long-form, top videos, upload frequency, posting-time performance and an ELEX-Shorts comparison table. Unavailable metrics say why; cached vs current data is labelled. |
| **AI Growth Intelligence** | Rule-based recommendations with the evidence behind each one (topics, lengths, consistency, engagement, retention, subscriber conversion). No fake engagement of any kind. |
| **Comment Manager** | Read, search, reply (with optional AI drafts you edit), hold, approve, reject/ban and delete your own replies. |
| **Automation Workflows** | Presets that analyze → render N Shorts → captions → metadata → approval → upload/schedule. Publishing requires explicitly authorizing the workflow for a channel by typing its name; approval is on by default. Pause, resume, cancel, retry, logs, run automatically on new imports. |
| **Activity & Job History** | Every background job with progress, logs, cancel/retry/pause, plus an audit log. |
| **Settings** | General, video processing (incl. NVENC/QSV/AMF when your FFmpeg supports them), AI, YouTube, automation defaults, encrypted credentials and live diagnostics. |

## 5. Architecture

```
run.py                     Flask entry point (127.0.0.1:5000)
app/__init__.py            app factory, error handling, CSRF, security headers, additive DB migrations (with backup)
app/config.py              settings defaults, paths, auto-generated secret + Fernet key in instance/
app/models.py              SQLAlchemy models (projects, sources, clips, jobs, uploads, channels, analytics snapshots, workflows, audit…)
app/jobs.py                persistent background job runner (thread pool + render slots, cancel/pause/retry, restart recovery)
app/scheduler.py           queued uploads, upload re-verification, upcoming-publish notices, temp cleanup
app/tasks.py               job handlers: import, analyze, render, enhance, upload, workflow, analytics sync
app/services/media.py      FFmpeg/FFprobe wrappers (argument lists only, never a shell)
app/services/transcription.py   faster-whisper / OpenAI Whisper behind one interface
app/services/analysis.py   scenes, silence, loudness, motion, faces, clip scoring
app/services/render.py     edit spec → FFmpeg filter graph (reframing, zoom, grade, captions, audio, music ducking), enhancement
app/services/captions.py   cue building, SRT/VTT, animated ASS styles
app/services/ai.py         provider-independent LLM client (OpenAI, Gemini, Claude, Ollama) with prompt-injection guard
app/services/intelligence.py    SEO generation & review, viral-potential estimate, hooks, auto edit
app/services/youtube.py    OAuth, uploads, scheduling, analytics, comments, trending
app/services/growth.py     growth recommendations
app/routes/                pages + JSON APIs (/api/...)
app/templates, app/static  UI (vanilla JS, Lucide icons, Chart.js — bundled, works offline)
storage/                   originals, proxies, renders, enhanced, thumbnails, captions, transcripts, analysis, temporary
instance/                  elex.db (SQLite), secrets, client_secret.json
```

Background jobs run inside the Flask process (no Redis/Celery needed on a desktop). Jobs are stored in the database, so a restart marks interrupted jobs as failed-and-retryable instead of losing them.

## 6. API overview

All endpoints return `{"ok": true, "data": …}` or `{"ok": false, "error": {"message", "code"}}`. Write requests need the `X-ELEX-CSRF` header (the UI sends it automatically).

- `GET /api/dashboard/summary`, `GET /api/search?q=`
- Projects/import: `GET|PATCH|DELETE /api/projects/<id>`, `POST /api/imports` (multipart), `POST /api/projects/<id>/reprocess`
- Analysis/Shorts: `POST /api/analysis`, `GET /api/analysis/source/<id>`, `GET|PUT /api/sources/<id>/transcript`, `GET /api/shorts`, `POST /api/shorts/generate`, `POST /api/shorts/manual`
- Editor: `GET|PUT /api/editor/clips/<id>`, `POST /api/editor/clips/<id>/{render,auto-edit,hooks,split,music}`, `POST /api/editor/apply-preset`, `GET /api/editor/presets`, `GET /api/captions/<clip>?format=srt|vtt|json`
- Enhancement: `POST /api/enhancement/{estimate,process}`, `GET /api/enhancement/results`
- SEO: `POST /api/seo/{generate,analyze,save}`; viral estimate `GET /api/clips/<id>/viral`
- YouTube: `GET /api/youtube/connect`, `GET /api/youtube/callback`, `GET /api/youtube/channels`, `POST /api/youtube/channels/<id>/{activate,sync,disconnect}`, `GET /api/youtube/channels/<id>/health`, `GET /api/youtube/videos`, `GET /api/youtube/categories`
- Uploads/schedules: `GET|POST /api/uploads`, `GET|PATCH|DELETE /api/uploads/<id>`, `POST /api/uploads/<id>/{start,cancel,verify,reschedule}`, `POST /api/uploads/thumbnail`, `GET /api/schedules`, `GET /api/schedules/best-time`
- Analytics/growth: `GET /api/analytics/overview?days=28|start&end`, `GET /api/analytics/compare`, `GET /api/growth/recommendations`
- Comments: `GET /api/comments`, `POST /api/comments/{reply,moderate,suggest}`, `DELETE /api/comments/<id>`
- Trending: `GET /api/trending`, `GET /api/trending/search`, `GET /api/trending/{categories,regions}`, `POST /api/trending/analyze`, `GET|POST|DELETE /api/inspiration`
- Workflows: `GET|POST /api/workflows`, `PUT|DELETE /api/workflows/<id>`, `POST /api/workflows/<id>/run`, `POST /api/workflows/jobs/<id>/{approve,reject}`
- Jobs: `GET /api/jobs`, `GET /api/jobs/<id>`, `POST /api/jobs/<id>/{cancel,retry,pause,resume}`, `POST /api/jobs/batch-status`
- Library/settings: `GET /api/library`, `PATCH|DELETE /api/clips/<id>`, `POST /api/clips/<id>/duplicate`, `POST /api/library/{batch,cleanup}`, `GET /api/library/storage`, `GET|PUT /api/settings`, `PUT /api/settings/credentials`, `POST|DELETE /api/settings/client-secret`, `GET /api/settings/diagnostics`, `POST /api/settings/{ai-test,youtube-key-test}`, `GET /api/notifications`, `GET /api/audit`

## 7. Tests

```bash
python -m pytest -q tests
```

The suite (49 tests) covers media validation, silence/loudness/frame analysis, clip selection, caption timing and exports, real FFmpeg renders (1080×1920 with burned-in captions) and enhancement, CSRF, path-traversal protection, encrypted write-only secrets, import/upload validation, time-zone scheduling, duplicate-upload prevention, resumable upload retry + verification, quota error messages, analytics “unavailable” reporting, workflow authorization and SEO review. Google APIs are mocked — real uploads only happen after you connect your own channel.

## 8. Known limitations (honest list)

- **YouTube links:** downloading uses yt-dlp (not an official Google API). Only import videos you own or have permission to reuse — downloading others' videos without permission breaks YouTube's Terms of Service and copyright law. Private, members-only, age-restricted and live videos can't be imported by link, and YouTube occasionally changes things that need a downloader update (start_elex.bat updates it on every start). HDR videos are downloaded as the SDR stream at the same resolution so colours stay correct in Shorts.
- **Speaker diarization** and on-screen text (OCR) detection are not implemented. Emotional intensity is not inferred.
- **Face tracking** uses OpenCV's YuNet face detector (bundled, works on OpenCV 4.8+ and 5.x; Haar cascade as fallback). Very small or heavily turned faces can be missed — ELEX then falls back to centre crop or blurred background.
- **The editor timeline** edits one continuous clip (trim, split, speed, effects, captions); it is not a full multi-track NLE.
- **AI upscaling models** are not bundled; enhancement uses FFmpeg filters (interpolating upscaling cannot invent missing detail).
- **Google “Testing” mode:** while your OAuth consent screen is in Testing, Google expires the channel authorization after 7 days and you need to click Reconnect.
- **Queued uploads** (“start uploading at…”) need ELEX running at that time. Scheduled publishing via YouTube `publishAt` does not.
- **Analytics** are delayed 1–3 days by YouTube; some metrics aren't available for every channel and are shown as unavailable.
- **Without a transcription provider** captions are unavailable and clips are chosen from audio/scene/motion signals only.
- Heuristic (non-AI) metadata works best in English; Urdu/Hindi/other languages need an AI provider.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| “FFmpeg/FFprobe was not found” | Run `start_elex.bat` again (it re-downloads the portable FFmpeg), or `winget install Gyan.FFmpeg`, or set `FFMPEG_PATH`/`FFPROBE_PATH` in `.env`. Check **Settings → Diagnostics**. |
| Setup stopped with “Package installation failed” | Check your internet connection and run `start_elex.bat` again; the end of `install_log.txt` shows the exact pip error. |
| Google says `redirect_uri_mismatch` | The redirect URI in Cloud Console must be exactly `http://127.0.0.1:5000/api/youtube/callback` (not `localhost`). |
| Google says “access blocked / app not verified” | Add your account under *OAuth consent screen → Test users*. |
| `accessNotConfigured` | Enable *YouTube Data API v3* and *YouTube Analytics API* in the same Cloud project. |
| Quota exhausted | Wait for the daily reset (midnight Pacific Time) or request more quota from Google. |
| Custom thumbnail rejected | Verify your channel by phone at youtube.com/verify. |
| Channel shows “expired” after about a week | Google expires refresh tokens after 7 days for OAuth apps whose consent screen is still in **Testing**. Reconnect in Settings → YouTube, or switch the consent screen to **In production** (Google may ask you to verify the app for YouTube scopes). |
| Transcription is slow | Choose the `tiny`/`base` Whisper model, or use the OpenAI provider. |
| “Could not load the Whisper speech model” | The first analysis downloads the model from Hugging Face (base ≈ 150 MB). Check your connection and click Analyze again; meanwhile ELEX still finds clips from audio, scenes and faces. |
| YouTube link: “confirm you're not a bot” / 403 | Wait a few minutes and retry; close ELEX and run `start_elex.bat` again so the downloader updates. |
| Port 5000 is busy | Set `ELEX_PORT=5050` and `ELEX_PUBLIC_BASE_URL=http://127.0.0.1:5050` in `.env` and update the redirect URI in Google. |

## 10. Deployment notes

ELEX is designed as a single-user desktop app. To host it for a team: put it behind HTTPS (set `ELEX_PUBLIC_BASE_URL` to the HTTPS URL, `ELEX_SECURE_COOKIES=1`, and register the HTTPS redirect URI), add authentication in front (e.g. a reverse proxy with SSO — ELEX itself has no user login), run under a production WSGI server with a single process (e.g. `waitress-serve --threads 16 run:app`) because the job runner lives in-process, and consider PostgreSQL via `DATABASE_URL`.
