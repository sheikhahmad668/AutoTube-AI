/* ELEX YouTube pages: trending, publish, scheduler, analytics, growth, comments, automation, settings. */
(function () {
  "use strict";
  const E = window.ELEX, h = E.h, $ = E.$, $$ = E.$$, fmt = E.fmt;
  const needChannel = (el, what) => { el.innerHTML = `<div class="card">${E.empty("youtube", "Connect your YouTube channel", `${what} needs an authorized channel connection (Google OAuth).`, '<a class="btn btn-primary" href="/settings#youtube"><i data-lucide="link"></i>Connect channel</a>')}</div>`; E.icons(); };
  const isNoChannel = (e) => e && (e.code === "no_channel" || e.code === "youtube_auth" || e.code === "no_youtube_access");
  const TZS = (() => { try { return Intl.supportedValuesOf("timeZone"); } catch (e) { return ["Asia/Karachi", "UTC", "Asia/Kolkata", "Asia/Dubai", "Asia/Riyadh", "Asia/Dhaka", "Europe/London", "America/New_York", "America/Los_Angeles", "America/Toronto", "Australia/Sydney"]; } })();
  let SETTINGS = null;
  const settings = async () => (SETTINGS = SETTINGS || (await E.get("/api/settings")).settings);

  // ================================================================ TRENDING
  E.pages.trending = async function () {
    const S = await settings();
    let mode = "popular", pageToken = null, items = [], last = null;
    const regions = await E.get("/api/trending/regions");
    $("#region").innerHTML = regions.map((r) => `<option value="${r.code}" ${r.code === (S.default_region || "PK") ? "selected" : ""}>${h(r.name)}</option>`).join("");
    async function loadCats() {
      try { const cats = await E.get(`/api/trending/categories?region=${$("#region").value}`); $("#category").innerHTML = `<option value="">All categories</option>` + cats.filter((c) => c.assignable).map((c) => `<option value="${c.id}">${h(c.title)}</option>`).join(""); } catch (e) {}
    }
    $$("#mode button").forEach((b) => (b.onclick = () => { mode = b.dataset.m; $$("#mode button").forEach((x) => x.classList.toggle("on", x === b)); $("#searchRow").classList.toggle("hidden", mode !== "search"); if (mode === "popular") load(true); }));
    async function load(reset) {
      if (reset) { pageToken = null; items = []; $("#grid").innerHTML = E.skeleton(6, 240); }
      const p = new URLSearchParams({ region: $("#region").value, category: $("#category").value, shorts_only: $("#shortsOnly").checked ? "1" : "0" });
      if (pageToken) p.set("page_token", pageToken);
      let r;
      try {
        if (mode === "popular") r = await E.get(`/api/trending?${p}`);
        else { if (!$("#q").value.trim()) { $("#grid").innerHTML = E.empty("search", "Search a topic", "Enter a keyword to discover what's getting views."); E.icons(); return; }
          p.set("q", $("#q").value.trim()); p.set("order", $("#order").value); p.set("days", $("#days").value); p.set("duration", $("#vdur").value); if ($("#ccOnly").checked) p.set("cc", "1"); r = await E.get(`/api/trending/search?${p}`); }
      } catch (e) {
        if (isNoChannel(e)) { $("#grid").innerHTML = `<div style="grid-column:1/-1" class="card">${E.empty("key", "YouTube access needed", e.message, '<a class="btn btn-primary" href="/settings#credentials">Add API key</a> <a class="btn" href="/settings#youtube">Connect channel</a>')}</div>`; E.icons(); return; }
        $("#grid").innerHTML = `<div style="grid-column:1/-1">${E.notice("danger", h(e.message))}</div>`; E.icons(); return;
      }
      last = r; pageToken = r.next_page_token; items = items.concat(r.items);
      $("#label").innerHTML = E.notice(r.kind === "official_most_popular" ? "info" : "warn", `<b>${h(r.label)}</b> · ${h($("#region").selectedOptions[0].text)} · fetched ${fmt.ago(r.fetched_at)}${r.cached ? " (cached ≤15 min)" : ""} · via ${r.via === "api_key" ? "API key" : "your channel's OAuth"}. “Views/day” is an ELEX estimate (views ÷ days since publishing).${r.local_filters ? "<br>" + h(r.local_filters) : ""}`);
      render(); related();
      $("#more").classList.toggle("hidden", !pageToken);
    }
    function render() {
      $("#grid").innerHTML = items.length ? items.map((v, i) => `<div class="card hover" style="padding:10px">${E.thumb(v.thumbnail, { dur: v.duration, tl: v.is_short_length ? '<span class="badge b-accent plain">Shorts length</span>' : "" })}
        <b class="clamp2 mt-s" title="${h(v.title)}">${h(v.title)}</b><div class="small muted ellipsis">${h(v.channel_title)}</div>
        <div class="row small muted mt-s"><span><i data-lucide="eye" style="width:13px"></i> ${fmt.num(v.views)}</span><span>${fmt.ago(v.published_at)}</span>${v.views_per_day != null ? `<span title="${h(v.growth_estimate_label)}">~${fmt.num(v.views_per_day)}/day <span class="tag-est">est.</span></span>` : ""}</div>
        <div class="row mt-s"><button class="btn btn-sm" data-a="play" data-i="${i}"><i data-lucide="play"></i>Play</button><a class="btn btn-sm btn-icon" href="${h(v.url)}" target="_blank" rel="noopener" title="Open on YouTube"><i data-lucide="external-link"></i></a>
          <button class="btn btn-sm btn-icon" data-a="copy" data-i="${i}" title="Copy link"><i data-lucide="link"></i></button><button class="btn btn-sm btn-icon" data-a="save" data-i="${i}" title="Save as inspiration"><i data-lucide="bookmark-plus"></i></button>
          <button class="btn btn-sm btn-icon" data-a="analyze" data-i="${i}" title="Analyze public metadata"><i data-lucide="microscope"></i></button></div>
        ${v.creative_commons || v.owned ? `<div class="row mt-s"><span class="badge ${v.owned ? "b-accent" : "b-success"}">${v.owned ? "Your channel" : "Creative Commons — reuse with credit"}</span><a class="btn btn-sm btn-primary" href="/new?url=${encodeURIComponent(v.url)}"><i data-lucide="download"></i>Import &amp; auto-process</a></div>` : ""}</div>`).join("")
        : `<div style="grid-column:1/-1">${E.empty("trending-up", "No results", "The API returned no videos for these filters.")}</div>`;
      E.icons();
      $$("#grid [data-a]").forEach((b) => (b.onclick = () => action(b.dataset.a, items[+b.dataset.i])));
    }
    function related() {
      const words = {}; items.slice(0, 40).forEach((v) => (v.title + " " + (v.tags || []).slice(0, 8).join(" ")).toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter((w) => w.length > 3 && !["with", "this", "that", "from", "your", "what", "official", "video", "full", "episode", "2026", "2025", "shorts", "short"].includes(w)).forEach((w) => (words[w] = (words[w] || 0) + 1)));
      const top = Object.entries(words).sort((a, b) => b[1] - a[1]).slice(0, 14);
      $("#related").innerHTML = top.length ? `<span class="small muted">Related topics:</span>` + top.map(([w]) => `<span class="chip click" data-w="${h(w)}">${h(w)}</span>`).join("") : "";
      $$("#related [data-w]").forEach((c) => (c.onclick = () => { $$("#mode button")[1].click(); $("#q").value = c.dataset.w; load(true); }));
    }
    async function action(a, v) {
      if (a === "play") E.modal({ title: v.title, size: "wide", body: `<div style="aspect-ratio:16/9"><iframe src="https://www.youtube-nocookie.com/embed/${encodeURIComponent(v.id)}?autoplay=1" style="width:100%;height:100%;border:0;border-radius:12px" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe></div><p class="small faint mt-s">Embedded via YouTube's official player. If the owner disabled embedding, use “Open on YouTube”.</p>` });
      if (a === "copy") E.copy(v.url);
      if (a === "save") { try { await E.post("/api/inspiration", { video: v }); E.toast("Saved as inspiration", "success"); } catch (e) { E.fail(e); } }
      if (a === "analyze") { const r = await E.post("/api/trending/analyze", { video: v });
        E.modal({ title: "Public metadata analysis", size: "wide", body: `<b>${h(v.title)}</b><dl class="kv mt"><dt>Title length</dt><dd>${r.title_length} characters</dd><dt>Title hook score</dt><dd>${r.title_hook_score}/100 <span class="tag-est">heuristic</span> ${r.title_signals.length ? "— " + h(r.title_signals.join("; ")) : ""}</dd><dt>Tags</dt><dd>${r.tag_count}</dd><dt>Keywords</dt><dd>${r.keywords.map((k) => `<span class="chip">${h(k)}</span>`).join(" ") || "—"}</dd><dt>Like rate</dt><dd>${fmt.pct(r.like_rate, 2)}</dd><dt>Comment rate</dt><dd>${fmt.pct(r.comment_rate, 3)}</dd><dt>Views/day</dt><dd>${fmt.num(r.views_per_day)} <span class="tag-est">ELEX estimate</span></dd><dt>Duration</dt><dd>${fmt.dur(r.duration)} ${r.is_short_length ? "(Shorts length)" : ""}</dd></dl>${E.notice("info", h(r.note))}<div class="notice mt"><i data-lucide="info"></i><div>Importing is only possible for videos you own: download your original from YouTube Studio and import the file in New Project. ELEX never downloads other creators' videos.</div></div>` }); E.icons(); }
    }
    $("#inspoBtn").onclick = async () => {
      const list = await E.get("/api/inspiration");
      const m = E.modal({ title: "Saved inspiration", size: "wide", body: list.length ? `<div class="list">${list.map((i) => `<div class="list-item"><img src="${h(i.thumbnail)}" style="width:96px;border-radius:8px" alt=""><div class="grow"><b class="clamp2">${h(i.title)}</b><div class="small muted">${h(i.channel_title)} · saved ${fmt.ago(i.created_at)} · ${fmt.num((i.data || {}).views)} views</div></div><a class="btn btn-sm btn-icon" href="${h(i.url)}" target="_blank" rel="noopener"><i data-lucide="external-link"></i></a><button class="btn btn-sm btn-icon btn-danger" data-del="${i.id}"><i data-lucide="trash-2"></i></button></div>`).join("")}</div>` : E.empty("bookmark", "Nothing saved yet", "Use the bookmark button on any video.") });
      E.icons(); m.body.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => { await E.delete(`/api/inspiration/${b.dataset.del}`); b.closest(".list-item").remove(); }));
    };
    $("#region").onchange = () => { loadCats(); load(true); };
    $("#category").onchange = $("#shortsOnly").onchange = () => load(true);
    $("#refresh").onclick = () => load(true);
    $("#searchBtn").onclick = () => load(true);
    $("#q").onkeydown = (e) => e.key === "Enter" && load(true);
    $("#more").onclick = () => E.busy($("#more"), () => load(false));
    loadCats(); load(true);
  };

  // ================================================================ PUBLISH
  E.pages.publish = async function () {
    const S = await settings();
    const [clips, chans] = await Promise.all([E.get("/api/library?category=all"), E.get("/api/youtube/channels")]);
    const ready = clips.filter((c) => c.video_url && c.status !== "archived");
    let cats = []; try { cats = await E.get(`/api/youtube/categories?region=${S.default_region || "PK"}`); } catch (e) {}
    const active = chans.find((c) => c.is_active) || chans[0];
    const pre = +E.qs("clip");
    const f = $("#formCard");
    f.innerHTML = `<div class="card-head"><h2><i data-lucide="upload-cloud"></i>New upload</h2></div>
      ${chans.length ? "" : E.notice("warn", 'No channel connected. You can save drafts now; <a href="/settings#youtube">connect a channel</a> to upload.')}
      <div class="col">
        <label class="field">Short<select id="clip">${ready.length ? ready.map((c) => `<option value="${c.id}" ${c.id === pre ? "selected" : ""}>${h(c.title)} · ${fmt.dur((c.output_meta || {}).duration || c.duration)}</option>`).join("") : '<option value="">No rendered Shorts yet</option>'}</select></label>
        <div id="clipPrev"></div>
        <label class="field">Channel<select id="ch">${chans.map((c) => `<option value="${c.id}" ${active && c.id === active.id ? "selected" : ""}>${h(c.title)}${c.status !== "connected" ? " (reconnect needed)" : ""}</option>`).join("") || '<option value="">— none —</option>'}</select></label>
        <div class="row between"><label class="field grow">Title <span class="hint" id="tCount">0/100</span><input type="text" id="title" maxlength="100"></label></div>
        <div class="row"><button class="btn btn-sm" id="useSeo"><i data-lucide="search-check"></i>Use saved SEO metadata</button><a class="btn btn-sm btn-ghost" id="seoLink" href="/seo"><i data-lucide="wand-2"></i>Open SEO Studio</a></div>
        <label class="field">Description <span class="hint" id="dCount">0/5000</span><textarea id="desc" rows="6" maxlength="5000"></textarea></label>
        <label class="field">Tags <span class="hint">comma-separated</span><input type="text" id="tags"></label>
        <div class="grid g2"><label class="field">Category<select id="cat">${(cats.length ? cats : [{ id: "22", title: "People & Blogs" }]).map((c) => `<option value="${c.id}" ${c.id === (S.default_category || "22") ? "selected" : ""}>${h(c.title)}</option>`).join("")}</select></label>
          <label class="field">Language<select id="lang">${E.options([["", "Not set"], ["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"], ["ar", "Arabic"], ["es", "Spanish"], ["fr", "French"], ["bn", "Bengali"], ["pt", "Portuguese"], ["tr", "Turkish"], ["id", "Indonesian"]], S.default_meta_language || "")}</select></label></div>
        <div><div class="small muted" style="margin-bottom:6px">Audience (required by YouTube)</div><div class="row"><label class="check"><input type="radio" name="kids" value="0" ${!S.made_for_kids_default ? "checked" : ""}> Not made for kids</label><label class="check"><input type="radio" name="kids" value="1" ${S.made_for_kids_default ? "checked" : ""}> Made for kids</label></div></div>
        <label class="field">Visibility<select id="privacy">${E.options([["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"]], S.default_privacy || "private")}</select></label>
        <label class="field">Thumbnail<select id="thumbMode">${E.options([["none", "Let YouTube choose"], ["clip", "Use the clip's frame"], ["custom", "Upload custom image"]], "none")}</select></label>
        <div id="thumbCustom" class="hidden row"><input type="file" id="thumbFile" accept="image/jpeg,image/png"><span class="small faint">JPG/PNG under 2 MB · custom thumbnails need a verified channel</span></div>
        <div class="divider"></div>
        <div class="seg" id="modeSeg"><button data-m="now" class="on">Upload now</button><button data-m="schedule">Schedule publish</button><button data-m="queue">Queue upload</button><button data-m="draft">Save draft</button></div>
        <p class="small faint" id="modeHelp"></p>
        <div class="grid g2 hidden" id="when"><label class="field">Date & time<input type="datetime-local" id="dt"></label><label class="field">Time zone<select id="tz">${TZS.map((z) => `<option ${z === (S.timezone || "Asia/Karachi") ? "selected" : ""}>${h(z)}</option>`).join("")}</select></label></div>
        <label class="check"><input type="checkbox" id="force"> Upload again even if this Short was already sent to this channel</label>
        <button class="btn btn-primary" id="submit"><i data-lucide="send"></i>Review & publish</button>
      </div>`;
    E.icons();
    let mode = "now";
    const help = { now: "Uploads immediately with the visibility you chose.", schedule: "Uploads now as Private and YouTube publishes it automatically at the chosen time (YouTube's publishAt). Works even if ELEX is closed.", queue: "ELEX starts the upload at the chosen time. ELEX must be running then.", draft: "Saves the metadata without uploading." };
    const setMode = (m) => { mode = m; $$("#modeSeg button").forEach((b) => b.classList.toggle("on", b.dataset.m === m)); $("#when").classList.toggle("hidden", !["schedule", "queue"].includes(m)); $("#modeHelp").textContent = help[m]; if (m === "schedule") $("#privacy").value = "private"; $("#privacy").disabled = m === "schedule"; };
    $$("#modeSeg button").forEach((b) => (b.onclick = () => setMode(b.dataset.m))); setMode("now");
    const dflt = new Date(Date.now() + 2 * 3600e3); dflt.setMinutes(0); $("#dt").value = new Date(dflt.getTime() - dflt.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    $("#thumbMode").onchange = () => $("#thumbCustom").classList.toggle("hidden", $("#thumbMode").value !== "custom");
    $("#title").oninput = () => ($("#tCount").textContent = `${$("#title").value.length}/100`);
    $("#desc").oninput = () => ($("#dCount").textContent = `${$("#desc").value.length}/5000`);
    const fillSeo = (c, force) => { const s = (c && c.seo && c.seo.selected) || null;
      if (s) { $("#title").value = s.title || ""; $("#desc").value = s.description || ""; $("#tags").value = (s.tags || []).join(", "); }
      else if (force) E.toast("No saved metadata for this Short yet — open SEO Studio.", "warning");
      else if (c && !$("#title").value) $("#title").value = (c.title || "").slice(0, 100);
      $("#title").oninput(); $("#desc").oninput(); };
    const cur = () => ready.find((c) => c.id == $("#clip").value);
    const showClip = () => { const c = cur(); $("#seoLink").href = c ? `/seo?clip=${c.id}` : "/seo";
      $("#clipPrev").innerHTML = c ? `<div class="row nowrap"><div style="width:84px">${E.thumb(c.thumb_url, { vertical: true })}</div><div class="small muted">${(c.output_meta || {}).width}×${(c.output_meta || {}).height} · ${fmt.bytes(c.file_size)}${c.upload_state ? "<br>" + E.badge(c.upload_state, "Already: " + c.upload_state) : ""}${c.viral ? `<br>Viral estimate ${c.viral.overall}/100` : ""}</div></div>` : ""; fillSeo(c); };
    $("#clip").onchange = () => { $("#title").value = ""; showClip(); }; showClip();
    $("#useSeo").onclick = () => fillSeo(cur(), true);
    $("#submit").onclick = async () => {
      const c = cur(); const ch = chans.find((x) => x.id == $("#ch").value);
      if (!c) return E.toast("Render a Short first.", "warning");
      let thumbToken = null;
      if ($("#thumbMode").value === "custom") { const fl = $("#thumbFile").files[0]; if (!fl) return E.toast("Choose a thumbnail image.", "warning"); const fd = new FormData(); fd.append("file", fl); try { thumbToken = (await E.upload("/api/uploads/thumbnail", fd)).token; } catch (e) { return E.fail(e); } }
      const body = { clip_id: c.id, channel_id: ch ? ch.id : null, title: $("#title").value, description: $("#desc").value, tags: $("#tags").value, category_id: $("#cat").value, language: $("#lang").value,
        made_for_kids: $('input[name="kids"]:checked').value === "1", privacy: mode === "schedule" ? "private" : $("#privacy").value, mode, datetime: $("#dt").value, timezone: $("#tz").value,
        thumbnail_mode: $("#thumbMode").value, thumbnail_token: thumbToken, force: $("#force").checked };
      if (mode === "draft") { try { await E.post("/api/uploads", body); E.toast("Draft saved", "success"); loadUploads(); } catch (e) { E.fail(e); } return; }
      if (!ch) return E.toast("Connect a channel first.", "warning");
      const when = mode === "now" ? "immediately" : `${mode === "schedule" ? "publish" : "start uploading"} at ${$("#dt").value.replace("T", " ")} (${$("#tz").value})`;
      const res = await E.confirm({ title: "Review publishing settings", confirmLabel: mode === "now" && body.privacy === "public" ? "Publish publicly now" : "Confirm", html: true, message: `
        <div class="row nowrap"><img class="avatar lg" src="${h(ch.thumbnail || "")}" alt=""><div><div class="small muted">Destination channel</div><b style="font-size:16px">${h(ch.title)}</b></div></div>
        <dl class="kv mt"><dt>Short</dt><dd>${h(c.title)}</dd><dt>Title</dt><dd>${h(body.title)}</dd><dt>Visibility</dt><dd>${h(body.privacy)}${mode === "schedule" ? " → public at the scheduled time" : ""}</dd><dt>When</dt><dd>${h(when)}</dd><dt>Audience</dt><dd>${body.made_for_kids ? "Made for kids" : "Not made for kids"}</dd><dt>Tags</dt><dd>${h(body.tags || "—")}</dd></dl>
        <label class="check mt"><input type="checkbox" id="cfCh"> I confirm this should go to <b>${h(ch.title)}</b></label>
        ${mode === "now" && body.privacy === "public" ? `<label class="check mt-s"><input type="checkbox" id="cfPub"> I understand it will be <b>public immediately</b></label>` : ""}` });
      if (!res) return;
      if (!res.querySelector("#cfCh").checked) return E.toast("Tick the channel confirmation to continue.", "warning");
      body.confirm_channel_id = ch.id; body.confirm_public = res.querySelector("#cfPub") ? res.querySelector("#cfPub").checked : false;
      if (mode === "now" && body.privacy === "public" && !body.confirm_public) return E.toast("Confirm public publishing to continue.", "warning");
      try { const r = await E.post("/api/uploads", body); E.toast(r.job ? "Upload started" : "Upload queued", "success"); loadUploads(); } catch (e) { E.fail(e); }
    };
    let filter = "";
    $$("#upFilter button").forEach((b) => (b.onclick = () => { filter = b.dataset.f; $$("#upFilter button").forEach((x) => x.classList.toggle("on", x === b)); loadUploads(); }));
    async function loadUploads() {
      const ups = await E.get(`/api/uploads${filter ? "?state=" + filter : ""}`);
      $("#uploads").innerHTML = ups.length ? ups.map(upCard).join("") : E.empty("upload-cloud", "No uploads yet", "Uploads you start appear here with live progress.");
      E.icons(); bindUp(ups);
      ups.filter((u) => u.active_job).forEach((u) => E.watchJob(u.active_job.id, (j) => { const el = $(`#upj-${u.id}`); if (el) el.innerHTML = E.jobCard(j); if (["completed", "failed", "cancelled"].includes(j.status)) loadUploads(); }));
    }
    function upCard(u) {
      const v = u.verified || {};
      return `<div class="card flat" style="padding:12px"><div class="row nowrap" style="align-items:flex-start"><div style="width:64px;flex:none">${E.thumb(u.clip && u.clip.thumb_url, { vertical: true })}</div>
        <div class="grow"><div class="row between"><b class="clamp2">${h(u.title)}</b>${E.badge(u.state)}</div>
          <div class="small muted">${u.channel ? h(u.channel.title) : "No channel"} · ${h(u.privacy)} · created ${fmt.ago(u.created_at)}</div>
          ${u.publish_at ? `<div class="small">Publishes ${fmt.dtTz(u.publish_at, u.timezone || "UTC")}</div>` : ""}${u.upload_at ? `<div class="small">Upload starts ${fmt.dtTz(u.upload_at, u.timezone || "UTC")}</div>` : ""}
          ${u.state === "uploading" ? `<div class="mt-s">${E.progress(u.percent)}<div class="small muted">${fmt.bytes(u.bytes_sent)} of ${fmt.bytes(u.total_bytes)}</div></div>` : ""}
          <div id="upj-${u.id}" class="mt-s">${u.active_job ? E.jobCard(u.active_job) : ""}</div>
          ${u.error ? `<div class="small mt-s" style="color:var(--danger)">${h(u.error)}</div>` : ""}
          ${u.youtube_video_id ? `<div class="small mt-s">Video ID <span class="mono">${h(u.youtube_video_id)}</span>${v.checked_at ? ` · verified ${fmt.ago(v.checked_at)}: upload ${h(v.uploadStatus || "?")}, ${h(v.privacyStatus || "?")}${v.processingStatus ? ", processing " + h(v.processingStatus) : ""}` : ""}</div>` : ""}
          <div class="row mt-s">${u.youtube_url ? `<a class="btn btn-sm" href="${h(u.youtube_url)}" target="_blank" rel="noopener"><i data-lucide="youtube"></i>Watch</a><a class="btn btn-sm" href="${h(u.studio_url)}" target="_blank" rel="noopener"><i data-lucide="pencil"></i>Studio</a><button class="btn btn-sm" data-u="verify" data-id="${u.id}"><i data-lucide="shield-check"></i>Verify</button>` : ""}
            ${["draft", "awaiting_approval", "failed", "cancelled"].includes(u.state) && !u.youtube_video_id ? `<button class="btn btn-sm btn-primary" data-u="start" data-id="${u.id}"><i data-lucide="send"></i>Publish…</button>` : ""}
            ${["queued", "scheduled"].includes(u.state) ? `<button class="btn btn-sm" data-u="resched" data-id="${u.id}"><i data-lucide="calendar-clock"></i>Reschedule</button>` : ""}
            ${["queued", "draft", "awaiting_approval", "uploading"].includes(u.state) ? `<button class="btn btn-sm" data-u="cancel" data-id="${u.id}"><i data-lucide="x"></i>Cancel</button>` : ""}
            ${!u.youtube_video_id && !["queued", "uploading"].includes(u.state) ? `<button class="btn btn-sm btn-ghost btn-icon" data-u="del" data-id="${u.id}"><i data-lucide="trash-2"></i></button>` : ""}
            <button class="btn btn-sm btn-ghost btn-icon" data-u="hist" data-id="${u.id}" title="History"><i data-lucide="history"></i></button></div></div></div></div>`;
    }
    function bindUp(ups) {
      $$("#uploads [data-u]").forEach((b) => (b.onclick = async () => { const u = ups.find((x) => x.id == b.dataset.id), a = b.dataset.u;
        try {
          if (a === "verify") { await E.post(`/api/uploads/${u.id}/verify`); E.toast("Verified with YouTube", "success"); }
          if (a === "cancel") { if (!(await E.confirm({ title: "Cancel this upload?", message: "Pending work stops. Anything already on YouTube stays there." }))) return; await E.post(`/api/uploads/${u.id}/cancel`); }
          if (a === "del") { await E.delete(`/api/uploads/${u.id}`); }
          if (a === "hist") { E.modal({ title: "Upload history", body: `<div class="list">${(u.history || []).map((x) => `<div class="list-item small"><span class="faint" style="width:120px">${fmt.dt(x.at)}</span><b>${h(x.action)}</b><span class="muted">${h(x.detail)}</span></div>`).join("")}</div>` }); return; }
          if (a === "resched") { await reschedule(u); }
          if (a === "start") { await startDraft(u); }
          loadUploads();
        } catch (e) { E.fail(e); } }));
    }
    async function reschedule(u) {
      const res = await E.confirm({ title: "Reschedule", confirmLabel: "Save new time", html: true, message: `<div class="grid g2"><label class="field">New date & time<input type="datetime-local" id="rdt"></label><label class="field">Time zone<select id="rtz">${TZS.map((z) => `<option ${z === (u.timezone || S.timezone) ? "selected" : ""}>${h(z)}</option>`).join("")}</select></label></div><p class="small faint mt-s">YouTube only allows rescheduling videos that are still private and not yet published.</p>` });
      if (res) { await E.post(`/api/uploads/${u.id}/reschedule`, { datetime: res.querySelector("#rdt").value, timezone: res.querySelector("#rtz").value }); E.toast("Rescheduled", "success"); }
    }
    async function startDraft(u) {
      const res = await E.confirm({ title: "Publish draft", confirmLabel: "Start", html: true, message: `<label class="field">Channel<select id="sch">${chans.map((c) => `<option value="${c.id}" ${u.channel && u.channel.id === c.id ? "selected" : ""}>${h(c.title)}</option>`).join("")}</select></label>
        <label class="field mt">When<select id="smode">${E.options([["now", "Upload now"], ["schedule", "Schedule publish (private until then)"], ["queue", "Queue upload"]], "now")}</select></label>
        <div class="grid g2 mt"><label class="field">Date & time<input type="datetime-local" id="sdt"></label><label class="field">Time zone<select id="stz">${TZS.map((z) => `<option ${z === S.timezone ? "selected" : ""}>${h(z)}</option>`).join("")}</select></label></div>
        <p class="small mt-s">Visibility: <b>${h(u.privacy)}</b></p><label class="check mt"><input type="checkbox" id="scf"> I confirm the destination channel</label>${u.privacy === "public" ? `<label class="check mt-s"><input type="checkbox" id="spub"> Public immediately if uploading now</label>` : ""}` });
      if (!res) return;
      if (!res.querySelector("#scf").checked) return E.toast("Confirm the channel to continue.", "warning");
      const chId = res.querySelector("#sch").value;
      await E.post(`/api/uploads/${u.id}/start`, { channel_id: chId, confirm_channel_id: chId, mode: res.querySelector("#smode").value, datetime: res.querySelector("#sdt").value, timezone: res.querySelector("#stz").value, confirm_public: res.querySelector("#spub") ? res.querySelector("#spub").checked : false });
      E.toast("Upload started", "success");
    }
    loadUploads(); setInterval(loadUploads, 15000);
  };

  // ================================================================ SCHEDULER
  E.pages.scheduler = async function () {
    const S = await settings();
    let tz = S.timezone || "Asia/Karachi"; let cursor = new Date(); cursor.setDate(1);
    $("#tz").innerHTML = TZS.map((z) => `<option ${z === tz ? "selected" : ""}>${h(z)}</option>`).join("");
    $("#tz").onchange = () => { tz = $("#tz").value; render(); };
    let events = [];
    const localParts = (iso) => { const d = new Date(iso); const p = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(d); const g = (t) => p.find((x) => x.type === t).value; return { key: `${g("year")}-${g("month")}-${g("day")}`, time: `${g("hour")}:${g("minute")}` }; };
    async function load() { const s = new Date(cursor.getFullYear(), cursor.getMonth() - 1, 20), e = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 12);
      events = await E.get(`/api/schedules?start=${s.toISOString().slice(0, 19)}&end=${e.toISOString().slice(0, 19)}`); render(); upcoming(); }
    function render() {
      $("#month").textContent = cursor.toLocaleDateString(undefined, { month: "long", year: "numeric" });
      const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1), start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));
      const todayKey = localParts(new Date().toISOString()).key;
      const byDay = {}; events.forEach((ev) => { const at = ev.publish_at || ev.upload_at; const lp = localParts(at); (byDay[lp.key] = byDay[lp.key] || []).push({ ...ev, _time: lp.time }); });
      let html = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<div class="dow">${d}</div>`).join("");
      for (let i = 0; i < 42; i++) { const d = new Date(start); d.setDate(start.getDate() + i); const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        const evs = (byDay[key] || []).sort((a, b) => a._time.localeCompare(b._time));
        html += `<div class="day ${d.getMonth() !== cursor.getMonth() ? "other" : ""} ${key === todayKey ? "today" : ""}"><span class="n">${d.getDate()}</span>${evs.map((ev) => `<div class="ev ${ev.state === "queued" ? "queued" : ev.state === "published" ? "published" : ev.state === "failed" ? "failed" : ""}" data-ev="${ev.id}" title="${h(ev.title)}">${ev._time} ${h(ev.title)}</div>`).join("")}</div>`; }
      $("#cal").innerHTML = html;
      $$("#cal [data-ev]").forEach((el) => (el.onclick = () => details(events.find((x) => x.id == el.dataset.ev))));
    }
    function upcoming() {
      const now = Date.now(); const up = events.filter((e) => new Date(e.publish_at || e.upload_at).getTime() > now && !["cancelled", "failed"].includes(e.state)).sort((a, b) => new Date(a.publish_at || a.upload_at) - new Date(b.publish_at || b.upload_at));
      $("#upcoming").innerHTML = up.length ? up.slice(0, 12).map((e) => `<div class="list-item" style="cursor:pointer" data-ev="${e.id}"><div style="width:48px">${E.thumb(e.clip && e.clip.thumb_url, { vertical: true })}</div><div class="grow"><b class="small clamp2">${h(e.title)}</b><div class="small muted">${fmt.dtTz(e.publish_at || e.upload_at, tz)} · in ${fmt.until(e.publish_at || e.upload_at)}</div><div class="small faint">${e.channel ? h(e.channel.title) : ""}</div></div>${E.badge(e.state)}</div>`).join("") : `<p class="muted small">Nothing scheduled in this range.</p>`;
      $$("#upcoming [data-ev]").forEach((el) => (el.onclick = () => details(events.find((x) => x.id == el.dataset.ev))));
      E.icons();
    }
    function details(ev) {
      const m = E.modal({ title: ev.title, body: `<div class="row nowrap"><div style="width:90px">${E.thumb(ev.clip && ev.clip.thumb_url, { vertical: true })}</div><dl class="kv grow"><dt>Status</dt><dd>${E.badge(ev.state)}</dd><dt>Channel</dt><dd>${h(ev.channel ? ev.channel.title : "—")}</dd>
        ${ev.publish_at ? `<dt>Publishes</dt><dd>${fmt.dtTz(ev.publish_at, tz)}</dd>` : ""}${ev.upload_at ? `<dt>Upload starts</dt><dd>${fmt.dtTz(ev.upload_at, tz)}</dd>` : ""}<dt>Visibility</dt><dd>${h(ev.privacy)}</dd>${ev.youtube_url ? `<dt>YouTube</dt><dd><a href="${h(ev.youtube_url)}" target="_blank" rel="noopener">${h(ev.youtube_video_id)}</a></dd>` : ""}</dl></div>
        <div class="divider"></div><div class="grid g2"><label class="field">New time<input type="datetime-local" id="nd"></label><label class="field">Time zone<select id="ntz">${TZS.map((z) => `<option ${z === tz ? "selected" : ""}>${h(z)}</option>`).join("")}</select></label></div>`,
        actions: [...(["queued", "draft"].includes(ev.state) ? [{ label: "Cancel upload", kind: "btn-danger", onClick: async () => { await E.post(`/api/uploads/${ev.id}/cancel`); E.toast("Cancelled", "success"); load(); } }] : []),
          { label: "Close" }, { label: "Reschedule", kind: "btn-primary", onClick: async ({ body }) => { await E.post(`/api/uploads/${ev.id}/reschedule`, { datetime: body.querySelector("#nd").value, timezone: body.querySelector("#ntz").value }); E.toast("Rescheduled", "success"); load(); } }] });
      E.icons();
    }
    $("#prev").onclick = () => { cursor.setMonth(cursor.getMonth() - 1); load(); };
    $("#next").onclick = () => { cursor.setMonth(cursor.getMonth() + 1); load(); };
    $("#today").onclick = () => { cursor = new Date(); cursor.setDate(1); load(); };
    $("#bestBtn").onclick = () => E.busy($("#bestBtn"), async () => {
      let r; try { r = await E.get(`/api/schedules/best-time?timezone=${encodeURIComponent(tz)}`); } catch (e) { if (isNoChannel(e)) { $("#best").innerHTML = E.notice("warn", 'Connect a channel to analyze posting times. <a href="/settings#youtube">Connect</a>'); E.icons(); return; } throw e; }
      $("#best").innerHTML = `<div class="small muted">Method: ${h(r.method)} · sample ${r.sample_size} videos${r.confidence ? " · confidence " + h(r.confidence) : ""}</div>
        ${r.hours ? `<div class="mt"><b class="small">Best publish windows (${h(r.timezone)})</b><div class="list">${r.hours.map((x) => `<div class="list-item small"><b style="width:110px">${h(x.window)}</b><span class="grow">${fmt.num(x.median_views_per_day)} median views/day</span><span class="faint">n=${x.uploads}${x.vs_channel_median ? ` · ${x.vs_channel_median}× median` : ""}</span></div>`).join("")}</div></div>` : ""}
        ${r.days ? `<div class="mt"><b class="small">Best days</b><div class="row mt-s">${r.days.map((d) => `<span class="chip">${h(d.day)} · ${fmt.num(d.median_views_per_day)}/day (n=${d.uploads})</span>`).join("")}</div></div>` : ""}
        ${r.windows ? `<div class="list mt">${r.windows.map((w) => `<div class="list-item small"><b>${h(w.label)}</b><span class="muted">${h(w.detail)}</span></div>`).join("")}</div>` : ""}
        <div class="mt">${E.notice("info", h(r.note))}</div>`; E.icons();
    });
    load();
  };

  // ================================================================ ANALYTICS
  E.pages.analytics = async function () {
    let days = 28, custom = null;
    $$("#range button").forEach((b) => (b.onclick = () => { $$("#range button").forEach((x) => x.classList.toggle("on", x === b)); $("#customRange").classList.toggle("hidden", b.dataset.d !== "custom"); if (b.dataset.d !== "custom") { days = +b.dataset.d; custom = null; load(); } }));
    $("#applyRange").onclick = () => { custom = [$("#cs").value, $("#ce").value]; if (!custom[0] || !custom[1]) return E.toast("Pick both dates.", "warning"); load(); };
    $("#refresh").onclick = () => E.busy($("#refresh"), () => load(true));
    async function load(refresh) {
      const q = custom ? `start=${custom[0]}&end=${custom[1]}` : `days=${days}`;
      $("#body").innerHTML = `<div class="grid g4">${E.skeleton(4, 96)}</div>${E.skeleton(2, 260)}`;
      let d; try { d = await E.get(`/api/analytics/overview?${q}${refresh ? "&refresh=1" : ""}`); } catch (e) { if (isNoChannel(e)) return needChannel($("#body"), "YouTube Analytics"); $("#body").innerHTML = E.notice("danger", h(e.message)); E.icons(); return; }
      $("#metaBar").innerHTML = E.notice("info", `<b>${h(d.channel.title)}</b> · ${h(d.range.start)} → ${h(d.range.end)} · ${h(d.meta.source)} · fetched ${fmt.ago(d.meta.fetched_at)}${d.meta.from_cache ? " <span class='badge plain'>cached</span>" : " <span class='badge b-success plain'>current</span>"} · ${h(d.meta.delay_note)}`);
      const tot = d.totals.available && d.totals.rows[0] ? d.totals.rows[0] : null;
      const unav = (sec) => (sec && !sec.available ? `<p class="small muted">Unavailable: ${h(sec.reason || "not returned by the API")}</p>` : "");
      const k = (icon, label, v, sub = "") => `<div class="card stat"><div class="label"><i data-lucide="${icon}"></i>${label}</div><div class="value ${v == null ? "na" : ""}">${v == null ? "—" : v}</div><div class="sub">${sub}</div></div>`;
      const eng = tot && tot.views ? ((100 * ((tot.likes || 0) + (tot.comments || 0))) / tot.views).toFixed(2) + "%" : null;
      $("#body").innerHTML = `${tot ? "" : E.notice("warn", "Totals unavailable: " + h(d.totals.reason || "no data in this range"))}
        <div class="grid g4">${k("eye", "Views", tot && fmt.num(tot.views))}${k("clock", "Watch time", tot && fmt.num(Math.round(tot.estimatedMinutesWatched / 60)) + " h")}${k("timer", "Avg view duration", tot && fmt.dur(tot.averageViewDuration), tot && tot.averageViewPercentage != null ? `${tot.averageViewPercentage.toFixed(1)}% average viewed` : "")}${k("heart", "Engagement rate", eng, "(likes + comments) / views · computed")}
          ${k("thumbs-up", "Likes", tot && fmt.num(tot.likes))}${k("message-circle", "Comments", tot && fmt.num(tot.comments))}${k("user-plus", "Subscribers gained / lost", tot && `+${fmt.num(tot.subscribersGained)} / −${fmt.num(tot.subscribersLost)}`)}${k("users", "Net subscribers", tot && ((tot.subscribersGained - tot.subscribersLost) >= 0 ? "+" : "") + fmt.num(tot.subscribersGained - tot.subscribersLost))}</div>
        <div class="grid g2 mt-l"><div class="card"><div class="card-head"><h3><i data-lucide="line-chart"></i>Views over time</h3></div>${unav(d.daily)}<div class="chart-box"><canvas id="cViews"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="users"></i>Subscriber growth</h3></div>${unav(d.daily)}<div class="chart-box"><canvas id="cSubs"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="heart"></i>Engagement trend</h3></div><div class="chart-box"><canvas id="cEng"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="clock"></i>Watch time trend (hours)</h3></div><div class="chart-box"><canvas id="cWatch"></canvas></div></div></div>
        <div class="card mt-l"><div class="card-head"><h3><i data-lucide="trophy"></i>Top performing videos</h3><span class="small faint">Shorts = 3 min or less</span></div>${unav(d.top_videos)}<div class="table-wrap"><table class="t"><thead><tr><th>Video</th><th class="num">Views</th><th class="num">Watch h</th><th class="num">Avg viewed</th><th class="num">Likes</th><th class="num">Subs +</th></tr></thead><tbody>${(d.top_videos.rows || []).map((r) => `<tr><td><div class="row nowrap">${r.thumbnail ? `<img src="${h(r.thumbnail)}" style="width:64px;border-radius:6px" alt="">` : ""}<div><a href="https://youtu.be/${h(r.video)}" target="_blank" rel="noopener" class="clamp2">${h(r.title || r.video)}</a><div class="small faint">${fmt.dur(r.duration)} ${r.duration <= 180 ? '<span class="badge b-accent plain">Short</span>' : ""}</div></div></div></td><td class="num">${fmt.num(r.views)}</td><td class="num">${fmt.num(Math.round((r.estimatedMinutesWatched || 0) / 60))}</td><td class="num">${fmt.pct(r.averageViewPercentage)}</td><td class="num">${fmt.num(r.likes)}</td><td class="num">${fmt.num(r.subscribersGained)}</td></tr>`).join("") || '<tr><td colspan="6" class="muted">No data</td></tr>'}</tbody></table></div></div>
        <div class="grid g3 mt-l"><div class="card"><div class="card-head"><h3><i data-lucide="signpost"></i>Traffic sources</h3></div>${unav(d.traffic)}<div class="chart-box sm"><canvas id="cTraffic"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="globe"></i>Top countries</h3></div>${unav(d.geography)}<div class="chart-box sm"><canvas id="cGeo"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="monitor-smartphone"></i>Devices</h3></div>${unav(d.devices)}<div class="chart-box sm"><canvas id="cDev"></canvas></div></div></div>
        <div class="grid g2 mt-l"><div class="card"><div class="card-head"><h3><i data-lucide="smartphone"></i>Shorts vs long-form</h3></div>${unav(d.content_type)}<div class="chart-box sm"><canvas id="cType"></canvas></div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="calendar-range"></i>Upload frequency & posting time</h3><button class="btn btn-sm" id="loadUploads"><i data-lucide="download"></i>Load</button></div><div id="freq"><p class="small muted">Loads your recent uploads (a few API quota units) to chart weekly upload frequency and performance by publish hour.</p></div></div></div>
        <div class="card mt-l"><div class="card-head"><h3><i data-lucide="git-compare"></i>Compare Shorts published with ELEX</h3><button class="btn btn-sm" id="loadCmp"><i data-lucide="play"></i>Compare</button></div><div id="cmp"><p class="small muted">Compares your ELEX-uploaded Shorts by views, engagement, watch time, subscriber conversion, topic, editing style and upload timing.</p></div></div>`;
      E.icons(); draw(d);
      $("#loadUploads").onclick = () => E.busy($("#loadUploads"), () => uploadsChart());
      $("#loadCmp").onclick = () => E.busy($("#loadCmp"), () => compare(custom ? `start=${custom[0]}&end=${custom[1]}` : `days=${Math.max(days, 90)}`));
    }
    function draw(d) {
      const c = E.chartColors(), rows = d.daily.rows || [], lab = rows.map((r) => r.day);
      if (rows.length) {
        const cv = $("#cViews"); E.chart(cv, { type: "line", data: { labels: lab, datasets: [{ label: "Views", data: rows.map((r) => r.views), borderColor: c.accent, fill: true, backgroundColor: E.gradientFill(cv.getContext("2d"), "#8B5CF6"), tension: .35, pointRadius: 0 }] }, options: { plugins: { legend: { display: false } }, scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } }, y: { beginAtZero: true } } } });
        let cum = 0; E.chart($("#cSubs"), { data: { labels: lab, datasets: [{ type: "bar", label: "Gained", data: rows.map((r) => r.subscribersGained), backgroundColor: c.green + "aa" }, { type: "bar", label: "Lost", data: rows.map((r) => -r.subscribersLost), backgroundColor: c.red + "aa" }, { type: "line", label: "Cumulative net", data: rows.map((r) => (cum += r.subscribersGained - r.subscribersLost)), borderColor: c.cyan, pointRadius: 0, yAxisID: "y1" }] }, options: { scales: { x: { stacked: true, grid: { display: false }, ticks: { maxTicksLimit: 8 } }, y: { stacked: true }, y1: { position: "right", grid: { display: false } } } } });
        E.chart($("#cEng"), { type: "line", data: { labels: lab, datasets: [{ label: "Likes", data: rows.map((r) => r.likes), borderColor: c.cyan, pointRadius: 0, tension: .35 }, { label: "Comments", data: rows.map((r) => r.comments), borderColor: c.amber, pointRadius: 0, tension: .35 }, { label: "Shares", data: rows.map((r) => r.shares), borderColor: c.green, pointRadius: 0, tension: .35 }] }, options: { scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } }, y: { beginAtZero: true } } } });
        E.chart($("#cWatch"), { type: "bar", data: { labels: lab, datasets: [{ label: "Hours watched", data: rows.map((r) => +(r.estimatedMinutesWatched / 60).toFixed(1)), backgroundColor: c.blue + "bb", borderRadius: 4 }] }, options: { plugins: { legend: { display: false } }, scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } } } } });
      }
      const pie = (id, sec, key, label = (x) => fmt.title(String(x).toLowerCase())) => { if (!sec.available || !sec.rows.length) return; E.chart($(id), { type: "doughnut", data: { labels: sec.rows.map((r) => label(r[key])), datasets: [{ data: sec.rows.map((r) => r.views), backgroundColor: c.palette, borderWidth: 0 }] }, options: { cutout: "62%", plugins: { legend: { position: "right" } }, interaction: { mode: "nearest" } } }); };
      pie("#cTraffic", d.traffic, "insightTrafficSourceType"); pie("#cDev", d.devices, "deviceType");
      if (d.geography.available && d.geography.rows.length) { const dn = (() => { try { return new Intl.DisplayNames(undefined, { type: "region" }); } catch (e) { return null; } })(); E.chart($("#cGeo"), { type: "bar", data: { labels: d.geography.rows.map((r) => (dn ? dn.of(r.country) : r.country)), datasets: [{ data: d.geography.rows.map((r) => r.views), backgroundColor: c.accent + "bb", borderRadius: 4 }] }, options: { indexAxis: "y", plugins: { legend: { display: false } } } }); }
      if (d.content_type.available && d.content_type.rows.length) E.chart($("#cType"), { type: "bar", data: { labels: d.content_type.rows.map((r) => fmt.title(String(r.creatorContentType).toLowerCase())), datasets: [{ label: "Views", data: d.content_type.rows.map((r) => r.views), backgroundColor: c.palette }] }, options: { plugins: { legend: { display: false } } } });
    }
    async function uploadsChart() {
      const vids = await E.get("/api/youtube/videos?limit=100");
      const weeks = {}; vids.forEach((v) => { const d = new Date(v.published_at); const k = new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7)).toISOString().slice(0, 10); weeks[k] = (weeks[k] || 0) + 1; });
      const wk = Object.keys(weeks).sort().slice(-16);
      const byHour = Array.from({ length: 8 }, () => []); vids.filter((v) => v.privacy === "public").forEach((v) => { const age = Math.max(1, (Date.now() - new Date(v.published_at)) / 864e5); byHour[Math.floor(new Date(v.published_at).getHours() / 3)].push(v.views / Math.min(age, 90)); });
      const med = (a) => (a.length ? a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)] : null);
      $("#freq").innerHTML = `<div class="grid g2"><div class="chart-box sm"><canvas id="cFreq"></canvas></div><div class="chart-box sm"><canvas id="cHour"></canvas></div></div><p class="small faint mt-s">Publish-hour chart uses your browser's local time and median views/day since publishing (correlation only).</p>`;
      const c = E.chartColors();
      E.chart($("#cFreq"), { type: "bar", data: { labels: wk, datasets: [{ label: "Uploads per week", data: wk.map((k) => weeks[k]), backgroundColor: c.cyan + "bb", borderRadius: 4 }] }, options: { plugins: { legend: { display: false }, title: { display: true, text: "Uploads per week" } }, scales: { x: { ticks: { maxTicksLimit: 6 } } } } });
      E.chart($("#cHour"), { type: "bar", data: { labels: byHour.map((_, i) => `${String(i * 3).padStart(2, "0")}–${String(i * 3 + 3).padStart(2, "0")}`), datasets: [{ label: "Median views/day", data: byHour.map(med), backgroundColor: c.accent + "bb", borderRadius: 4 }] }, options: { plugins: { legend: { display: false }, title: { display: true, text: "Median views/day by publish hour" } } } });
    }
    async function compare(q) {
      const r = await E.get(`/api/analytics/compare?${q}`);
      if (!r.rows.length) { $("#cmp").innerHTML = `<p class="muted small">${h(r.note || "No data.")}</p>`; return; }
      let sortKey = "views", asc = false;
      const cols = [["title", "Short"], ["preset", "Editing style"], ["topic", "Topic"], ["duration", "Length"], ["publish_hour_utc", "Hour (UTC)"], ["views", "Views"], ["engagement_rate", "Engagement %"], ["watch_minutes", "Watch min"], ["avg_view_pct", "Avg viewed %"], ["subs_gained", "Subs +"]];
      const groups = {}; r.rows.forEach((x) => { if (x.views == null) return; const g = (groups[x.preset || "—"] = groups[x.preset || "—"] || { n: 0, views: 0 }); g.n++; g.views += x.views; });
      const paint = () => {
        const rows = r.rows.slice().sort((a, b) => ((a[sortKey] ?? -1) > (b[sortKey] ?? -1) ? 1 : -1) * (asc ? 1 : -1));
        $("#cmp").innerHTML = `${r.available ? "" : E.notice("warn", h(r.reason || "Per-video analytics unavailable"))}<div class="row mb">${Object.entries(groups).map(([k, g]) => `<span class="chip">${h(fmt.title(k))}: avg ${fmt.num(Math.round(g.views / g.n))} views (n=${g.n})</span>`).join("")}</div>
          <div class="table-wrap"><table class="t"><thead><tr>${cols.map(([k, l]) => `<th class="sortable ${k === "title" || k === "preset" || k === "topic" ? "" : "num"}" data-k="${k}">${l}${k === sortKey ? (asc ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead><tbody>
          ${rows.map((x) => `<tr><td><a href="${h(x.url)}" target="_blank" rel="noopener">${h(x.title)}</a>${x.data !== "available" ? `<div class="small faint">${h(x.data)}</div>` : ""}</td><td>${h(fmt.title(x.preset || "—"))}</td><td>${h(x.topic || "—")}</td><td class="num">${fmt.dur(x.duration)}</td><td class="num">${x.publish_hour_utc ?? "—"}</td><td class="num">${fmt.num(x.views)}</td><td class="num">${x.engagement_rate ?? "—"}</td><td class="num">${fmt.num(x.watch_minutes)}</td><td class="num">${x.avg_view_pct != null ? x.avg_view_pct.toFixed(1) : "—"}</td><td class="num">${fmt.num(x.subs_gained)}</td></tr>`).join("")}</tbody></table></div>`;
        $$("#cmp th[data-k]").forEach((th) => (th.onclick = () => { if (sortKey === th.dataset.k) asc = !asc; else { sortKey = th.dataset.k; asc = false; } paint(); }));
      };
      paint();
    }
    document.addEventListener("elex:theme", () => load());
    load();
  };

  // ================================================================ GROWTH
  E.pages.growth = function () {
    async function load(refresh) {
      $("#body").innerHTML = `<div class="ai-working mb">Analyzing your channel's real performance…</div>${E.skeleton(3, 120)}`;
      let d; try { d = await E.get(`/api/growth/recommendations${refresh ? "?refresh=1" : ""}`); } catch (e) { if (isNoChannel(e)) return needChannel($("#body"), "Growth Intelligence"); $("#body").innerHTML = E.notice("danger", h(e.message)); E.icons(); return; }
      const pr = { high: "b-danger", medium: "b-warn", low: "b-info" };
      const ev = d.evidence || {};
      $("#body").innerHTML = `<div class="small muted mb">Based on ${d.sample_size} public uploads · ${h(d.method)} · ${d.from_cache ? "cached" : "fresh"} (${fmt.ago(d.fetched_at)})</div>
        ${d.narrative ? `<div class="card mb"><div class="card-head"><h2><i data-lucide="sparkles"></i>Summary</h2><span class="tag-est">AI, grounded in the numbers below</span></div><p>${h(d.narrative)}</p></div>` : ""}
        <div class="grid g2">${d.recommendations.map((r) => `<div class="card hover"><div class="row between"><span class="badge ${pr[r.priority] || ""}">${h(r.priority)} priority</span><span class="tag-est">${h(r.category)}</span></div><h3 class="mt-s">${h(r.title)}</h3><p class="muted small mt-s">${h(r.detail)}</p><div class="notice mt"><i data-lucide="database"></i><div class="small"><b>Evidence:</b> ${h(r.evidence)}</div></div></div>`).join("")}</div>
        <div class="grid g3 mt-l">
          <div class="card"><div class="card-head"><h3><i data-lucide="tags"></i>Topic performance</h3></div>${(ev.topics || []).length ? `<div class="list">${ev.topics.map((t) => `<div class="list-item small"><b class="grow">${h(t.topic)}</b><span class="faint">n=${t.videos}</span><span class="badge ${t.vs_channel >= 1.3 ? "b-success" : t.vs_channel <= 0.7 ? "b-danger" : ""} plain">${t.vs_channel}×</span></div>`).join("")}</div>` : '<p class="small muted">Needs topics that appear in 2+ videos.</p>'}</div>
          <div class="card"><div class="card-head"><h3><i data-lucide="ruler"></i>Length performance</h3></div><div class="list">${(ev.lengths || []).map((l) => `<div class="list-item small"><b class="grow">${h(l.length)}</b><span>${fmt.num(l.median_views_per_day)}/day</span><span class="faint">n=${l.videos}</span></div>`).join("")}</div></div>
          <div class="card"><div class="card-head"><h3><i data-lucide="gauge"></i>Channel signals</h3></div><dl class="kv"><dt>Median views/day</dt><dd>${fmt.num(d.channel_median_views_per_day)}</dd><dt>Days between uploads</dt><dd>${ev.median_days_between_uploads ?? "—"}</dd><dt>Median engagement</dt><dd>${ev.median_engagement_rate != null ? ev.median_engagement_rate + "%" : "—"}</dd><dt>Avg % viewed (top videos)</dt><dd>${ev.median_average_view_percentage != null ? ev.median_average_view_percentage + "%" : "Sync Analytics first"}</dd></dl></div></div>
        <div class="card mt-l"><div class="card-head"><h3><i data-lucide="flame"></i>Your strongest recent videos (views/day)</h3></div><div class="grid g-auto-sm">${(d.top_recent || []).map((v) => `<a class="card flat hover" href="${h(v.url)}" target="_blank" rel="noopener" style="padding:8px;color:inherit;text-decoration:none">${E.thumb(v.thumbnail, { dur: v.duration })}<b class="small clamp2 mt-s">${h(v.title)}</b><div class="small muted">${fmt.num(Math.round(v.vpd))}/day · ${fmt.num(v.views)} views</div></a>`).join("")}</div></div>
        <div class="mt-l">${E.notice("info", "<b>Real growth only.</b> ELEX never creates fake subscribers, bot views, engagement-exchange schemes, artificial watch-time loops or any other metric manipulation — they violate YouTube policy and put your channel at risk.", "shield-check")}</div>`;
      E.icons();
    }
    $("#refresh").onclick = () => E.busy($("#refresh"), () => load(true));
    load();
  };

  // ================================================================ COMMENTS
  E.pages.comments = async function () {
    let mod = "published", token = null, items = [];
    try { const vids = await E.get("/api/youtube/videos?limit=50"); $("#video").innerHTML = `<option value="">All videos</option>` + vids.map((v) => `<option value="${h(v.id)}">${h(v.title)}</option>`).join(""); }
    catch (e) { if (isNoChannel(e)) return needChannel($("#list"), "Comment management"); }
    $$("#mod button").forEach((b) => (b.onclick = () => { mod = b.dataset.m; $$("#mod button").forEach((x) => x.classList.toggle("on", x === b)); load(true); }));
    $("#go").onclick = () => load(true); $("#video").onchange = () => load(true); $("#q").onkeydown = (e) => e.key === "Enter" && load(true);
    $("#more").onclick = () => E.busy($("#more"), () => load(false));
    async function load(reset) {
      if (reset) { token = null; items = []; $("#list").innerHTML = E.skeleton(4, 90); }
      let r; try { r = await E.get(`/api/comments?moderation=${mod}&video_id=${encodeURIComponent($("#video").value)}&q=${encodeURIComponent($("#q").value)}${token ? "&page_token=" + token : ""}`); }
      catch (e) { if (isNoChannel(e)) return needChannel($("#list"), "Comment management"); $("#list").innerHTML = E.notice("danger", h(e.message)); E.icons(); return; }
      token = r.next_page_token; items = items.concat(r.items); render(); $("#more").classList.toggle("hidden", !token);
    }
    function render() {
      $("#list").innerHTML = items.length ? items.map((c, i) => `<div class="card" style="padding:14px"><div class="row nowrap" style="align-items:flex-start"><img class="avatar" src="${h(c.author_image || "")}" alt="">
        <div class="grow"><div class="row"><b>${h(c.author)}</b><span class="small faint">${fmt.ago(c.published_at)}</span>${c.video_id ? `<a class="small" href="https://youtu.be/${h(c.video_id)}" target="_blank" rel="noopener">video</a>` : ""}${mod !== "published" ? E.badge("awaiting_approval", mod) : ""}</div>
          <p style="white-space:pre-wrap" class="mt-s">${h(c.text)}</p><div class="row small muted mt-s"><span><i data-lucide="thumbs-up" style="width:13px"></i> ${c.likes || 0}</span><span>${c.reply_count || 0} replies</span></div>
          ${c.replies.length ? `<div class="col mt" style="border-left:2px solid var(--border);padding-left:12px">${c.replies.map((r) => `<div class="small"><b>${h(r.author)}</b> <span class="faint">${fmt.ago(r.published_at)}</span><div>${h(r.text)}</div><button class="btn btn-ghost btn-sm" data-delr="${h(r.id)}" title="Delete (only works for your own replies)"><i data-lucide="trash-2"></i></button></div>`).join("")}</div>` : ""}
          <div class="row mt"><button class="btn btn-sm" data-reply="${i}"><i data-lucide="reply"></i>Reply</button>
            ${mod !== "published" ? `<button class="btn btn-sm btn-success" data-modr="${i}" data-s="published"><i data-lucide="check"></i>Approve</button>` : `<button class="btn btn-sm" data-modr="${i}" data-s="heldForReview"><i data-lucide="eye-off"></i>Hold for review</button>`}
            <button class="btn btn-sm btn-danger" data-modr="${i}" data-s="rejected"><i data-lucide="ban"></i>Reject</button></div>
          <div id="rb-${i}"></div></div></div></div>`).join("") : E.empty("message-square", "No comments", mod === "published" ? "No published comments match." : "Nothing waiting for review.");
      E.icons();
      $$("[data-reply]").forEach((b) => (b.onclick = () => replyBox(+b.dataset.reply)));
      $$("[data-modr]").forEach((b) => (b.onclick = async () => { const c = items[+b.dataset.modr], s = b.dataset.s; let ban = false;
        if (s === "rejected") { const r = await E.confirm({ title: "Reject comment?", danger: true, confirmLabel: "Reject", html: true, message: `<p class="muted">The comment will be hidden from your channel.</p><label class="check mt"><input type="checkbox" id="ban"> Also hide future comments from ${h(c.author)}</label>` }); if (!r) return; ban = r.querySelector("#ban").checked; }
        try { await E.post("/api/comments/moderate", { comment_id: c.comment_id, status: s, ban_author: ban }); E.toast("Moderation updated", "success"); items.splice(+b.dataset.modr, 1); render(); } catch (e) { E.fail(e); } }));
      $$("[data-delr]").forEach((b) => (b.onclick = async () => { if (!(await E.confirm({ title: "Delete this reply?", danger: true, confirmLabel: "Delete", message: "YouTube only allows deleting comments you wrote." }))) return; try { await E.delete(`/api/comments/${encodeURIComponent(b.dataset.delr)}`); E.toast("Deleted", "success"); load(true); } catch (e) { E.fail(e); } }));
    }
    function replyBox(i) {
      const c = items[i], el = $(`#rb-${i}`);
      el.innerHTML = `<div class="card flat mt"><textarea id="rt-${i}" rows="3" placeholder="Write a reply…"></textarea><div class="row mt-s"><button class="btn btn-sm" id="sg-${i}"><i data-lucide="sparkles"></i>Suggest replies</button><span class="grow"></span><button class="btn btn-sm btn-primary" id="sd-${i}"><i data-lucide="send"></i>Post reply</button></div><div id="sgo-${i}" class="col mt-s"></div></div>`;
      E.icons();
      $(`#sg-${i}`).onclick = () => E.busy($(`#sg-${i}`), async () => { const r = await E.post("/api/comments/suggest", { text: c.text, video_title: $("#video").selectedOptions[0] ? $("#video").selectedOptions[0].text : "" });
        $(`#sgo-${i}`).innerHTML = r.replies.length ? r.replies.map((t, k) => `<div class="preset-card" data-k="${k}"><p style="color:var(--text);font-size:13px">${h(t)}</p></div>`).join("") + `<div class="small faint">${h(r.method)} · review before posting</div>` : `<p class="small muted">${h(r.note)}</p>`;
        $$(`#sgo-${i} [data-k]`).forEach((p) => (p.onclick = () => ($(`#rt-${i}`).value = r.replies[+p.dataset.k]))); });
      $(`#sd-${i}`).onclick = () => E.busy($(`#sd-${i}`), async () => { const t = $(`#rt-${i}`).value.trim(); if (!t) throw new Error("Write a reply first.");
        await E.post("/api/comments/reply", { parent_id: c.comment_id, text: t }); E.toast("Reply posted", "success"); c.replies.push({ author: "You", text: t, published_at: new Date().toISOString() }); render(); });
    }
    load(true);
  };

  // ================================================================ AUTOMATION
  E.pages.automation = async function () {
    const S = await settings();
    const P = await E.get("/api/editor/presets");
    let projects = [], chans = [];
    async function load() {
      const [d, ps, cs] = await Promise.all([E.get("/api/workflows"), E.get("/api/projects"), E.get("/api/youtube/channels")]); projects = ps; chans = cs;
      $("#presets").innerHTML = d.presets.length ? d.presets.map((p) => `<div class="card hover"><div class="row between"><h3>${h(p.name)}</h3><label class="switch" title="Enable automation"><input type="checkbox" data-en="${p.id}" ${p.enabled ? "checked" : ""}><span class="track"></span></label></div>
        <div class="row mt-s">${p.config.clip_count}× ~${p.config.clip_length}s<span class="chip">${h(fmt.title(p.config.edit_preset))}</span><span class="chip">${h(fmt.title(p.config.caption_style))}</span></div>
        <dl class="kv mt"><dt>Approval</dt><dd>${p.approval_required ? "Required before publishing" : "Not required"}</dd><dt>Publishing</dt><dd>${p.publish_authorized ? `Authorized → <b>${h(p.channel_title || "?")}</b>` : "Not authorized (drafts only)"}</dd><dt>Schedule</dt><dd>${p.config.schedule.mode === "slots" ? `${h(p.config.schedule.times.join(", "))} every ${p.config.schedule.every_days} day(s) · ${h(p.config.schedule.timezone)}` : "Upload as soon as approved"}</dd><dt>Trigger</dt><dd>${p.run_on_import && p.enabled ? "Runs automatically on new imports" : "Manual"}</dd></dl>
        <div class="row mt"><button class="btn btn-sm btn-primary" data-run="${p.id}"><i data-lucide="play"></i>Run on project</button><button class="btn btn-sm" data-edit="${p.id}"><i data-lucide="pencil"></i>Edit</button><button class="btn btn-sm btn-ghost btn-icon" data-del="${p.id}"><i data-lucide="trash-2"></i></button></div></div>`).join("")
        : `<div style="grid-column:1/-1" class="card">${E.empty("workflow", "No workflows yet", "Create a reusable pipeline for turning long videos into scheduled Shorts.", '<button class="btn btn-primary" id="emptyNew"><i data-lucide="plus"></i>Create workflow</button>')}</div>`;
      renderRuns(d.runs); E.icons();
      const en = $("#emptyNew"); if (en) en.onclick = () => edit(null);
      $$("[data-en]").forEach((x) => (x.onchange = async () => { const p = d.presets.find((q) => q.id == x.dataset.en); try { await E.put(`/api/workflows/${p.id}`, { ...p, enabled: x.checked, confirm_channel_name: p.channel_title }); E.toast(x.checked ? "Automation enabled" : "Automation disabled", "success"); } catch (e) { E.fail(e); x.checked = !x.checked; } }));
      $$("[data-edit]").forEach((b) => (b.onclick = () => edit(d.presets.find((q) => q.id == b.dataset.edit))));
      $$("[data-del]").forEach((b) => (b.onclick = async () => { if (await E.confirm({ title: "Delete workflow?", danger: true, confirmLabel: "Delete", message: "Past runs and their Shorts are kept." })) { await E.delete(`/api/workflows/${b.dataset.del}`); load(); } }));
      $$("[data-run]").forEach((b) => (b.onclick = () => run(d.presets.find((q) => q.id == b.dataset.run))));
    }
    function renderRuns(runs) {
      $("#runs").innerHTML = runs.length ? runs.map((j) => `<div class="card flat" style="padding:12px"><div class="row between"><b>Run #${j.id}</b><div class="row">${E.badge(j.status)}<span class="small faint">${fmt.ago(j.created_at)}</span></div></div>
        ${["queued", "processing", "paused"].includes(j.status) ? `<div class="mt-s">${E.progress(j.progress, j.status === "queued")}</div>` : ""}<div class="small muted mt-s">${h(j.error || j.message || "")}</div>
        <div class="row mt-s"><button class="btn btn-sm btn-ghost" data-log="${j.id}"><i data-lucide="scroll-text"></i>Log</button>
          ${j.status === "processing" ? `<button class="btn btn-sm" data-pause="${j.id}"><i data-lucide="pause"></i>Pause</button>` : ""}${j.status === "paused" ? `<button class="btn btn-sm" data-resume="${j.id}"><i data-lucide="play"></i>Resume</button>` : ""}
          ${["queued", "processing", "paused", "waiting_approval"].includes(j.status) ? `<button class="btn btn-sm" data-cancel="${j.id}"><i data-lucide="x"></i>Cancel</button>` : ""}${["failed", "cancelled"].includes(j.status) ? `<button class="btn btn-sm" data-retry="${j.id}"><i data-lucide="rotate-ccw"></i>Retry</button>` : ""}
          ${j.status === "waiting_approval" ? `<button class="btn btn-sm btn-primary" data-review="${j.id}"><i data-lucide="check-check"></i>Review & approve</button>` : ""}</div></div>`).join("") : `<p class="muted small">No runs yet.</p>`;
      E.icons();
      const act = (attr, fn) => $$(`#runs [data-${attr}]`).forEach((b) => (b.onclick = async () => { try { await fn(b.dataset[attr]); load(); } catch (e) { E.fail(e); } }));
      act("pause", (id) => E.post(`/api/jobs/${id}/pause`)); act("resume", (id) => E.post(`/api/jobs/${id}/resume`)); act("cancel", (id) => E.post(`/api/jobs/${id}/cancel`)); act("retry", (id) => E.post(`/api/jobs/${id}/retry`));
      $$("#runs [data-log]").forEach((b) => (b.onclick = async () => { const j = await E.get(`/api/jobs/${b.dataset.log}`); E.modal({ title: `Run #${j.id} log`, size: "wide", body: `<pre class="mono" style="white-space:pre-wrap;max-height:60vh;overflow:auto;background:var(--surface-2);padding:12px;border-radius:10px">${h(j.log || "—")}</pre>` }); }));
      $$("#runs [data-review]").forEach((b) => (b.onclick = () => review(runs.find((r) => r.id == b.dataset.review))));
      runs.filter((j) => ["queued", "processing"].includes(j.status)).forEach((j) => E.watchJob(j.id, (x) => { if (["completed", "failed", "cancelled", "waiting_approval"].includes(x.status)) load(); }));
    }
    async function review(job) {
      const ups = (await E.get("/api/uploads?state=awaiting_approval")).filter((u) => (job.result.uploads || []).includes(u.id));
      const m = E.modal({ title: `Approve Shorts from run #${job.id}`, size: "xwide", body: `<p class="muted small">Pick the Shorts to publish. Unchecked ones are kept as drafts. ${ups[0] && ups[0].channel ? `Destination: <b>${h(ups[0].channel.title)}</b>.` : "This workflow has no authorized channel, so approved Shorts become drafts."}</p>
        <div class="grid g-auto-sm mt">${ups.map((u) => `<div class="card flat" style="padding:10px"><label class="check"><input type="checkbox" data-u="${u.id}" checked><b class="small clamp2">${h(u.title)}</b></label><div class="vframe mt-s" style="max-height:340px"><video src="/media/clip/${u.clip_id}/video" controls preload="none" poster="${h((u.clip && u.clip.thumb_url) || "")}" style="object-fit:contain"></video></div><p class="small muted mt-s clamp3">${h(u.description)}</p></div>`).join("") || "<p>No pending Shorts.</p>"}</div>`,
        actions: [{ label: "Reject all", kind: "btn-danger", onClick: async () => { await E.post(`/api/workflows/jobs/${job.id}/reject`); E.toast("Run rejected; Shorts kept as drafts", "info"); load(); } },
          { label: "Approve selected", kind: "btn-primary", icon: "check", onClick: async ({ body }) => { const ids = [...body.querySelectorAll("[data-u]:checked")].map((x) => +x.dataset.u); const r = await E.post(`/api/workflows/jobs/${job.id}/approve`, { upload_ids: ids }); E.toast(r.message, "success"); load(); } }] });
      E.icons();
    }
    async function run(p) {
      if (!projects.length) return E.toast("Import a video first.", "warning");
      const r = await E.confirm({ title: `Run “${p.name}”`, confirmLabel: "Start workflow", html: true, message: `<label class="field">Project<select id="rp">${projects.map((x) => `<option value="${x.id}">${h(x.name)}</option>`).join("")}</select></label><label class="check mt"><input type="checkbox" id="ra"> Re-analyze even if candidates exist</label>
        <p class="small faint mt">${p.publish_authorized ? (p.approval_required ? "Shorts will wait for your approval before uploading." : `<b>Uploads to ${h(p.channel_title)} start automatically</b> (scheduled as private until publish time when slots are set).`) : "Results are saved as drafts — this workflow is not authorized to publish."}</p>` });
      if (!r) return;
      try { const j = await E.post(`/api/workflows/${p.id}/run`, { project_id: +r.querySelector("#rp").value, reanalyze: r.querySelector("#ra").checked }); E.toast(`Workflow started (run #${j.id})`, "success"); load(); } catch (e) { E.fail(e); }
    }
    function edit(p) {
      const c = (p && p.config) || { clip_count: S.default_clip_count, clip_length: S.default_clip_duration, edit_preset: S.default_edit_preset, caption_style: S.default_caption_style, captions: true, quality: "balanced", language: "auto", category: S.default_category, schedule: { mode: "none", times: ["18:00"], every_days: 1, privacy: "private", timezone: S.timezone }, failure_behavior: "skip" };
      const sc = c.schedule || {};
      E.modal({ title: p ? `Edit “${p.name}”` : "New workflow", size: "wide", body: `<div class="grid g2">
        <label class="field">Name<input type="text" id="wn" value="${h(p ? p.name : "Daily Shorts")}"></label>
        <label class="field">Number of Shorts<input type="number" id="wc" min="1" max="20" value="${c.clip_count}"></label>
        <label class="field">Preferred clip length (s)<input type="number" id="wl" min="10" max="180" value="${c.clip_length}"></label>
        <label class="field">Editing style<select id="wp">${P.edit_presets.map((x) => `<option value="${x.key}" ${x.key === c.edit_preset ? "selected" : ""}>${h(x.label)}</option>`).join("")}</select></label>
        <label class="field">Caption style<select id="wcs">${P.caption_styles.map((x) => `<option value="${x.key}" ${x.key === c.caption_style ? "selected" : ""}>${h(x.label)}</option>`).join("")}</select></label>
        <label class="field">Export quality<select id="wq">${E.options([["fast", "Fast"], ["balanced", "Balanced"], ["high", "High"], ["max", "Maximum"]], c.quality)}</select></label>
        <label class="field">Metadata language<select id="wlang">${E.options([["auto", "Same as video"], ["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"], ["ar", "Arabic"], ["es", "Spanish"]], c.language)}</select></label>
        <label class="field">If a clip fails<select id="wf">${E.options([["skip", "Skip it and continue"], ["stop", "Stop the workflow"]], c.failure_behavior)}</select></label></div>
        <div class="row mt"><label class="switch"><input type="checkbox" id="wcap" ${c.captions !== false ? "checked" : ""}><span class="track"></span>Captions</label><label class="switch"><input type="checkbox" id="wenh" ${c.enhance ? "checked" : ""}><span class="track"></span>Light enhancement (denoise + voice cleanup)</label></div>
        <div class="divider"></div><b>Publishing</b>
        <div class="grid g2 mt-s"><label class="field">Destination channel<select id="wch"><option value="">None (drafts only)</option>${chans.map((x) => `<option value="${x.id}" ${p && p.channel_db_id === x.id ? "selected" : ""}>${h(x.title)}</option>`).join("")}</select></label>
          <label class="field">Visibility (no schedule)<select id="wpriv">${E.options([["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"]], sc.privacy || "private")}</select></label></div>
        <div class="row mt"><label class="switch"><input type="checkbox" id="wapp" ${!p || p.approval_required ? "checked" : ""}><span class="track"></span>Require my approval before publishing</label><label class="switch"><input type="checkbox" id="wauth" ${p && p.publish_authorized ? "checked" : ""}><span class="track"></span>Authorize this workflow to upload to the channel</label></div>
        <label class="field mt hidden" id="wconfF">Type the channel name to authorize<input type="text" id="wconf" placeholder="Exact channel name"></label>
        <div class="grid g3 mt"><label class="field">Schedule<select id="wsm">${E.options([["none", "Upload when approved"], ["slots", "Spread across time slots"]], sc.mode || "none")}</select></label>
          <label class="field">Times (HH:MM, comma-separated)<input type="text" id="wst" value="${h((sc.times || ["18:00"]).join(", "))}"></label><label class="field">Every N days<input type="number" id="wse" min="1" max="14" value="${sc.every_days || 1}"></label></div>
        <label class="field mt">Time zone<select id="wtz">${TZS.map((z) => `<option ${z === (sc.timezone || S.timezone) ? "selected" : ""}>${h(z)}</option>`).join("")}</select></label>
        <div class="divider"></div><div class="row"><label class="switch"><input type="checkbox" id="wen" ${p && p.enabled ? "checked" : ""}><span class="track"></span>Enabled</label><label class="switch"><input type="checkbox" id="wroi" ${p && p.run_on_import ? "checked" : ""}><span class="track"></span>Run automatically on every new import</label></div>
        <p class="small faint mt-s">Scheduled slots upload as Private with YouTube's publishAt, so videos go public at the slot time even if ELEX is closed. Publishing without approval also requires “Allow automatic publishing” in Settings › Automation.</p>`,
        actions: [{ label: "Cancel" }, { label: p ? "Save" : "Create", kind: "btn-primary", onClick: async ({ body }) => {
          const g = (id) => body.querySelector("#" + id);
          const payload = { name: g("wn").value, enabled: g("wen").checked, run_on_import: g("wroi").checked, approval_required: g("wapp").checked, publish_authorized: g("wauth").checked, channel_db_id: g("wch").value || null, confirm_channel_name: g("wconf").value,
            config: { clip_count: +g("wc").value, clip_length: +g("wl").value, edit_preset: g("wp").value, caption_style: g("wcs").value, captions: g("wcap").checked, enhance: g("wenh").checked, quality: g("wq").value, language: g("wlang").value, failure_behavior: g("wf").value,
              schedule: { mode: g("wsm").value, times: g("wst").value.split(",").map((s) => s.trim()).filter(Boolean), every_days: +g("wse").value, privacy: g("wpriv").value, timezone: g("wtz").value } } };
          if (p && payload.publish_authorized && p.publish_authorized && String(p.channel_db_id) === String(payload.channel_db_id) && !payload.confirm_channel_name) payload.confirm_channel_name = p.channel_title;
          if (p) await E.put(`/api/workflows/${p.id}`, payload); else await E.post("/api/workflows", payload); E.toast("Workflow saved", "success"); load(); } }] });
      const sync = () => { const need = $("#wauth").checked && !(p && p.publish_authorized && String(p.channel_db_id) === $("#wch").value); $("#wconfF").classList.toggle("hidden", !need); };
      $("#wauth").onchange = $("#wch").onchange = sync; sync();
    }
    $("#newWf").onclick = () => edit(null);
    $("#reload").onclick = load;
    load();
  };

  // ================================================================ SETTINGS
  E.pages.settings = async function () {
    let data = await E.get("/api/settings"), diag = null;
    const P = await E.get("/api/editor/presets");
    const s = () => data.settings;
    const tabs = $$("#tabs button");
    const show = (t) => { tabs.forEach((b) => b.classList.toggle("on", b.dataset.t === t)); history.replaceState(null, "", "#" + t); render(t); };
    tabs.forEach((b) => (b.onclick = () => show(b.dataset.t)));
    const fld = (k, label, input, hint = "") => `<label class="field">${label}${hint ? ` <span class="hint">${hint}</span>` : ""}${input}</label>`;
    const sel = (k, opts) => `<select data-s="${k}">${E.options(opts, s()[k])}</select>`;
    const txt = (k, ph = "", type = "text") => `<input type="${type}" data-s="${k}" value="${h(s()[k] ?? "")}" placeholder="${h(ph)}">`;
    const tog = (k, label) => `<label class="switch"><input type="checkbox" data-s="${k}" ${s()[k] ? "checked" : ""}><span class="track"></span>${label}</label>`;
    const saveBar = `<div class="row end mt"><button class="btn btn-primary" id="saveS"><i data-lucide="save"></i>Save settings</button></div>`;
    function bindSave() {
      const b = $("#saveS"); if (!b) return;
      b.onclick = () => E.busy(b, async () => { const body = {}; $$("[data-s]").forEach((el) => (body[el.dataset.s] = el.type === "checkbox" ? el.checked : el.value));
        data.settings = await E.put("/api/settings", body); if (body.theme) { document.documentElement.dataset.theme = body.theme; try { localStorage.setItem("elex-theme", body.theme); } catch (e) {} } E.toast("Settings saved", "success"); });
    }
    async function render(t) {
      const pane = $("#pane");
      if (t === "general") pane.innerHTML = `<div class="card"><div class="grid g2">${fld("app_name", "Application name", txt("app_name"))}${fld("theme", "Theme", sel("theme", [["dark", "Dark"], ["light", "Light"]]))}
          ${fld("language", "Interface & default content language", sel("language", [["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"]]))}${fld("timezone", "Time zone", `<select data-s="timezone">${TZS.map((z) => `<option ${z === s().timezone ? "selected" : ""}>${h(z)}</option>`).join("")}</select>`, "used for scheduling & display")}
          ${fld("export_folder", "Default export folder", txt("export_folder", "Leave empty to use ELEX storage"), "must exist on this computer")}</div>
          <div class="divider"></div><b>Notifications</b><div class="row mt-s">${tog("notify_render", "Render finished")}${tog("notify_upload", "Upload finished")}${tog("notify_schedule", "Upcoming scheduled publish")}</div>${saveBar}</div>`;
      else if (t === "video") { diag = diag || (await E.get("/api/settings/diagnostics")); const enc = diag.ffmpeg.encoders || [];
        pane.innerHTML = `<div class="card"><div class="grid g2">${fld("default_resolution", "Default Shorts resolution", sel("default_resolution", [["1080x1920", "1080×1920"], ["2160x3840", "2160×3840 (4K)"], ["720x1280", "720×1280"]]))}
          ${fld("default_reframe", "Default Shorts framing", sel("default_reframe", (P && P.framings ? P.framings.map((f) => [f.key, f.label]) : [["blur", "Full video + blurred background (no crop)"], ["fit", "Full video + black bars (no crop)"], ["face", "Face tracking crop (cuts the sides)"], ["center", "Centre crop (cuts the sides)"]])), "used for new Shorts and clips you haven't edited")}
          ${fld("default_fps", "Default frame rate", sel("default_fps", [[24, "24"], [25, "25"], [30, "30"], [60, "60"]]))}${fld("output_format", "Output format", `<select data-s="output_format"><option value="mp4">MP4 (H.264 + AAC)</option></select>`)}
          ${fld("default_quality", "Default export quality", sel("default_quality", [["fast", "Fast"], ["balanced", "Balanced"], ["high", "High"], ["max", "Maximum"]]))}
          ${fld("hw_encoder", "Hardware acceleration", `<select data-s="hw_encoder">${[["none", "None (CPU, libx264)"], ["nvenc", "NVIDIA NVENC"], ["qsv", "Intel Quick Sync"], ["amf", "AMD AMF"]].map(([v, l]) => `<option value="${v}" ${v === s().hw_encoder ? "selected" : ""} ${v !== "none" && !enc.includes("h264_" + v) ? "disabled" : ""}>${l}${v !== "none" && !enc.includes("h264_" + v) ? " — not available in your FFmpeg" : ""}</option>`).join("")}</select>`, "falls back to CPU automatically")}
          ${fld("max_concurrent_jobs", "Max concurrent renders", `<input type="number" data-s="max_concurrent_jobs" min="1" max="8" value="${s().max_concurrent_jobs}">`)}
          ${fld("temp_storage_limit_gb", "Temporary storage limit (GB)", `<input type="number" data-s="temp_storage_limit_gb" min="1" value="${s().temp_storage_limit_gb}">`, "temp files older than 12h are cleaned automatically")}</div>${saveBar}</div>`; }
      else if (t === "ai") { diag = diag || (await E.get("/api/settings/diagnostics")); const tp = diag.transcription.providers;
        pane.innerHTML = `<div class="grid g2"><div class="card"><div class="card-head"><h2><i data-lucide="brain"></i>AI provider</h2>${diag.ai.ready ? '<span class="badge b-success">Ready</span>' : '<span class="badge b-warn">Heuristic mode</span>'}</div><div class="col">
          ${fld("ai_provider", "Provider", sel("ai_provider", [["none", "None — heuristic mode"], ["openai", "OpenAI"], ["gemini", "Google Gemini"], ["anthropic", "Anthropic Claude"], ["ollama", "Local (Ollama / OpenAI-compatible)"]]))}
          ${fld("ai_model", "Model", txt("ai_model", "Leave empty for the provider default"), "e.g. gpt-4.1-mini, gemini-2.5-flash, llama3.1")}
          ${fld("ai_base_url", "Base URL", txt("ai_base_url", "Only for Ollama / OpenAI-compatible servers"))}
          ${fld("ai_monthly_call_limit", "Monthly AI call limit (cost control)", `<input type="number" data-s="ai_monthly_call_limit" min="0" value="${s().ai_monthly_call_limit}">`, `${diag.ai.calls_this_month ?? 0} used this month`)}
          <p class="small muted">${h(diag.ai.detail || "")} API keys go in the Credentials tab.</p><div class="row"><button class="btn" id="aiTest"><i data-lucide="plug-zap"></i>Test connection</button></div></div></div>
          <div class="card"><div class="card-head"><h2><i data-lucide="audio-lines"></i>Transcription</h2></div><div class="col">
          ${fld("transcription_provider", "Provider", sel("transcription_provider", [["auto", "Auto (local first)"], ["faster_whisper", "faster-whisper (local, free)"], ["openai", "OpenAI Whisper API"], ["none", "Disabled"]]))}
          ${fld("whisper_model", "Local Whisper model", sel("whisper_model", [["tiny", "tiny (fastest)"], ["base", "base"], ["small", "small (better)"], ["medium", "medium (slow)"], ["large-v3", "large-v3 (best, needs a GPU)"]]))}
          <dl class="kv"><dt>faster-whisper</dt><dd>${tp.faster_whisper ? '<span class="badge b-success">installed</span>' : '<span class="badge b-warn">not installed</span> run <span class="mono">pip install faster-whisper</span> then restart ELEX'}</dd><dt>OpenAI Whisper</dt><dd>${tp.openai ? '<span class="badge b-success">key configured</span>' : '<span class="badge">no key</span>'}</dd></dl></div></div></div>${saveBar}`;
        $("#aiTest").onclick = () => E.busy($("#aiTest"), async () => { await $("#saveS").onclick(); const r = await E.post("/api/settings/ai-test"); E.toast(r.ok ? `Connected to ${r.status.provider} (${r.status.model})` : "Provider answered unexpectedly", r.ok ? "success" : "warning"); diag = null; }); }
      else if (t === "youtube") renderYouTube(pane);
      else if (t === "automation") pane.innerHTML = `<div class="card"><div class="grid g2">${fld("default_clip_count", "Default number of Shorts", `<input type="number" data-s="default_clip_count" min="1" max="30" value="${s().default_clip_count}">`)}
          ${fld("default_clip_duration", "Default clip length (s)", `<input type="number" data-s="default_clip_duration" min="10" max="180" value="${s().default_clip_duration}">`)}
          ${fld("default_edit_preset", "Default editing preset", sel("default_edit_preset", P.edit_presets.map((p) => [p.key, p.label])))}${fld("default_caption_style", "Auto caption style", sel("default_caption_style", P.caption_styles.map((p) => [p.key, p.label])))}</div>
          <div class="divider"></div><div class="col">${tog("require_approval", "Require approval for workflow publishing by default")}${tog("allow_auto_publish", "Allow workflows to publish without approval (each workflow must still be explicitly authorized for a channel)")}</div>${saveBar}</div>`;
      else if (t === "credentials") renderCreds(pane);
      else if (t === "diagnostics") renderDiag(pane);
      E.icons(); bindSave();
    }
    function renderCreds(pane) {
      const c = data.credentials;
      const row = (k, label, hint) => `<div class="list-item"><div class="grow"><b>${label}</b><div class="small muted">${hint}</div></div>${c[k].configured ? `<span class="badge b-success">${c[k].source === "environment" ? "from .env" : "saved (encrypted)"}</span>` : '<span class="badge">not set</span>'}
        <input type="password" data-c="${k}" placeholder="${c[k].configured ? "•••••••• (enter to replace)" : "Paste key"}" style="max-width:300px" autocomplete="off">${c[k].source === "encrypted_store" ? `<button class="btn btn-sm btn-ghost" data-clear="${k}">Clear</button>` : ""}</div>`;
      pane.innerHTML = `<div class="card">${E.notice("info", "Keys are encrypted at rest on this computer and never sent to the browser. Values in your .env file take priority.")}<div class="list mt">
        ${row("youtube_api_key", "YouTube Data API key", "Optional: for Trending Explorer without a connected channel")}${row("openai_api_key", "OpenAI API key", "AI metadata and/or Whisper transcription")}
        ${row("gemini_api_key", "Google Gemini API key", "AI metadata")}${row("anthropic_api_key", "Anthropic API key", "AI metadata (Claude)")}
        ${row("google_client_id", "Google OAuth client ID", "Alternative to uploading client_secret.json")}${row("google_client_secret", "Google OAuth client secret", "Alternative to uploading client_secret.json")}</div>
        <div class="row end mt"><button class="btn" id="ytTest"><i data-lucide="plug-zap"></i>Test YouTube API key</button><button class="btn btn-primary" id="saveC"><i data-lucide="save"></i>Save keys</button></div></div>`;
      E.icons();
      $("#saveC").onclick = () => E.busy($("#saveC"), async () => { const body = {}; $$("[data-c]").forEach((el) => el.value.trim() && (body[el.dataset.c] = el.value.trim())); if (!Object.keys(body).length) throw new Error("Enter at least one key."); data.credentials = await E.put("/api/settings/credentials", body); diag = null; E.toast("Keys saved", "success"); renderCreds(pane); });
      $$("[data-clear]").forEach((b) => (b.onclick = async () => { data.credentials = await E.put("/api/settings/credentials", { [b.dataset.clear]: "" }); renderCreds(pane); }));
      $("#ytTest").onclick = () => E.busy($("#ytTest"), async () => { const r = await E.post("/api/settings/youtube-key-test"); E.toast(`API key works (${r.categories} categories returned)`, "success"); });
    }
    async function renderYouTube(pane) {
      const chans = await E.get("/api/youtube/channels"); const o = data.oauth;
      const err = E.qs("yt_error"), okc = E.qs("yt_connected");
      pane.innerHTML = `${err ? E.notice("danger", `Connection failed: <b>${h(err)}</b> ${h(E.qs("detail") || "")}. ${err === "access_denied" ? "You declined access on Google's screen." : err === "state_mismatch" ? "The sign-in session expired — try again." : "Check the setup steps below."}`) : ""}${okc ? E.notice("success", "YouTube channel connected.") : ""}
        <div class="split mt"><div class="col" style="gap:18px">
          <div class="card"><div class="card-head"><h2><i data-lucide="youtube"></i>Connected channels</h2><button class="btn btn-primary" id="connect" ${o.configured ? "" : "disabled"}><i data-lucide="link"></i>Connect YouTube Channel</button></div>
            ${chans.length ? `<div class="list">${chans.map((c) => `<div class="list-item" style="align-items:flex-start"><img class="avatar lg" src="${h(c.thumbnail || "")}" alt=""><div class="grow"><div class="row"><b>${h(c.title)}</b>${E.badge(c.status)}${c.is_active ? '<span class="badge b-accent">active</span>' : ""}</div>
              <div class="small muted">${h(c.custom_url || c.channel_id)} · ${c.hidden_subscribers ? "subscribers hidden" : fmt.num(c.subscriber_count) + " subscribers"} · ${fmt.num(c.video_count)} videos · ${fmt.num(c.view_count)} views</div>
              <div class="small faint">Connected ${fmt.date(c.connected_at)} · last sync ${fmt.ago(c.last_sync)}${c.status_detail ? " · " + h(c.status_detail) : ""}</div><div id="health-${c.id}" class="mt-s"></div>
              <div class="row mt-s">${c.is_active ? "" : `<button class="btn btn-sm" data-act="${c.id}"><i data-lucide="check-circle"></i>Make active</button>`}<button class="btn btn-sm" data-sync="${c.id}"><i data-lucide="refresh-cw"></i>Sync</button><button class="btn btn-sm" data-health="${c.id}"><i data-lucide="shield-check"></i>Token health</button>
                ${c.status !== "connected" ? `<button class="btn btn-sm btn-primary" data-reconnect><i data-lucide="link"></i>Reconnect</button>` : ""}<a class="btn btn-sm" href="${h(c.url)}" target="_blank" rel="noopener"><i data-lucide="external-link"></i>Open</a><button class="btn btn-sm btn-danger" data-disc="${c.id}"><i data-lucide="unlink"></i>Disconnect</button></div></div></div>`).join("")}</div>`
              : E.empty("youtube", "No channel connected", o.configured ? "Click “Connect YouTube Channel” and sign in with Google. You'll choose which channel to authorize." : "Finish the one-time Google setup on the right first.")}
            <p class="small faint mt">ELEX requests: upload videos, read channel data, manage comments/video settings, and read analytics. It never asks for your Google password — sign-in happens on Google's own page.</p></div>
          <div class="card"><div class="card-head"><h2><i data-lucide="sliders"></i>Upload defaults</h2></div><div class="grid g2">
            ${fld("default_privacy", "Default visibility", sel("default_privacy", [["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"]]))}${fld("default_meta_language", "Default metadata language", sel("default_meta_language", [["en", "English"], ["ur", "Urdu"], ["hi", "Hindi"], ["ar", "Arabic"]]))}
            ${fld("default_category", "Default category ID", txt("default_category", "22"), "22 = People & Blogs, 27 = Education, 28 = Science & Tech")}${fld("default_region", "Default region (Trending)", txt("default_region", "PK"))}</div>
            <div class="mt">${tog("made_for_kids_default", "Videos are made for kids by default")}</div>${saveBar}</div></div>
          <div class="card"><div class="card-head"><h2><i data-lucide="key-round"></i>One-time Google setup</h2>${o.configured ? `<span class="badge b-success">OAuth client configured (${h(o.type)})</span>` : '<span class="badge b-warn">Not configured</span>'}</div>
            <ol class="steps"><li>Open <a href="https://console.cloud.google.com/projectcreate" target="_blank" rel="noopener">Google Cloud Console</a> and create a project (e.g. “ELEX Automation”).</li>
              <li>In <b>APIs & Services → Library</b>, enable <b>YouTube Data API v3</b> and <b>YouTube Analytics API</b>.</li>
              <li>In <b>OAuth consent screen</b>: choose <b>External</b>, fill in app name and your email, and add your Google account under <b>Test users</b>.</li>
              <li>In <b>Credentials → Create credentials → OAuth client ID</b>, choose <b>Web application</b> and add this <b>Authorized redirect URI</b>:<div class="code-copy mt-s"><code>${h(o.redirect_uri)}</code><button class="btn btn-sm" id="copyUri"><i data-lucide="copy"></i></button></div></li>
              <li>Download the client JSON and upload it here:<div class="row mt-s"><input type="file" id="cs" accept=".json,application/json"><button class="btn btn-sm" id="upCs"><i data-lucide="upload"></i>Upload</button>${o.configured ? '<button class="btn btn-sm btn-ghost" id="rmCs">Remove</button>' : ""}</div></li>
              <li>Click <b>Connect YouTube Channel</b>. While your app is in “Testing” mode, Google shows an “unverified app” notice — choose <b>Continue</b> (it's your own app).</li></ol>
            <p class="small faint mt">Quota: Google gives 10,000 units/day by default. Each upload costs about 1,600 units (~6 uploads/day); trending searches cost 100 each.</p></div></div>`;
      E.icons(); bindSave();
      const connect = async () => { try { const r = await E.get("/api/youtube/connect"); location.href = r.url; } catch (e) { E.fail(e); } };
      $("#connect").onclick = connect; $$("[data-reconnect]").forEach((b) => (b.onclick = connect));
      $("#copyUri").onclick = () => E.copy(o.redirect_uri);
      $("#upCs").onclick = async () => { const f = $("#cs").files[0]; if (!f) return E.toast("Choose the JSON file first.", "warning"); const fd = new FormData(); fd.append("file", f); try { await E.upload("/api/settings/client-secret", fd); data = await E.get("/api/settings"); E.toast("OAuth client saved", "success"); renderYouTube(pane); } catch (e) { E.fail(e); } };
      if ($("#rmCs")) $("#rmCs").onclick = async () => { await E.delete("/api/settings/client-secret"); data = await E.get("/api/settings"); renderYouTube(pane); };
      $$("[data-act]").forEach((b) => (b.onclick = async () => { await E.post(`/api/youtube/channels/${b.dataset.act}/activate`); E.reloadAccount(); renderYouTube(pane); }));
      $$("[data-sync]").forEach((b) => (b.onclick = () => E.busy(b, async () => { await E.post(`/api/youtube/channels/${b.dataset.sync}/sync`); E.toast("Channel synced", "success"); renderYouTube(pane); })));
      $$("[data-health]").forEach((b) => (b.onclick = () => E.busy(b, async () => { const r = await E.get(`/api/youtube/channels/${b.dataset.health}/health?test=1`);
        $(`#health-${b.dataset.health}`).innerHTML = `<div class="card flat" style="padding:10px"><div class="small"><b>${r.live_test && r.live_test.ok ? "✓ Authorization valid" : "✗ " + h((r.live_test || {}).detail || "Problem")}</b> · refresh token ${r.has_refresh_token ? "stored" : "missing"} · access token expires ${fmt.dt(r.expiry)}</div><div class="row mt-s">${r.scopes.map((sc) => `<span class="badge ${sc.granted ? "b-success" : "b-danger"}">${h(sc.label)}</span>`).join("")}</div></div>`; })));
      $$("[data-disc]").forEach((b) => (b.onclick = async () => { const c = chans.find((x) => x.id == b.dataset.disc);
        if (!(await E.confirm({ title: `Disconnect “${c.title}”?`, danger: true, confirmLabel: "Disconnect & revoke", message: "ELEX revokes its Google authorization, deletes the stored tokens and cached analytics, and cancels pending uploads for this channel. Videos already on YouTube are not affected." }))) return;
        try { const r = await E.post(`/api/youtube/channels/${c.id}/disconnect`); E.toast(`Disconnected${r.revoked ? " and revoked at Google" : " (Google revocation could not be confirmed — you can remove access at myaccount.google.com/permissions)"}`, r.revoked ? "success" : "warning", 8000); E.reloadAccount(); renderYouTube(pane); } catch (e) { E.fail(e); } }));
    }
    async function renderDiag(pane) {
      pane.innerHTML = E.skeleton(3, 90); diag = await E.get("/api/settings/diagnostics");
      const card = (icon, title, ok, body) => `<div class="card"><div class="card-head"><h3><i data-lucide="${icon}"></i>${title}</h3><span class="badge ${ok === true ? "b-success" : ok === false ? "b-danger" : "b-warn"}">${ok === true ? "OK" : ok === false ? "Problem" : "Optional"}</span></div>${body}</div>`;
      const d = diag;
      pane.innerHTML = `<div class="grid g3">${card("server", "Backend", true, `<p class="small muted">Flask app running.</p><button class="btn btn-sm mt-s" id="restartBtn"><i data-lucide="rotate-cw"></i>Restart ELEX</button><p class="small faint mt-s">Applies updates; finishes in about 30 seconds.</p>`)}${card("database", "Database", d.database.ok, `<p class="small muted mono">${h(d.database.uri || d.database.error)}</p>`)}
        ${card("film", "FFmpeg", d.ffmpeg.ok, d.ffmpeg.ok ? `<p class="small mono">${h(d.ffmpeg.version || "")}</p><p class="small muted mt-s">Encoders: ${h((d.ffmpeg.encoders || []).join(", "))}</p><p class="small muted">Filters: ${h((d.ffmpeg.filters || []).join(", "))}</p>` : E.notice("danger", h(d.ffmpeg.hint)))}
        ${card("cpu", "Job queue", d.queue.ok, `<p class="small muted">${h(d.queue.mode)} · ${d.queue.active_jobs} active · ${d.queue.render_slots} render slot(s)</p>`)}
        ${card("hard-drive", "Storage", d.storage.ok, `<p class="small muted">${fmt.bytes(d.storage.free_bytes)} free<br><span class="mono">${h(d.storage.path)}</span></p>`)}
        ${card("scan-face", "Face detection", d.vision.ok ? true : null, `<p class="small muted">${h(d.vision.detail)}</p>`)}
        ${card("audio-lines", "Transcription", d.transcription.providers.faster_whisper || d.transcription.providers.openai ? true : null, `<p class="small muted">faster-whisper: ${d.transcription.providers.faster_whisper ? "installed" : "not installed"} · OpenAI: ${d.transcription.providers.openai ? "key set" : "no key"} · selected: ${h(d.transcription.selected)}</p>`)}
        ${card("download", "YouTube link import", d.downloader.ok ? true : false, `<p class="small muted">${d.downloader.installed ? `yt-dlp ${h(d.downloader.version)} · JS runtime: ${h(d.downloader.js_runtime || "missing (install deno)")}` : "yt-dlp not installed — run start_elex.bat again"}</p>`)}
        ${card("brain", "AI provider", d.ai.ready ? true : null, `<p class="small muted">${h(d.ai.detail || `${d.ai.provider} · ${d.ai.model}`)}</p>`)}
        ${card("youtube", "YouTube", d.youtube.oauth_client && d.youtube.channels.length ? true : d.youtube.oauth_client ? null : false, `<p class="small muted">OAuth client: ${d.youtube.oauth_client ? "configured" : "missing"} · API key: ${d.youtube.api_key ? "set" : "not set"} · channels: ${d.youtube.channels.map((c) => h(c.title) + " (" + h(c.status) + ")").join(", ") || "none"}</p>`)}</div>`;
      E.icons();
      $("#restartBtn").onclick = async () => {
        if (!(await E.confirm({ title: "Restart ELEX?", message: "Running jobs are stopped and can be retried afterwards. A new ELEX window opens and this page reconnects automatically.", confirmLabel: "Restart" }))) return;
        try { await E.post("/api/system/restart"); } catch (e) { return E.fail(e); }
        E.toast("Restarting… this page reconnects automatically", "info", 30000);
        const t0 = Date.now(); await new Promise((r) => setTimeout(r, 6000));
        const poll = setInterval(async () => { try { const r = await fetch("/api/settings/diagnostics"); if (r.ok) { clearInterval(poll); location.reload(); } } catch (e) {} if (Date.now() - t0 > 180000) clearInterval(poll); }, 2000);
      };
    }
    const initial = (location.hash || "#general").slice(1);
    show(tabs.find((b) => b.dataset.t === initial) ? initial : "general");
  };
})();
