/* ELEX studio pages: dashboard, new project, shorts creator, editor, enhancement, SEO, library, jobs. */
(function () {
  "use strict";
  const E = window.ELEX, h = E.h, $ = E.$, $$ = E.$$, fmt = E.fmt;
  let PRESETS = null;
  const presets = async () => (PRESETS = PRESETS || (await E.get("/api/editor/presets")));

  // ================================================================ DASHBOARD
  E.pages.dashboard = async function () {
    const hr = new Date().getHours();
    $("#greet").textContent = (hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening") + " 👋";
    let d;
    try { d = await E.get("/api/dashboard/summary"); } catch (e) { return E.fail(e); }
    const s = d.stats;
    const na = (v, f = fmt.num) => (v == null ? `<div class="value na">—</div>` : `<div class="value">${f(v)}</div>`);
    const card = (icon, label, val, sub = "") => `<div class="card stat hover"><div class="label"><i data-lucide="${icon}"></i>${label}</div>${val}<div class="sub">${sub}</div></div>`;
    const ytSub = d.channel ? "" : "Connect a channel";
    $("#stats").innerHTML = [
      card("folder", "Total Projects", na(s.total_projects)), card("film", "Videos Imported", na(s.videos_imported)),
      card("scissors", "Shorts Generated", na(s.shorts_generated)), card("eye", "Ready for Review", na(s.ready_for_review), `${s.candidates} suggestions pending`),
      card("upload-cloud", "Videos Uploaded", na(s.videos_uploaded)), card("calendar-clock", "Scheduled Uploads", na(s.scheduled_uploads)),
      card("loader", "Processing", na(s.processing)), card("alert-triangle", "Failures (7 days)", na(s.failures)),
      card("youtube", "Connected Channels", na(s.channels)), card("bar-chart-2", "Channel Views (lifetime)", na(s.total_views), ytSub),
      card("users", "Subscriber Change", s.subscriber_change == null ? na(null) : `<div class="value">${s.subscriber_change > 0 ? "+" : ""}${fmt.num(s.subscriber_change)}</div>`,
        s.subscriber_change == null ? (d.channel ? "Open Analytics to sync" : ytSub) : "Last synced analytics period"),
      card("heart", "Avg Engagement Rate", s.engagement_rate == null ? na(null) : `<div class="value">${s.engagement_rate}%</div>`, s.engagement_rate == null ? (d.channel ? "Open Analytics to sync" : ytSub) : "(likes + comments) / views"),
    ].join("");
    if (d.channel) {
      const c = d.channel;
      $("#channelStrip").innerHTML = `<div class="card row" style="padding:12px 16px"><img class="avatar" src="${h(c.thumbnail || "")}" alt=""><div class="grow"><b>${h(c.title)}</b> ${E.badge(c.status)}
        <div class="small muted">${c.hidden_subscribers ? "Subscriber count hidden" : fmt.num(c.subscriber_count) + " subscribers"} · ${fmt.num(c.video_count)} videos · synced ${fmt.ago(c.last_sync)}</div></div>
        <a class="btn btn-sm" href="${h(c.url)}" target="_blank" rel="noopener"><i data-lucide="external-link"></i>Open channel</a></div>`;
    } else {
      $("#channelStrip").innerHTML = E.notice("info", `No YouTube channel connected yet. <a href="/settings#youtube">Connect your channel</a> to upload, schedule and see analytics.`);
    }
    $("#projects").innerHTML = d.projects.length ? d.projects.map((p) => `<a class="card flat hover" href="/shorts?project=${p.id}" style="padding:10px;text-decoration:none;color:inherit">
        ${E.thumb(p.source && p.source.thumb_url, { dur: p.source && p.source.duration })}<div class="mt-s"><b class="ellipsis" style="display:block">${h(p.name)}</b>
        <div class="row between small muted"><span>${fmt.date(p.created_at)}</span>${E.badge(p.status)}</div>
        <div class="small faint">${p.clip_count} Shorts · ${p.candidate_count} suggestions</div></div></a>`).join("")
      : `<div style="grid-column:1/-1">${E.empty("folder-plus", "No projects yet", "Import your first long video to get started.", '<a class="btn btn-primary" href="/new"><i data-lucide="upload"></i>Import video</a>')}</div>`;
    renderJobs(d.jobs, d.recent_jobs);
    $("#actions").innerHTML = d.actions.length ? d.actions.map((a) => `<a class="list-item" href="${h(a.link)}" style="text-decoration:none;color:inherit"><div class="ic"><i data-lucide="${a.priority === "high" ? "alert-circle" : "arrow-right-circle"}"></i></div><div class="grow"><b>${h(a.title)}</b><div class="small muted">${h(a.detail)}</div></div></a>`).join("") : `<p class="muted small">You're all caught up.</p>`;
    try {
      const n = await E.get("/api/notifications");
      $("#notifs").innerHTML = n.length ? n.slice(0, 6).map((x) => `<div class="list-item"><div class="ic"><i data-lucide="${{ success: "check", error: "x-octagon", warning: "alert-triangle" }[x.level] || "bell"}"></i></div><div class="grow small">${h(x.message)}<div class="faint">${fmt.ago(x.created_at)}</div></div></div>`).join("") : `<p class="muted small">No notifications yet.</p>`;
    } catch (e) {}
    E.icons();
    drawPerf(d);
    $$("#perfRange button").forEach((b) => (b.onclick = async () => {
      $$("#perfRange button").forEach((x) => x.classList.toggle("on", x === b));
      if (!d.channel) return;
      $("#perfMeta").innerHTML = '<span class="ai-working">Loading YouTube Analytics…</span>';
      try { const ov = await E.get(`/api/analytics/overview?days=${b.dataset.d}`); drawPerf({ channel: d.channel, stats: { performance: ov.daily.available ? ov.daily.rows : null, performance_meta: { fetched_at: ov.meta.fetched_at, source: ov.meta.source } } }, ov.daily.reason); }
      catch (e) { $("#perfMeta").textContent = e.message; }
    }));
    if (d.jobs.some((j) => ["queued", "processing", "validating"].includes(j.status))) d.jobs.forEach((j) => E.watchJob(j.id, () => refreshJobs()));
  };
  const refreshJobs = E.debounce(async () => { try { const d = await E.get("/api/dashboard/summary"); renderJobs(d.jobs, d.recent_jobs); } catch (e) {} }, 800);
  function renderJobs(active, recent) {
    const all = active.concat(recent.filter((r) => !active.find((a) => a.id === r.id))).slice(0, 7);
    $("#jobs").innerHTML = all.length ? all.map((j) => `<div class="card flat" style="padding:10px 12px">${E.jobCard(j)}</div>`).join("") : `<p class="muted small">No processing activity.</p>`;
  }
  function drawPerf(d, reason) {
    const rows = d.stats.performance;
    if (!d.channel) { $("#perfBody").innerHTML = E.empty("youtube", "Connect your channel", "Views, likes, comments and subscriber change appear here from YouTube Analytics.", '<a class="btn btn-primary" href="/settings#youtube">Connect YouTube</a>'); E.icons(); return; }
    if (!rows || !rows.length) { $("#perfBody").innerHTML = E.empty("bar-chart-3", "No analytics synced yet", reason || "Pick a period above or open YouTube Analytics to fetch data.", '<a class="btn" href="/analytics">Open Analytics</a>'); E.icons(); return; }
    $("#perfBody").innerHTML = '<div class="chart-box"><canvas id="perfChart"></canvas></div>';
    const cv = $("#perfChart"), c = E.chartColors();
    E.chart(cv, { type: "line", data: { labels: rows.map((r) => r.day), datasets: [
      { label: "Views", data: rows.map((r) => r.views), borderColor: c.accent, backgroundColor: E.gradientFill(cv.getContext("2d"), "#8B5CF6"), fill: true, tension: .35, pointRadius: 0, yAxisID: "y" },
      { label: "Likes", data: rows.map((r) => r.likes), borderColor: c.cyan, tension: .35, pointRadius: 0, yAxisID: "y1" },
      { label: "Comments", data: rows.map((r) => r.comments), borderColor: c.amber, tension: .35, pointRadius: 0, yAxisID: "y1" },
      { label: "Net subscribers", data: rows.map((r) => (r.subscribersGained || 0) - (r.subscribersLost || 0)), borderColor: c.green, tension: .35, pointRadius: 0, yAxisID: "y1" }] },
      options: { scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } }, y: { beginAtZero: true }, y1: { beginAtZero: true, position: "right", grid: { display: false } } } } });
    const m = d.stats.performance_meta; $("#perfMeta").textContent = m ? `${m.source} · fetched ${fmt.ago(m.fetched_at)} · YouTube data is typically delayed 1–3 days` : "";
  }

  // ================================================================ NEW PROJECT
  E.pages.new = async function () {
    let file = null, mode = "file", link = null;
    const P = await presets().catch(() => null);
    const S = await E.get("/api/settings").then((r) => r.settings).catch(() => ({}));
    if (P) {
      $("#autoPreset").innerHTML = P.edit_presets.map((p) => `<option value="${p.key}" ${p.key === S.default_edit_preset ? "selected" : ""}>${h(p.label)}</option>`).join("");
      $("#autoCaption").innerHTML = P.caption_styles.map((p) => `<option value="${p.key}" ${p.key === S.default_caption_style ? "selected" : ""}>${h(p.label)}</option>`).join("");
    }
    if (S.default_clip_count) $("#autoCount").value = S.default_clip_count;
    if (S.default_clip_duration) $("#autoLen").value = S.default_clip_duration;
    try { const wf = await E.get("/api/workflows"); if (wf.presets.length) $("#after").insertAdjacentHTML("beforeend", `<optgroup label="Saved workflows (can publish/schedule)">${wf.presets.map((p) => `<option value="workflow:${p.id}">Run workflow: ${h(p.name)}${p.publish_authorized ? ` → ${h(p.channel_title || "")}` : ""}</option>`).join("")}</optgroup>`); } catch (e) {}
    const afterHelp = { auto: "ELEX analyzes speech, scenes and faces, renders the strongest moments as 9:16 Shorts with captions in your chosen style, writes titles/descriptions/tags and saves them as drafts in Upload & Publish. Nothing is published automatically.",
      analyze: "ELEX analyzes the video and suggests clips in AI Shorts Creator; you choose which to render.", none: "The video is imported and you continue manually." };
    const syncAfter = () => { const a = $("#after").value, auto = a === "auto", wf = a.startsWith("workflow:");
      ["#presetField", "#capField", "#qualField"].forEach((id) => $(id).classList.toggle("hidden", !auto));
      ["#countField", "#lenField"].forEach((id) => $(id).classList.toggle("hidden", !(auto || a === "analyze")));
      $("#afterHelp").textContent = wf ? "Runs your saved workflow with its own style, approval and publishing rules." : afterHelp[a]; };
    $("#after").onchange = syncAfter; syncAfter();
    const check = () => ($("#startImport").disabled = !($("#rights").checked && (mode === "file" ? file : link)));
    $$("#srcTabs button").forEach((b) => (b.onclick = () => { mode = b.dataset.t; $$("#srcTabs button").forEach((x) => x.classList.toggle("on", x === b));
      $("#fileTab").classList.toggle("hidden", mode !== "file"); $("#linkTab").classList.toggle("hidden", mode !== "link"); $("#qualityField").classList.toggle("hidden", mode !== "link"); check(); }));
    $("#qualityField").classList.add("hidden");
    // ---- file
    const drop = $("#drop"), input = $("#file");
    const setFile = (f) => { file = f; $("#fileInfo").textContent = f ? `${f.name} · ${fmt.bytes(f.size)}` : "No file selected"; if (f && !$("#pname").value) $("#pname").value = f.name.replace(/\.[^.]+$/, ""); check(); };
    drop.onclick = () => input.click();
    input.onchange = () => setFile(input.files[0]);
    ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => e.dataTransfer.files[0] && setFile(e.dataTransfer.files[0]));
    $("#rights").onchange = check;
    // ---- link
    const inspectLink = () => E.busy($("#checkLink"), async () => {
      const url = $("#ytUrl").value.trim(); if (!url) throw new Error("Paste a YouTube link first.");
      link = null; check();
      $("#linkInfo").innerHTML = `<div class="ai-working">Reading video details from YouTube…</div>`;
      let v; try { v = await E.post("/api/imports/url/inspect", { url }); } catch (e) { $("#linkInfo").innerHTML = E.notice("danger", h(e.message)); E.icons(); throw e; }
      link = { url: v.webpage_url, info: v };
      // 1080p is the default: Shorts render at 1080x1920, and 4K/8K files are many times slower to download, analyze and render.
      const qs = [[4320, "8K (4320p)"], [2160, "4K (2160p)"], [1440, "2K (1440p)"], [720, "720p"]].filter(([q]) => !v.max_height || q < v.max_height);
      const estFor = (q) => (v.estimated_bytes && v.max_height ? Math.round(v.estimated_bytes * Math.pow(q / v.max_height, 1.6)) : null);
      const recOpt = (!v.max_height || v.max_height > 1080) ? `<option value="" selected>1080p — recommended for Shorts (fastest)${estFor(1080) ? " · ~" + fmt.bytes(estFor(1080)) : ""}</option>` : "";
      $("#quality").innerHTML = recOpt + `<option value="original"${recOpt ? "" : " selected"}>Original — ${h(v.download_label || v.quality_label)}${v.estimated_bytes ? " · ~" + fmt.bytes(v.estimated_bytes) : ""}${recOpt ? " (slower)" : ""}</option>` + qs.map(([q, l]) => `<option value="${q}">${l}${estFor(q) ? " · ~" + fmt.bytes(estFor(q)) : ""}</option>`).join("");
      if (!$("#pname").value) $("#pname").placeholder = v.title || "Video title";
      const rights = v.owned_channel ? E.notice("success", `This video is from your connected channel <b>${h(v.owned_channel)}</b>.`)
        : v.creative_commons ? E.notice("success", `Licensed <b>${h(v.license)}</b> — reuse is allowed with attribution to ${h(v.channel)}.`)
        : E.notice("warn", `Standard YouTube licence from <b>${h(v.channel)}</b>. Only import it if this is your video or you have the owner's permission.`);
      $("#linkInfo").innerHTML = `<div class="card flat" style="padding:12px"><div class="row nowrap" style="align-items:flex-start"><img src="${h(v.thumbnail || "")}" alt="" style="width:200px;border-radius:10px;flex:none">
          <div class="grow"><b class="clamp2">${h(v.title)}</b><div class="small muted mt-s">${h(v.channel || "")} · ${fmt.dur(v.duration)}${v.view_count != null ? " · " + fmt.num(v.view_count) + " views" : ""}</div>
          <div class="row mt-s"><span class="badge b-accent">Max quality: ${h(v.quality_label)}</span>${v.hdr ? '<span class="badge b-info" title="ELEX downloads the SDR stream at the same resolution so colours stay correct in Shorts">HDR source</span>' : ""}${v.estimated_bytes ? `<span class="badge plain">~${fmt.bytes(v.estimated_bytes)}</span>` : ""}</div>
          <div class="small faint mt-s">Available: ${v.heights.slice(0, 8).map((x) => x + "p").join(", ")}</div></div></div>
        <div class="mt-s">${rights}</div>
        ${v.is_live || ["is_live", "is_upcoming"].includes(v.live_status) ? `<div class="mt-s">${E.notice("danger", "This is a live stream or upcoming premiere — import it after it ends.")}</div>` : ""}
        ${v.already_imported ? `<div class="mt-s">${E.notice("info", `Already imported as <a href="/shorts?project=${v.already_imported.project_id}">${h(v.already_imported.name)}</a>. Importing again creates a new project.`)}</div>` : ""}
        ${!v.disk_ok ? `<div class="mt-s">${E.notice("warn", `Low disk space: ${fmt.bytes(v.free_bytes)} free for a ~${fmt.bytes(v.estimated_bytes)} download plus processing.`)}</div>` : ""}</div>`;
      E.icons(); check();
    });
    $("#checkLink").onclick = () => inspectLink().catch(() => {});
    $("#ytUrl").onkeydown = (e) => { if (e.key === "Enter") inspectLink().catch(() => {}); };
    $("#ytUrl").oninput = () => { link = null; check(); };
    // ---- start
    const autoCfg = () => ({ clip_count: +$("#autoCount").value, clip_length: +$("#autoLen").value, edit_preset: $("#autoPreset").value, caption_style: $("#autoCaption").value, quality: $("#autoQuality").value });
    $("#startImport").onclick = async () => {
      const st = $("#uploadState"); st.classList.remove("hidden"); $("#startImport").disabled = true;
      let res;
      try {
        if (mode === "file") {
          const fd = new FormData(); fd.append("file", file); fd.append("name", $("#pname").value); fd.append("rights_confirmed", "1");
          fd.append("after", $("#after").value); fd.append("auto", JSON.stringify(autoCfg()));
          st.innerHTML = `<div class="small muted mb" id="upTxt">Uploading to ELEX…</div>${E.progress(0)}`;
          res = await E.upload("/api/imports", fd, (l, t) => { st.querySelector(".progress i").style.width = `${(100 * l) / t}%`; $("#upTxt").textContent = `Uploading to ELEX… ${fmt.bytes(l)} of ${fmt.bytes(t)}`; });
        } else {
          res = await E.post("/api/imports/url", { url: link.url, name: $("#pname").value, max_height: $("#quality").value || null, rights_confirmed: true, after: $("#after").value, auto: autoCfg() });
        }
      } catch (e) { st.innerHTML = E.notice("danger", h(e.message)); $("#startImport").disabled = false; E.icons(); return; }
      trackChain(res.job, res.project.id);
      loadProjects();
    };
    function trackChain(job, pid) {
      const st = $("#uploadState");
      const render = (j, extra = "") => (st.innerHTML = `<div class="card flat">${E.jobCard(j)}</div>${extra}`);
      render(job);
      E.watchJob(job.id, async (j) => {
        render(j);
        if (j.status === "completed") {
          showPreview(pid); loadProjects();
          const next = j.result && j.result.next_job;
          if (next) {
            E.toast("Video imported — automatic processing started", "success");
            const box = () => `<div class="card flat mt-s" id="nextJob"></div>`;
            render(j, box());
            E.watchJob(next, (n) => { const el = $("#nextJob"); if (el) el.innerHTML = E.jobCard(n) + (["completed", "waiting_approval"].includes(n.status)
              ? `<div class="row mt-s"><a class="btn btn-sm btn-primary" href="/shorts?project=${pid}"><i data-lucide="sparkles"></i>Open Shorts</a><a class="btn btn-sm" href="/publish"><i data-lucide="upload-cloud"></i>Upload & Publish</a></div>` : "");
              E.icons(); if (n.status === "completed") E.toast(n.message || "Automatic processing finished", "success"); });
          } else E.toast("Import complete", "success");
        }
        if (["failed", "cancelled"].includes(j.status)) { $("#startImport").disabled = false; loadProjects(); }
      });
    }
    loadProjects();
    if (E.qs("project")) showPreview(E.qs("project"));
    if (E.qs("url")) { $('#srcTabs button[data-t="link"]').click(); $("#ytUrl").value = E.qs("url"); inspectLink().catch(() => {}); }
  };
  async function showPreview(pid) {
    const p = await E.get(`/api/projects/${pid}`); const s = p.source; if (!s) return;
    $("#previewCard").classList.remove("hidden"); $("#previewBadge").innerHTML = E.badge(p.status);
    const warns = (p.sources[0] && s) ? [] : [];
    $("#preview").innerHTML = `<div class="grid g2"><div>${s.video_url ? `<video src="${h(s.video_url)}" controls preload="metadata" style="width:100%;border-radius:12px;background:#000" poster="${h(s.thumb_url || "")}"></video>` : E.thumb(s.thumb_url)}</div>
      <dl class="kv"><dt>Title</dt><dd>${h(p.name)}</dd><dt>File</dt><dd>${h(s.original_name)}</dd><dt>Duration</dt><dd>${fmt.dur(s.duration)}</dd>
      <dt>Resolution</dt><dd>${s.width}×${s.height}</dd><dt>Frame rate</dt><dd>${s.fps || "—"} fps</dd><dt>Aspect ratio</dt><dd>${s.width && s.height ? (s.width / s.height).toFixed(3) + " (" + (s.width > s.height ? "landscape" : "vertical") + ")" : "—"}</dd>
      <dt>Video codec</dt><dd>${h(s.vcodec || "—")}</dd><dt>Audio</dt><dd>${s.audio_tracks || 0} track(s) · ${h(s.acodec || "none")}</dd><dt>Container</dt><dd>${h(s.container || "—")}</dd>
      <dt>File size</dt><dd>${fmt.bytes(s.size)}</dd><dt>Source</dt><dd>${s.source_type === "youtube" ? `YouTube link · <a href="${h(s.original_url || "#")}" target="_blank" rel="noopener">open</a>` : "Local upload"} · rights confirmed</dd><dt>Preview proxy</dt><dd>${s.has_proxy ? "Ready" : "—"}</dd></dl></div>
      <div class="row end mt"><a class="btn btn-primary" href="/shorts?project=${p.id}"><i data-lucide="sparkles"></i>Find Shorts in this video</a></div>`;
    E.icons();
  }
  async function loadProjects() {
    const el = $("#projectList"); if (!el) return;
    const ps = await E.get("/api/projects?include_archived=1");
    el.innerHTML = ps.length ? ps.map((p) => `<div class="list-item"><div style="width:84px;flex:none">${E.thumb(p.source && p.source.thumb_url)}</div><div class="grow"><b class="ellipsis" style="display:block">${h(p.name)}</b>
      <div class="small muted">${fmt.dur(p.source && p.source.duration)} · ${fmt.date(p.created_at)} ${p.archived ? "· archived" : ""}</div>${E.badge(p.status)}</div>
      <div class="rel"><button class="btn btn-ghost btn-icon btn-sm" data-menu="${p.id}"><i data-lucide="more-vertical"></i></button></div></div>`).join("") : `<p class="muted small">No projects yet.</p>`;
    E.icons();
    el.querySelectorAll("[data-menu]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); projectMenu(b, ps.find((p) => p.id == b.dataset.menu)); }));
  }
  function projectMenu(btn, p) {
    $$(".dropdown.pm").forEach((d) => d.remove());
    const m = E.el(`<div class="dropdown pm"><a class="item" href="/shorts?project=${p.id}"><i data-lucide="sparkles"></i>Open in Shorts Creator</a><div class="item" data-a="preview"><i data-lucide="info"></i>Media info</div>
      <div class="item" data-a="rename"><i data-lucide="pencil"></i>Rename</div><div class="item" data-a="reprocess"><i data-lucide="refresh-cw"></i>Reprocess source</div>
      <div class="item" data-a="archive"><i data-lucide="archive"></i>${p.archived ? "Unarchive" : "Archive"}</div><div class="item danger" data-a="delete"><i data-lucide="trash-2"></i>Delete project…</div></div>`);
    btn.parentElement.appendChild(m); E.icons();
    const close = () => m.remove(); setTimeout(() => document.addEventListener("click", close, { once: true }), 0);
    m.querySelector('[data-a="preview"]').onclick = () => showPreview(p.id);
    m.querySelector('[data-a="rename"]').onclick = async () => { const n = await E.prompt({ title: "Rename project", label: "Name", value: p.name }); if (n) { await E.patch(`/api/projects/${p.id}`, { name: n }).catch(E.fail); loadProjects(); } };
    m.querySelector('[data-a="reprocess"]').onclick = async () => { try { const r = await E.post(`/api/projects/${p.id}/reprocess`); E.toast(`Reprocessing (job #${r.job.id})`, "info"); } catch (e) { E.fail(e); } };
    m.querySelector('[data-a="archive"]').onclick = async () => { await E.patch(`/api/projects/${p.id}`, { archived: !p.archived }).catch(E.fail); loadProjects(); };
    m.querySelector('[data-a="delete"]').onclick = () => deleteProject(p, loadProjects);
  }
  async function deleteProject(p, after) {
    const body = await E.confirm({ title: `Delete “${p.name}”?`, danger: true, confirmLabel: "Delete project", html: true,
      message: `<p class="muted">This permanently removes the project's database records, generated Shorts, previews, thumbnails, transcripts and analysis from this computer.</p>
        <label class="check mt"><input type="checkbox" id="delOrig"> Also delete the original imported video file</label>
        <p class="small faint mt-s">Videos already uploaded to YouTube are not affected. Upload history is kept.</p>` });
    if (!body) return;
    try { const r = await E.delete(`/api/projects/${p.id}?delete_original=${body.querySelector("#delOrig").checked ? 1 : 0}`); E.toast(`Project deleted (${r.files_removed} files removed${r.originals_kept.length ? "; original kept" : ""})`, "success"); after && after(); } catch (e) { E.fail(e); }
  }
  E.deleteProject = deleteProject;

  // ================================================================ SHORTS CREATOR
  E.pages.shorts = async function () {
    const P = await presets();
    let projects = await E.get("/api/projects");
    const sel = $("#projectSel");
    if (!projects.length) { $("#noProject").classList.remove("hidden"); $("#noProject").innerHTML = `<div class="card">${E.empty("folder-plus", "No projects yet", "Import a long video first.", '<a class="btn btn-primary" href="/new">Import video</a>')}</div>`; E.icons(); sel.classList.add("hidden"); return; }
    sel.innerHTML = projects.map((p) => `<option value="${p.id}">${h(p.name)}</option>`).join("");
    const pre = E.qs("project"); if (pre && projects.find((p) => p.id == pre)) sel.value = pre;
    const S = await E.get("/api/settings").then((r) => r.settings).catch(() => ({}));
    const defFraming = S.default_reframe || "blur";
    $("#bulkFraming").innerHTML = (P.framings || []).map((f) => `<option value="${f.key}" ${f.key === defFraming ? "selected" : ""}>${h(f.label)}</option>`).join("");
    $("#bulkPreset").innerHTML = P.edit_presets.map((p) => `<option value="${p.key}">${h(p.label)}</option>`).join("");
    $("#bulkCaption").innerHTML = P.caption_styles.map((p) => `<option value="${p.key}">${h(p.label)}</option>`).join("");
    let dur = 45;
    $("#durChips").innerHTML = [15, 30, 45, 60, 90, 180].map((d) => `<span class="chip click ${d === dur ? "on" : ""}" data-d="${d}">${d}s</span>`).join("");
    $$("#durChips .chip").forEach((c) => (c.onclick = () => { dur = +c.dataset.d; $("#durCustom").value = ""; $$("#durChips .chip").forEach((x) => x.classList.toggle("on", x === c)); }));
    let state = { project: null, clips: [], selected: new Set() };
    async function load() {
      const pid = sel.value; history.replaceState(null, "", `/shorts?project=${pid}`);
      const p = await E.get(`/api/projects/${pid}`); state.project = p;
      $("#shortsMain").classList.remove("hidden");
      const s = p.source;
      $("#srcThumb").innerHTML = E.thumb(s && s.thumb_url, { dur: s && s.duration });
      $("#srcInfo").innerHTML = s ? `<h2>${h(p.name)}</h2><div class="small muted mt-s">${s.width}×${s.height} · ${s.fps} fps · ${fmt.bytes(s.size)}</div>
        <div class="row mt-s">${E.badge(p.status, "Import: " + p.status)}${E.badge(s.transcript_status === "ready" ? "ready" : s.transcript_status === "failed" ? "failed" : "draft", "Transcript: " + s.transcript_status)}${E.badge(s.analysis_status === "ready" ? "ready" : s.analysis_status === "processing" ? "processing" : s.analysis_status === "failed" ? "failed" : "draft", "Analysis: " + s.analysis_status)}</div>
        <div class="row mt"><a class="btn btn-sm" href="/new?project=${p.id}"><i data-lucide="info"></i>Media info</a></div>` : "";
      const running = (p.jobs || []).find((j) => j.type === "analyze" && ["queued", "processing"].includes(j.status));
      if (running) trackAnalyze(running);
      await Promise.all([loadClips(), loadInsights(s), loadTranscript(s)]);
      E.icons();
    }
    function trackAnalyze(job) {
      $("#analyzeBtn").disabled = true; $("#analyzeJob").innerHTML = `<div class="card flat">${E.jobCard(job)}<div class="ai-working mt-s">AI is analyzing speech, scenes and audio…</div></div>`;
      E.watchJob(job.id, (j) => {
        $("#analyzeJob").innerHTML = `<div class="card flat">${E.jobCard(j)}${["queued", "processing"].includes(j.status) ? '<div class="ai-working mt-s">AI is analyzing speech, scenes and audio…</div>' : ""}</div>`;
        if (["completed", "failed", "cancelled"].includes(j.status)) { $("#analyzeBtn").disabled = false; if (j.status === "completed") { E.toast(j.message, "success"); load(); } }
      });
    }
    $("#analyzeBtn").onclick = () => E.busy($("#analyzeBtn"), async () => {
      const r = await E.post("/api/analysis", { source_id: state.project.source.id, clip_duration: +($("#durCustom").value || dur), clip_count: +$("#count").value, language: $("#lang").value, retranscribe: $("#retx").checked });
      trackAnalyze(r.job);
    });
    async function loadClips() {
      const clips = await E.get(`/api/shorts?project_id=${state.project.id}`); state.clips = clips;
      const box = $("#cands");
      if (!clips.length) { box.innerHTML = `<div style="grid-column:1/-1">${E.empty("scan-search", "No candidates yet", "Run “Analyze video” to find the strongest moments.")}</div>`; E.icons(); return; }
      box.innerHTML = clips.map(clipCard).join(""); E.icons();
      box.querySelectorAll("[data-sel]").forEach((cb) => (cb.onchange = () => { cb.checked ? state.selected.add(+cb.dataset.sel) : state.selected.delete(+cb.dataset.sel); cb.closest(".clip-card").classList.toggle("selected", cb.checked); }));
      box.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => clipAction(b.dataset.act, clips.find((c) => c.id == b.dataset.id))));
      box.querySelectorAll("[data-more]").forEach((b) => (b.onclick = () => { const t = b.previousElementSibling; t.classList.toggle("clamp3"); b.textContent = t.classList.contains("clamp3") ? "Show more" : "Show less"; }));
      clips.filter((c) => c.active_job).forEach((c) => E.watchJob(c.active_job.id, (j) => { updateCardJob(c.id, j); if (j.status === "completed" || j.status === "failed") loadClips(); }));
    }
    function updateCardJob(cid, j) { const el = $(`#cj-${cid}`); if (el) el.innerHTML = E.jobCard(j); }
    function clipCard(c) {
      const sb = c.score_breakdown || {};
      const labels = { hook: "Opening hook", clarity: "Speech continuity", audio_energy: "Audio energy", visual_interest: "Visual interest", completeness: "Completeness", relevance: "Topic relevance", originality: "Low repetition" };
      return `<div class="card clip-card hover rel ${state.selected.has(c.id) ? "selected" : ""}" style="padding:12px">
        <input type="checkbox" class="sel" data-sel="${c.id}" ${state.selected.has(c.id) ? "checked" : ""}>
        ${E.thumb(c.thumb_url, { dur: c.duration, tl: `<span style="margin-left:24px"></span>${E.badge(c.status)}` })}
        <div class="body"><div class="row nowrap" style="align-items:flex-start">${E.scoreRing(c.score, "Heuristic quality estimate")}<div class="grow"><b class="clamp2">${h(c.title)}</b>
          <div class="small muted mono mt-s">${fmt.durMs(c.start)} → ${fmt.durMs(c.end)} · ${c.duration.toFixed(1)}s</div></div></div>
          ${c.hook ? `<div class="notice mt-s" style="padding:8px 10px"><i data-lucide="quote"></i><div class="small"><b>Hook:</b> ${h(c.hook)}</div></div>` : ""}
          ${c.transcript_text ? `<p class="small muted mt-s clamp3">${h(c.transcript_text)}</p><button class="btn btn-ghost btn-sm" data-more style="padding:2px 0">Show more</button>` : ""}
          <details class="mt-s"><summary class="small" style="cursor:pointer;color:var(--accent-text)">Why this clip?</summary><p class="small muted mt-s">${h(c.explanation || "")}</p>
            <div class="bars mt-s">${Object.entries(sb).map(([k, v]) => `<div class="bar-row"><span>${labels[k] || k}</span>${E.progress(v)}<span class="num">${v}</span></div>`).join("")}</div></details>
          <div id="cj-${c.id}" class="mt-s">${c.active_job ? E.jobCard(c.active_job) : c.error && c.status === "failed" ? `<div class="small" style="color:var(--danger)">${h(c.error)}</div>` : ""}</div>
          <div class="row mt">
            <button class="btn btn-sm" data-act="preview" data-id="${c.id}"><i data-lucide="play"></i>Preview</button>
            <a class="btn btn-sm" href="/editor/${c.id}"><i data-lucide="pencil"></i>Edit</a>
            ${c.video_url ? `<button class="btn btn-sm btn-success" data-act="watch" data-id="${c.id}"><i data-lucide="smartphone"></i>Watch Short</button>` : ""}
            <button class="btn btn-sm btn-primary" data-act="generate" data-id="${c.id}"><i data-lucide="wand-2"></i>${c.status === "ready" ? "Re-render" : "Generate"}</button>
          </div></div></div>`;
    }
    async function clipAction(act, c) {
      if (act === "preview") {
        const m = E.modal({ title: `Source preview · ${fmt.durMs(c.start)}–${fmt.durMs(c.end)}`, size: "wide", body: `<video id="pv" src="${h(c.source_video_url)}#t=${c.start},${c.end}" controls autoplay style="width:100%;border-radius:12px;background:#000"></video><p class="small faint mt-s">Original framing; rendering converts it to 9:16 with your editing preset.</p>` });
        const v = m.body.querySelector("#pv"); v.addEventListener("timeupdate", () => { if (v.currentTime >= c.end) v.pause(); });
      } else if (act === "watch") {
        E.modal({ title: c.title, body: `<div class="vframe" style="max-height:72vh;margin:auto"><video src="${h(c.video_url)}" controls autoplay style="object-fit:contain"></video></div><div class="row mt"><a class="btn btn-sm" href="${h(c.download_url)}"><i data-lucide="download"></i>Download</a><a class="btn btn-sm" href="/seo?clip=${c.id}"><i data-lucide="search-check"></i>Metadata</a><a class="btn btn-sm btn-primary" href="/publish?clip=${c.id}"><i data-lucide="upload-cloud"></i>Publish</a></div>` });
      } else if (act === "generate") {
        try { const r = await E.post("/api/shorts/generate", { clip_ids: [c.id] }); E.toast("Render started", "info"); updateCardJob(c.id, r.jobs[0]); E.watchJob(r.jobs[0].id, (j) => { updateCardJob(c.id, j); if (["completed", "failed"].includes(j.status)) loadClips(); }); } catch (e) { E.fail(e); }
      }
    }
    $("#selAll").onchange = (e) => { state.selected = new Set(e.target.checked ? state.clips.map((c) => c.id) : []); loadClips(); };
    $("#genSel").onclick = () => E.busy($("#genSel"), async () => {
      const ids = [...state.selected]; if (!ids.length) return E.toast("Select one or more clips first.", "warning");
      const r = await E.post("/api/shorts/generate", { clip_ids: ids, reframe: $("#bulkFraming").value || undefined, preset: $("#bulkPreset").value, caption_style: $("#bulkCaption").value, quality: $("#bulkQuality").value });
      E.toast(`${r.jobs.length} render job(s) started — ${$("#bulkPreset").selectedOptions[0].text}`, "success"); state.selected.clear(); loadClips();
    });
    $("#manualBtn").onclick = () => {
      const s = state.project.source;
      E.modal({ title: "Create a custom clip", body: `<div class="grid g2"><label class="field">Start (seconds)<input type="number" id="ms" min="0" step="0.1" value="0"></label><label class="field">End (seconds)<input type="number" id="me" min="1" step="0.1" value="${Math.min(45, s.duration).toFixed(1)}"></label></div><label class="field mt">Title<input type="text" id="mt"></label><p class="small faint mt-s">Video length: ${fmt.dur(s.duration)}. Max 180 s.</p>`,
        actions: [{ label: "Cancel" }, { label: "Create clip", kind: "btn-primary", onClick: async ({ body }) => { await E.post("/api/shorts/manual", { source_id: s.id, start: +body.querySelector("#ms").value, end: +body.querySelector("#me").value, title: body.querySelector("#mt").value }); E.toast("Clip created", "success"); loadClips(); } }] });
    };
    async function loadInsights(s) {
      const el = $("#insights"); if (!s) return;
      const a = await E.get(`/api/analysis/source/${s.id}`);
      if (!a.available) { el.innerHTML = `<p class="muted small">Insights appear after analysis.</p>`; return; }
      const ai = a.ai || {};
      el.innerHTML = `<div class="grid g2" style="gap:10px">
          <div class="card flat" style="padding:10px"><div class="small muted">Scene changes</div><b>${a.scenes.length}</b></div>
          <div class="card flat" style="padding:10px"><div class="small muted">Speech ratio</div><b>${a.speech_ratio == null ? "—" : Math.round(a.speech_ratio * 100) + "%"}</b></div>
          <div class="card flat" style="padding:10px"><div class="small muted">Faces on screen</div><b>${a.face_ratio == null ? (a.faces_available ? "—" : "N/A") : Math.round(a.face_ratio * 100) + "%"}</b></div>
          <div class="card flat" style="padding:10px"><div class="small muted">Clipped audio</div><b>${a.clipping_windows ? a.clipping_windows + " spots" : "None"}</b></div></div>
        <div class="mt"><div class="small muted">Loudness over time</div><div class="chart-box sm" style="height:90px"><canvas id="loudChart"></canvas></div></div>
        ${ai.summary || a.summary ? `<div class="mt"><div class="row between"><b class="small">Summary</b><span class="tag-est">${ai.summary ? "AI" : h(a.summary_method || "")}</span></div><p class="small muted mt-s">${h(ai.summary || a.summary)}</p></div>` : ""}
        ${(ai.topics || a.topics || []).length ? `<div class="mt"><b class="small">Main topics</b><div class="row mt-s">${(ai.topics || a.topics).map((t) => `<span class="chip">${h(t)}</span>`).join("")}</div></div>` : ""}
        ${a.keywords.length ? `<div class="mt"><b class="small">Keywords</b><div class="row mt-s">${a.keywords.slice(0, 14).map((t) => `<span class="chip">${h(t)}</span>`).join("")}</div></div>` : ""}
        ${(ai.entities || []).length ? `<div class="mt"><b class="small">Named entities</b><div class="row mt-s">${ai.entities.map((t) => `<span class="chip">${h(t)}</span>`).join("")}</div></div>` : ""}
        ${ai.structure ? `<div class="mt"><b class="small">Story structure</b><p class="small muted mt-s">${h(ai.structure)}</p></div>` : ""}
        ${a.hooks.length ? `<div class="mt"><b class="small">Potential hooks</b><div class="list">${a.hooks.slice(0, 5).map((x) => `<div class="list-item small"><span class="mono faint">${fmt.dur(x.time)}</span><span class="grow">${h(x.text)}</span></div>`).join("")}</div></div>` : ""}
        ${a.topic_changes.length ? `<div class="mt small muted">Topic shifts near ${a.topic_changes.slice(0, 6).map((t) => fmt.dur(t.time)).join(", ")}</div>` : ""}
        ${!a.transcript_available ? `<div class="mt">${E.notice("warn", 'No transcript — clips were chosen from audio, scene and motion signals. Install <b>faster-whisper</b> or add an OpenAI key in <a href="/settings#ai">Settings</a> for speech-aware clips and captions.')}</div>` : ""}`;
      E.icons();
      const cv = $("#loudChart"); if (cv && a.loudness.length) E.chart(cv, { type: "line", data: { labels: a.loudness.map((_, i) => fmt.dur(i * a.loudness_step)), datasets: [{ data: a.loudness.map((v) => Math.max(-60, v)), borderColor: "#22D3EE", borderWidth: 1, pointRadius: 0, fill: true, backgroundColor: "rgba(34,211,238,.12)" }] }, options: { plugins: { legend: { display: false }, tooltip: { enabled: false } }, scales: { x: { display: false }, y: { display: false, min: -60 } } } });
    }
    async function loadTranscript(s, q = "") {
      const el = $("#transcript"); if (!s) return;
      const t = await E.get(`/api/sources/${s.id}/transcript${q ? "?q=" + encodeURIComponent(q) : ""}`);
      if (!t.available) { el.innerHTML = `<p class="muted small">${s.transcript_status === "failed" ? "Transcription failed — see the analysis job log." : "No transcript yet."}</p>`; $("#txMeta").textContent = ""; return; }
      $("#txMeta").textContent = `${t.provider} · ${t.language || "?"}`;
      el.innerHTML = t.segments.map((x) => `<div class="list-item small" style="align-items:flex-start"><span class="mono faint" style="width:52px;flex:none">${fmt.dur(x.start)}</span><span class="grow" contenteditable="true" data-i="${x.i}" spellcheck="false">${h(x.text)}</span></div>`).join("") || `<p class="muted small">No matches.</p>`;
      el.querySelectorAll("[contenteditable]").forEach((sp) => { const orig = sp.textContent; sp.onblur = async () => { if (sp.textContent.trim() !== orig.trim()) { try { await E.put(`/api/sources/${s.id}/transcript`, { segments: [{ i: +sp.dataset.i, text: sp.textContent.trim() }] }); E.toast("Transcript corrected", "success", 2000); } catch (e) { E.fail(e); } } }; });
    }
    $("#txSearch").oninput = E.debounce(() => loadTranscript(state.project.source, $("#txSearch").value), 300);
    sel.onchange = () => { state.selected.clear(); load(); };
    load();
  };

  // ================================================================ EDITOR
  E.pages.editor = async function (ctx) {
    const root = $("#editorRoot");
    if (!ctx.clip_id) {
      const clips = await E.get("/api/shorts");
      root.innerHTML = `<div class="page-head"><div><h1>AI Master Editing Studio</h1><p>Pick a clip to open it in the editor.</p></div></div>
        <div class="grid g-auto-sm">${clips.length ? clips.map((c) => `<a class="card hover" href="/editor/${c.id}" style="padding:10px;color:inherit;text-decoration:none">${E.thumb(c.thumb_url, { dur: c.duration })}<b class="clamp2 mt-s">${h(c.title)}</b><div class="row between small muted mt-s"><span>${h(c.project_name)}</span>${E.badge(c.status)}</div></a>`).join("") : `<div style="grid-column:1/-1">${E.empty("clapperboard", "Nothing to edit yet", "Analyze a video in AI Shorts Creator to get clips.", '<a class="btn btn-primary" href="/shorts">Open Shorts Creator</a>')}</div>`}</div>`;
      E.icons(); return;
    }
    const P = await presets();
    let D; try { D = await E.get(`/api/editor/clips/${ctx.clip_id}`); } catch (e) { root.innerHTML = E.notice("danger", h(e.message)); E.icons(); return; }
    let spec = JSON.parse(JSON.stringify(D.spec)), title = D.clip.title, hook = D.clip.hook || "";
    const undo = [], redo = []; let dirty = false;
    const src = D.source, [w0, w1] = D.window;
    const snapshot = () => JSON.stringify({ spec, title, hook });
    const commit = () => { undo.push(lastSnap); if (undo.length > 80) undo.shift(); redo.length = 0; lastSnap = snapshot(); dirty = true; updateDirty(); };
    let lastSnap = snapshot();

    root.innerHTML = `<div class="page-head"><div><h1 class="row"><input type="text" id="titleIn" value="${h(title)}" style="font-size:20px;font-weight:650;font-family:var(--font-display);background:transparent;border-color:transparent;padding:4px 6px;min-width:420px"></h1>
        <p>${h(D.clip.project_name)} · source ${fmt.dur(src.duration)} · ${src.width}×${src.height} ${D.has_transcript ? "" : "· <b>no transcript</b> (captions unavailable)"}</p></div>
      <div class="row"><span id="dirty" class="small faint"></span><button class="btn btn-icon" id="undoBtn" title="Undo (Ctrl+Z)"><i data-lucide="undo-2"></i></button><button class="btn btn-icon" id="redoBtn" title="Redo (Ctrl+Y)"><i data-lucide="redo-2"></i></button>
        <button class="btn" id="saveBtn"><i data-lucide="save"></i>Save</button><button class="btn" id="prevBtn"><i data-lucide="eye"></i>Render preview</button><button class="btn btn-primary" id="renderBtn"><i data-lucide="wand-2"></i>Render final</button></div></div>
      <div class="editor">
        <div class="card panel"><div class="tabs" id="lt"><button data-t="presets" class="on">Style</button><button data-t="captions">Captions</button><button data-t="effects">Effects</button><button data-t="audio">Audio</button><button data-t="hook">Hook</button></div><div class="scroll" id="left"></div></div>
        <div class="center"><div class="vframe" id="frame"><video id="bgv" muted playsinline style="object-fit:cover;filter:blur(18px) brightness(.8);transform:scale(1.15)" class="hidden"></video><video id="v" playsinline preload="auto" src="${h(src.video_url)}"></video>
            <div class="hook-preview hidden" id="hookPrev"></div><div class="cap-preview lower" id="capPrev"></div><div class="safe-zones hidden" id="safe"></div></div>
          <div class="row"><button class="btn btn-icon" id="playBtn"><i data-lucide="play"></i></button><span class="mono" id="tc">0:00.0</span><label class="check small"><input type="checkbox" id="loop" checked> Loop clip</label><label class="check small"><input type="checkbox" id="safeT"> Safe zones</label></div>
          <p class="small faint" style="max-width:420px;text-align:center">Live preview approximates framing and captions. Use <b>Render preview</b> for the exact output.</p></div>
        <div class="card panel"><div class="tabs" id="rt"><button data-t="props" class="on">Properties</button><button data-t="ai">AI</button><button data-t="export">Export</button></div><div class="scroll" id="right"></div></div>
        <div class="card timeline-card"><div class="card-head"><h3><i data-lucide="gantt-chart"></i>Timeline</h3><div class="row small muted"><span><span class="kbd">Space</span> play</span><span><span class="kbd">I</span>/<span class="kbd">O</span> set in/out</span><span><span class="kbd">S</span> split</span><span><span class="kbd">←</span><span class="kbd">→</span> nudge</span><span><span class="kbd">Ctrl+S</span> save</span>
          <label class="row" style="gap:6px">Zoom<input type="range" id="tlZoom" min="1" max="6" step="0.5" value="1" style="width:110px"></label><button class="btn btn-sm" id="splitBtn"><i data-lucide="split"></i>Split at playhead</button></div></div>
          <div class="timeline" id="tl"><div class="tl-inner" id="tli"></div></div>
          <div class="row small muted mt-s"><span>In <b class="mono" id="inT"></b></span><span>Out <b class="mono" id="outT"></b></span><span>Length <b class="mono" id="lenT"></b></span><span id="outLen"></span><span class="grow"></span><span>Hatched = silence · cyan lines = scene changes</span></div></div>
      </div>`;
    E.icons();
    const v = $("#v"), bgv = $("#bgv");
    v.addEventListener("loadedmetadata", () => { v.currentTime = spec.start; });
    // ---------------- left panel
    const tabs = (sel, fn) => $$(sel + " button").forEach((b) => (b.onclick = () => { $$(sel + " button").forEach((x) => x.classList.toggle("on", x === b)); fn(b.dataset.t); }));
    const rng = (id, label, val, min, max, step) => `<div class="range-row"><span>${label}</span><input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${val}"><output id="${id}O">${val}</output></div>`;
    const bindRange = (id, set) => { const el = $("#" + id); if (!el) return; el.oninput = () => { $("#" + id + "O").textContent = el.value; set(+el.value); updatePreview(); }; el.onchange = commit; };
    const sw = (id, label, on) => `<label class="switch"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span class="track"></span>${label}</label>`;
    const bindSw = (id, set) => { const el = $("#" + id); if (el) el.onchange = () => { set(el.checked); commit(); updatePreview(); }; };
    function left(t) {
      const L = $("#left");
      if (t === "presets") {
        L.innerHTML = `<div class="small muted">Each style changes framing, zoom, color grade, caption style, pacing and audio — not just colors.</div>` + P.edit_presets.map((p) => `<div class="preset-card ${spec.preset === p.key ? "on" : ""}" data-p="${p.key}"><b>${h(p.label)}</b><p>${h(p.desc)}</p></div>`).join("");
        L.querySelectorAll("[data-p]").forEach((c) => (c.onclick = async () => { try { spec = await applyPreset(spec, c.dataset.p); } catch (e) { return E.fail(e); } commit(); left("presets"); right(curRight); updatePreview(); }));
      } else if (t === "captions") {
        const c = spec.captions;
        L.innerHTML = `${sw("capOn", "Burn in captions", c.enabled)}${D.has_transcript ? "" : E.notice("warn", "No transcript for this video — captions can't be generated. Add your own lines below or set up transcription in Settings.")}
          <label class="field">Style<select id="capStyle">${P.caption_styles.map((s) => `<option value="${s.key}" ${s.key === c.style ? "selected" : ""}>${h(s.label)}</option>`).join("")}</select></label>
          <label class="field">Position<select id="capPos">${E.options([["auto", "Auto (avoid faces)"], ["lower", "Lower third"], ["middle", "Middle"], ["upper", "Top"]], c.position)}</select></label>
          ${rng("capScale", "Font size", c.font_scale || 1, 0.6, 1.6, 0.05)}
          <label class="field">Highlight color<input type="color" id="capHl" value="${c.highlight || "#FFD400"}" style="height:38px;padding:3px"></label>
          <div class="row between"><b class="small">Caption lines</b><div class="row"><a class="btn btn-sm" href="/api/captions/${D.clip.id}?format=srt" target="_blank">SRT</a><a class="btn btn-sm" href="/api/captions/${D.clip.id}?format=vtt" target="_blank">VTT</a></div></div>
          <div class="small faint">Edit text or timing; saved edits override the transcript for this clip.</div><div id="capLines" class="col" style="gap:6px"></div>
          <div class="row"><button class="btn btn-sm" id="capAdd"><i data-lucide="plus"></i>Add line</button><button class="btn btn-sm" id="capReset"><i data-lucide="rotate-ccw"></i>Reset to transcript</button></div>`;
        bindSw("capOn", (x) => (spec.captions.enabled = x));
        $("#capStyle").onchange = (e) => { spec.captions.style = e.target.value; commit(); updatePreview(); };
        $("#capPos").onchange = (e) => { spec.captions.position = e.target.value; commit(); updatePreview(); };
        $("#capHl").onchange = (e) => { spec.captions.highlight = e.target.value; commit(); updatePreview(); };
        bindRange("capScale", (x) => (spec.captions.font_scale = x));
        renderCapLines();
        $("#capAdd").onclick = () => { const lines = capLines(); const t0 = v.currentTime; lines.push({ start: +t0.toFixed(2), end: +(t0 + 2).toFixed(2), text: "New caption" }); spec.captions.overrides = lines; commit(); renderCapLines(); };
        $("#capReset").onclick = () => { spec.captions.overrides = null; commit(); renderCapLines(); };
      } else if (t === "effects") {
        const ef = spec.effects, tr = spec.transition;
        L.innerHTML = `<label class="field">Zoom motion<select id="zoom">${E.options([["none", "None"], ["slow_push", "Slow push-in"], ["punch_in", "Punch-in emphasis"]], ef.zoom)}</select></label>
          ${rng("sharpen", "Sharpen", ef.sharpen || 0, 0, 1.2, 0.05)}${rng("denoise", "Denoise", ef.denoise || 0, 0, 1, 0.05)}${sw("vig", "Vignette", ef.vignette)}
          <div class="divider"></div><b class="small">Transitions</b>
          <label class="field">Opening<select id="trIn">${E.options([["none", "Cut"], ["fade", "Fade in"]], tr.in)}</select></label>
          <label class="field">Ending<select id="trOut">${E.options([["none", "Cut"], ["fade", "Fade out"]], tr.out)}</select></label>
          ${rng("trDur", "Fade length", tr.duration || 0.2, 0.05, 1.5, 0.05)}
          <p class="small faint">Only effects the FFmpeg renderer reproduces exactly are offered.</p>`;
        $("#zoom").onchange = (e) => { spec.effects.zoom = e.target.value; commit(); };
        bindRange("sharpen", (x) => (spec.effects.sharpen = x)); bindRange("denoise", (x) => (spec.effects.denoise = x));
        bindSw("vig", (x) => (spec.effects.vignette = x));
        $("#trIn").onchange = (e) => { spec.transition.in = e.target.value; commit(); }; $("#trOut").onchange = (e) => { spec.transition.out = e.target.value; commit(); };
        bindRange("trDur", (x) => (spec.transition.duration = x));
      } else if (t === "audio") {
        const a = spec.audio, mu = a.music || {};
        L.innerHTML = `${sw("aNorm", "Loudness normalization (−14 LUFS, peak-limited)", a.normalize)}${sw("aDen", "Voice cleanup (high-pass + noise reduction)", a.denoise)}${sw("aSil", "Remove pauses (jump cuts)", a.remove_silence)}
          ${rng("aVol", "Voice volume", a.volume ?? 1, 0, 2, 0.05)}${rng("aFi", "Fade in (s)", a.fade_in ?? 0.08, 0, 2, 0.02)}${rng("aFo", "Fade out (s)", a.fade_out ?? 0.25, 0, 3, 0.05)}
          <div class="divider"></div><b class="small">Background music</b>
          <p class="small faint">Only music you own or have licensed. ELEX ducks it automatically under speech.</p>
          ${mu.name ? `<div class="row between small"><span class="ellipsis"><i data-lucide="music"></i> ${h(mu.name)}</span>${sw("muOn", "Use", mu.enabled)}</div>${rng("muVol", "Music level", mu.volume ?? 0.18, 0, 0.6, 0.01)}` : ""}
          <input type="file" id="muFile" accept="audio/*" hidden><label class="check"><input type="checkbox" id="muRights"> I own or have licensed this music</label><button class="btn btn-sm" id="muUp"><i data-lucide="upload"></i>${mu.name ? "Replace" : "Upload"} music</button>`;
        bindSw("aNorm", (x) => (spec.audio.normalize = x)); bindSw("aDen", (x) => (spec.audio.denoise = x)); bindSw("aSil", (x) => (spec.audio.remove_silence = x));
        bindRange("aVol", (x) => (spec.audio.volume = x)); bindRange("aFi", (x) => (spec.audio.fade_in = x)); bindRange("aFo", (x) => (spec.audio.fade_out = x));
        bindSw("muOn", (x) => (spec.audio.music.enabled = x)); bindRange("muVol", (x) => (spec.audio.music.volume = x));
        $("#muUp").onclick = () => { if (!$("#muRights").checked) return E.toast("Confirm you have the rights to this music first.", "warning"); $("#muFile").click(); };
        $("#muFile").onchange = async () => { const fd = new FormData(); fd.append("file", $("#muFile").files[0]); fd.append("rights_confirmed", "1");
          try { await save(true); const r = await E.upload(`/api/editor/clips/${D.clip.id}/music`, fd); const fresh = await E.get(`/api/editor/clips/${D.clip.id}`); spec.audio.music = fresh.spec.audio.music; commit(); left("audio"); E.toast(`Music added: ${r.music.name}`, "success"); } catch (e) { E.fail(e); } };
      } else if (t === "hook") {
        const ho = spec.hook_overlay || { enabled: false, text: "" };
        L.innerHTML = `${sw("hookOn", "Show hook text for the first ~3 seconds", ho.enabled)}<label class="field">Hook text<textarea id="hookTx" rows="2" maxlength="80">${h(ho.text || "")}</textarea></label>
          <button class="btn btn-sm" id="hookGen"><i data-lucide="sparkles"></i>Hook Builder</button><div id="hookList" class="col"></div>
          <p class="small faint">Hooks must reflect what's actually said — ELEX never invents facts.</p>`;
        bindSw("hookOn", (x) => (spec.hook_overlay = { ...(spec.hook_overlay || {}), enabled: x }));
        $("#hookTx").onchange = (e) => { spec.hook_overlay = { ...(spec.hook_overlay || {}), text: e.target.value }; commit(); updatePreview(); };
        $("#hookGen").onclick = () => E.busy($("#hookGen"), async () => { const r = await E.post(`/api/editor/clips/${D.clip.id}/hooks`);
          $("#hookList").innerHTML = (r.hooks.length ? r.hooks.map((x, i) => `<div class="preset-card" data-i="${i}"><span class="tag-est">${h(x.type)}</span><p style="color:var(--text);font-size:13px">${h(x.text)}</p></div>`).join("") : `<p class="small muted">${h(r.note || "No hooks found.")}</p>`) + `<div class="small faint">Method: ${h(r.method)}</div>`;
          $$("#hookList [data-i]").forEach((c) => (c.onclick = () => { spec.hook_overlay = { enabled: true, text: r.hooks[+c.dataset.i].text }; commit(); left("hook"); updatePreview(); })); });
      }
      E.icons();
    }
    function capLines() { return spec.captions.overrides ? JSON.parse(JSON.stringify(spec.captions.overrides)) : D.caption_lines.map((l) => ({ start: +l.start.toFixed(2), end: +l.end.toFixed(2), text: l.text })); }
    function renderCapLines() {
      const lines = capLines(), box = $("#capLines"); if (!box) return;
      box.innerHTML = lines.length ? lines.map((l, i) => `<div class="card flat" style="padding:8px"><div class="row nowrap" style="gap:6px"><input type="number" step="0.1" value="${l.start}" data-k="start" data-i="${i}" style="width:76px;padding:5px 7px"><span class="faint">→</span><input type="number" step="0.1" value="${l.end}" data-k="end" data-i="${i}" style="width:76px;padding:5px 7px"><button class="btn btn-ghost btn-icon btn-sm" data-del="${i}"><i data-lucide="x"></i></button></div><input type="text" value="${h(l.text)}" data-k="text" data-i="${i}" class="mt-s" style="padding:6px 8px"></div>`).join("") : `<p class="small muted">No caption lines in this range.</p>`;
      E.icons();
      box.querySelectorAll("[data-k]").forEach((inp) => (inp.onchange = () => { const ls = capLines(); const k = inp.dataset.k; ls[+inp.dataset.i][k] = k === "text" ? inp.value : +inp.value; spec.captions.overrides = ls; commit(); updatePreview(); }));
      box.querySelectorAll("[data-del]").forEach((b) => (b.onclick = () => { const ls = capLines(); ls.splice(+b.dataset.del, 1); spec.captions.overrides = ls; commit(); renderCapLines(); }));
    }
    async function applyPreset(s, key) { return await E.post("/api/editor/apply-preset", { spec: s, preset: key }); }
    // ---------------- right panel
    let curRight = "props";
    function right(t) {
      curRight = t; const R = $("#right"), c = spec.color;
      if (t === "props") {
        R.innerHTML = `<div class="grid g2"><label class="field">Start (s)<input type="number" id="inS" step="0.1" value="${spec.start.toFixed(2)}"></label><label class="field">End (s)<input type="number" id="outS" step="0.1" value="${spec.end.toFixed(2)}"></label></div>
          ${rng("speed", "Speed", spec.speed, 0.5, 2, 0.05)}
          <label class="field">Framing<select id="reframe">${E.options([["blur", "Full video + blurred background (no crop)"], ["fit", "Full video + black bars (no crop)"], ["face", D.faces_available ? "Face tracking crop (cuts the sides)" : "Face tracking crop (unavailable → centre)"], ["center", "Centre crop (cuts the sides)"]], spec.reframe)}</select></label>
          <p class="small faint" id="frameHint"></p>
          <div class="grid g2"><label class="field">Resolution<select id="res">${E.options([["1080x1920", "1080×1920"], ["2160x3840", "2160×3840 (4K)"], ["720x1280", "720×1280"]], spec.resolution)}</select></label>
          <label class="field">Quality<select id="qual">${E.options([["fast", "Fast"], ["balanced", "Balanced"], ["high", "High"], ["max", "Maximum"]], spec.quality)}</select></label></div>
          <div class="divider"></div><b class="small">Color</b>
          <label class="field">Grade<select id="grade">${E.options(P.grades.map((g) => [g, fmt.title(g)]), c.grade)}</select></label>
          ${rng("bri", "Brightness", c.brightness, -0.3, 0.3, 0.01)}${rng("con", "Contrast", c.contrast, 0.6, 1.6, 0.01)}${rng("sat", "Saturation", c.saturation, 0, 2, 0.01)}${rng("gam", "Gamma", c.gamma, 0.6, 1.6, 0.01)}`;
        const num = (id, k) => ($("#" + id).onchange = (e) => { let x = +e.target.value; x = Math.max(0, Math.min(src.duration, x)); spec[k] = x; if (spec.end <= spec.start + 1) { E.toast("Clip must be at least 1 second.", "warning"); } commit(); drawTimeline(); updateTimes(); });
        num("inS", "start"); num("outS", "end");
        bindRange("speed", (x) => (spec.speed = x));
        const frameHint = () => { const full = ["blur", "fit"].includes(spec.reframe); $("#frameHint").textContent = full ? `The whole video stays visible${spec.effects.zoom !== "none" ? "; zoom effects are skipped so nothing gets cut off" : ""}.` : "Fills the screen by cutting off the left and right sides of the video."; };
        frameHint();
        $("#reframe").onchange = (e) => { spec.reframe = e.target.value; commit(); updatePreview(); frameHint(); };
        $("#res").onchange = (e) => { spec.resolution = e.target.value; commit(); }; $("#qual").onchange = (e) => { spec.quality = e.target.value; commit(); };
        $("#grade").onchange = (e) => { spec.color.grade = e.target.value; commit(); updatePreview(); };
        bindRange("bri", (x) => (spec.color.brightness = x)); bindRange("con", (x) => (spec.color.contrast = x)); bindRange("sat", (x) => (spec.color.saturation = x)); bindRange("gam", (x) => (spec.color.gamma = x));
      } else if (t === "ai") {
        const vi = D.clip.viral;
        R.innerHTML = `<button class="btn btn-primary" id="autoBtn"><i data-lucide="sparkles"></i>AI Auto Edit</button><div id="autoOut" class="col"></div><div class="divider"></div>
          <div class="row between"><b class="small">Viral potential (estimate)</b><button class="btn btn-sm" id="vBtn"><i data-lucide="refresh-cw"></i></button></div><div id="vOut">${vi ? viralHtml(vi) : '<p class="small muted">Render the Short to compute its estimate.</p>'}</div>`;
        $("#autoBtn").onclick = () => E.busy($("#autoBtn"), async () => {
          const r = await E.post(`/api/editor/clips/${D.clip.id}/auto-edit`, { spec });
          $("#autoOut").innerHTML = `<div class="small faint">${h(r.method)}</div>` + r.changes.map((c) => `<div class="card flat" style="padding:9px"><b class="small">${h(fmt.title(c.field.replace(/\./g, " › ")))}</b>${c.to != null ? `<span class="small faint"> ${h(String(c.from ?? "—"))} → ${h(String(c.to))}</span>` : ""}<p class="small muted">${h(c.reason)}</p></div>`).join("") + `<div class="row"><button class="btn btn-primary btn-sm" id="applyAuto"><i data-lucide="check"></i>Apply all</button></div>`;
          E.icons(); $("#applyAuto").onclick = () => { spec = r.spec; commit(); left($("#lt .on").dataset.t); right("props"); $$("#rt button").forEach((b) => b.classList.toggle("on", b.dataset.t === "props")); drawTimeline(); updateTimes(); updatePreview(); E.toast("Auto edit applied — review, then render.", "success"); };
        });
        $("#vBtn").onclick = () => E.busy($("#vBtn"), async () => { const vv = await E.get(`/api/clips/${D.clip.id}/viral`); $("#vOut").innerHTML = viralHtml(vv); E.icons(); });
      } else {
        const pm = (D.clip.output_meta || {}).preview;
        R.innerHTML = `<div id="exportJob"></div>${D.clip.video_url ? `<div class="vframe" style="width:100%;max-width:220px;margin:auto"><video src="${h(D.clip.video_url)}?v=${Date.now()}" controls style="object-fit:contain"></video></div>
          <div class="kv mt"><dt>Duration</dt><dd>${fmt.durMs(D.clip.output_meta.duration)}</dd><dt>Resolution</dt><dd>${D.clip.output_meta.width}×${D.clip.output_meta.height}</dd><dt>Size</dt><dd>${fmt.bytes(D.clip.file_size)}</dd><dt>Captions</dt><dd>${D.clip.output_meta.captions || 0} lines${D.clip.output_meta.approx_word_timing ? " (approx. timing)" : ""}</dd><dt>Pauses cut</dt><dd>${D.clip.output_meta.silence_cut_s || 0}s</dd></div>
          <div class="row mt"><a class="btn btn-sm" href="${h(D.clip.download_url)}"><i data-lucide="download"></i>Download MP4</a><a class="btn btn-sm" href="/media/clip/${D.clip.id}/srt"><i data-lucide="captions"></i>SRT</a><a class="btn btn-sm" href="/media/clip/${D.clip.id}/vtt">VTT</a></div>
          <div class="row mt"><a class="btn btn-sm" href="/seo?clip=${D.clip.id}"><i data-lucide="search-check"></i>SEO</a><a class="btn btn-sm btn-primary" href="/publish?clip=${D.clip.id}"><i data-lucide="upload-cloud"></i>Publish</a></div>` : `<p class="small muted">Not rendered yet. Render the final Short to export, download and publish it.</p>`}
          ${pm ? `<div class="divider"></div><b class="small">Latest preview render</b><div class="vframe mt-s" style="width:100%;max-width:200px;margin:auto"><video src="/media/clip/${D.clip.id}/preview?v=${Date.now()}" controls style="object-fit:contain"></video></div>` : ""}
          <div class="divider"></div><button class="btn btn-sm" id="dupBtn"><i data-lucide="copy"></i>Duplicate clip</button>`;
        $("#dupBtn").onclick = async () => { try { const n = await E.post(`/api/clips/${D.clip.id}/duplicate`); location.href = `/editor/${n.id}`; } catch (e) { E.fail(e); } };
      }
      E.icons();
    }
    function viralHtml(vi) {
      return `<div class="row nowrap">${E.scoreRing(vi.overall)}<div class="small"><b>Confidence: ${h(vi.confidence)}</b><div class="faint">${h(vi.disclaimer)}</div></div></div>
        <div class="bars mt-s">${Object.entries(vi.subscores).map(([k, val]) => `<div class="bar-row"><span>${h(k)}</span>${E.progress(val)}<span class="num">${val}</span></div>`).join("")}</div>
        ${vi.strengths.length ? `<p class="small mt-s"><b style="color:var(--success)">Strengths:</b> ${h(vi.strengths.join(", "))}</p>` : ""}${vi.weaknesses.length ? `<p class="small"><b style="color:var(--warn)">Weaknesses:</b> ${h(vi.weaknesses.join(", "))}</p>` : ""}
        ${vi.suggestions.map((s) => `<p class="small muted">• ${h(s)}</p>`).join("")}
        <details class="mt-s"><summary class="small">Data availability</summary>${Object.entries(vi.availability).map(([k, x]) => `<div class="small row between"><span>${h(k)}</span><span class="faint">${h(x)}</span></div>`).join("")}</details>`;
    }
    // ---------------- preview simulation
    function updatePreview() {
      const fr = spec.reframe; v.style.objectFit = fr === "fit" || fr === "blur" ? "contain" : "cover";
      bgv.classList.toggle("hidden", fr !== "blur"); if (fr === "blur" && !bgv.src) { bgv.src = v.src; bgv.currentTime = v.currentTime; }
      const c = spec.color, g = { warm: "sepia(.18) saturate(1.1)", cool: "hue-rotate(-8deg) saturate(.95)", cinematic: "contrast(1.07) saturate(.9) sepia(.08)", vivid: "saturate(1.25) contrast(1.05)", bw: "grayscale(1) contrast(1.1)", clean: "" }[c.grade] || "";
      v.style.filter = `brightness(${1 + c.brightness}) contrast(${c.contrast}) saturate(${c.saturation}) ${g}`;
      const ho = spec.hook_overlay || {}; const hp = $("#hookPrev"); hp.textContent = ho.text || ""; hp.classList.toggle("hidden", !(ho.enabled && ho.text && v.currentTime - spec.start < 3));
      v.playbackRate = spec.speed || 1;
      const cp = $("#capPrev"); const pos = spec.captions.position === "auto" ? "lower" : spec.captions.position;
      cp.className = `cap-preview ${pos}`; cp.style.fontSize = `${18 * (spec.captions.font_scale || 1)}px`;
      cp.style.textTransform = ["bold_viral", "word_pop"].includes(spec.captions.style) ? "uppercase" : "none";
      if (!spec.captions.enabled) { cp.innerHTML = ""; return; }
      const t = v.currentTime; const lines = capLines();
      const line = lines.find((l) => t >= l.start && t <= l.end + 0.15);
      if (!line) { cp.innerHTML = ""; return; }
      const words = line.text.split(/\s+/); const idx = Math.min(words.length - 1, Math.floor(((t - line.start) / Math.max(0.1, line.end - line.start)) * words.length));
      const hl = spec.captions.highlight || "#FFD400";
      cp.innerHTML = spec.captions.style === "word_pop" ? `<span>${h(words[idx] || "")}</span>` : words.map((w, i) => (i === idx && ["bold_viral", "podcast_highlight", "neon_accent", "karaoke"].includes(spec.captions.style) ? `<span style="color:${h(hl)}">${h(w)}</span>` : h(w))).join(" ");
    }
    // ---------------- timeline
    const tl = $("#tl"), tli = $("#tli");
    let zoom = 1;
    const span = w1 - w0;
    const px = () => tli.clientWidth / span;
    function drawTimeline() {
      tli.style.width = `${100 * zoom}%`;
      const W = tli.clientWidth || tl.clientWidth, pps = W / span;
      const X = (t) => (t - w0) * pps;
      let ticks = ""; const step = span / zoom > 120 ? 10 : span / zoom > 40 ? 5 : 1;
      for (let t = Math.ceil(w0 / step) * step; t <= w1; t += step) ticks += `<span style="left:${X(t)}px">${fmt.dur(t)}</span>`;
      const waveW = (src.duration * pps);
      tli.innerHTML = `<div class="tl-ruler">${ticks}</div>
        ${src.waveform_url ? `<div class="tl-wave" style="background-image:url('${src.waveform_url}');background-size:${waveW}px 62px;background-position:${-w0 * pps}px 0"></div>` : ""}
        ${D.silences.map(([a, b]) => `<div class="tl-sil" style="left:${X(Math.max(a, w0))}px;width:${(Math.min(b, w1) - Math.max(a, w0)) * pps}px"></div>`).join("")}
        ${D.scenes.map((s) => `<div class="tl-scene" style="left:${X(s)}px"></div>`).join("")}
        <div class="tl-sel" id="sel" style="left:${X(spec.start)}px;width:${(spec.end - spec.start) * pps}px"><div class="h l" data-h="l"></div><div class="h r" data-h="r"></div></div>
        <div class="tl-caps">${capLines().map((l) => `<div class="tl-cap" style="left:${X(l.start)}px;width:${Math.max(6, (l.end - l.start) * pps)}px" title="${h(l.text)}">${h(l.text)}</div>`).join("")}</div>
        <div class="tl-words">${zoom >= 2.5 ? D.words.map((w) => `<span style="left:${X(w.start)}px">${h(w.word)}</span>`).join("") : ""}</div>
        <div class="tl-head" id="head"></div>`;
      bindTimeline();
      moveHead();
    }
    function moveHead() { const hd = $("#head"); if (hd) hd.style.left = `${(v.currentTime - w0) * px()}px`; }
    function bindTimeline() {
      const sel = $("#sel");
      const toT = (clientX) => w0 + (clientX - tli.getBoundingClientRect().left) / px();
      tli.onmousedown = (e) => { if (e.target.closest(".tl-sel")) return; v.currentTime = Math.max(0, Math.min(src.duration, toT(e.clientX))); moveHead(); };
      sel.onmousedown = (e) => {
        e.preventDefault(); const handle = e.target.dataset.h; const t0 = toT(e.clientX), s0 = spec.start, e0 = spec.end;
        const mv = (ev) => { const dt = toT(ev.clientX) - t0;
          if (handle === "l") spec.start = Math.max(0, Math.min(e0 - 1, s0 + dt)); else if (handle === "r") spec.end = Math.min(src.duration, Math.max(s0 + 1, e0 + dt));
          else { const len = e0 - s0; spec.start = Math.max(0, Math.min(src.duration - len, s0 + dt)); spec.end = spec.start + len; }
          sel.style.left = `${(spec.start - w0) * px()}px`; sel.style.width = `${(spec.end - spec.start) * px()}px`; updateTimes(); };
        const up = () => { document.removeEventListener("mousemove", mv); document.removeEventListener("mouseup", up); spec.start = +spec.start.toFixed(2); spec.end = +spec.end.toFixed(2); commit(); v.currentTime = spec.start; right(curRight === "props" ? "props" : curRight); };
        document.addEventListener("mousemove", mv); document.addEventListener("mouseup", up);
      };
    }
    function updateTimes() { $("#inT").textContent = fmt.durMs(spec.start); $("#outT").textContent = fmt.durMs(spec.end); const len = spec.end - spec.start; $("#lenT").textContent = `${len.toFixed(1)}s`;
      $("#outLen").innerHTML = (spec.speed !== 1 ? `→ ${(len / spec.speed).toFixed(1)}s at ${spec.speed}×` : "") + (len / spec.speed > 180 ? ` <b style="color:var(--danger)">over the 3-minute Shorts limit</b>` : ""); }
    $("#tlZoom").oninput = (e) => { zoom = +e.target.value; drawTimeline(); };
    // playback
    $("#playBtn").onclick = () => (v.paused ? v.play() : v.pause());
    v.onplay = () => { $("#playBtn").innerHTML = '<i data-lucide="pause"></i>'; E.icons(); if (!bgv.classList.contains("hidden")) bgv.play().catch(() => {}); };
    v.onpause = () => { $("#playBtn").innerHTML = '<i data-lucide="play"></i>'; E.icons(); bgv.pause(); };
    v.ontimeupdate = () => { $("#tc").textContent = fmt.durMs(v.currentTime); moveHead(); updatePreview();
      if (!bgv.classList.contains("hidden") && Math.abs(bgv.currentTime - v.currentTime) > 0.3) bgv.currentTime = v.currentTime;
      if ($("#loop").checked && !v.paused && (v.currentTime >= spec.end || v.currentTime < spec.start - 0.5)) v.currentTime = spec.start; };
    $("#safeT").onchange = (e) => $("#safe").classList.toggle("hidden", !e.target.checked);
    $("#titleIn").onchange = (e) => { title = e.target.value; commit(); };
    // undo / redo
    function restore(snap) { const o = JSON.parse(snap); spec = o.spec; title = o.title; hook = o.hook; $("#titleIn").value = title; left($("#lt .on").dataset.t); right(curRight); drawTimeline(); updateTimes(); updatePreview(); }
    $("#undoBtn").onclick = () => { if (!undo.length) return; redo.push(lastSnap); lastSnap = undo.pop(); restore(lastSnap); dirty = true; updateDirty(); };
    $("#redoBtn").onclick = () => { if (!redo.length) return; undo.push(lastSnap); lastSnap = redo.pop(); restore(lastSnap); dirty = true; updateDirty(); };
    function updateDirty() { $("#dirty").textContent = dirty ? "Unsaved changes" : "All changes saved"; }
    async function save(silent) { const r = await E.put(`/api/editor/clips/${D.clip.id}`, { spec, title, hook }); D.clip = r; dirty = false; updateDirty(); if (!silent) E.toast("Edit saved", "success", 2000); }
    $("#saveBtn").onclick = () => E.busy($("#saveBtn"), () => save());
    const renderJob = (preview) => async () => {
      await save(true); const r = await E.post(`/api/editor/clips/${D.clip.id}/render`, { preview });
      $$("#rt button").forEach((b) => b.classList.toggle("on", b.dataset.t === "export")); right("export");
      $("#exportJob").innerHTML = `<div class="card flat mb">${E.jobCard(r.job)}</div>`;
      E.watchJob(r.job.id, async (j) => { const el = $("#exportJob"); if (el) el.innerHTML = `<div class="card flat mb">${E.jobCard(j)}</div>`;
        if (j.status === "completed") { D = await E.get(`/api/editor/clips/${D.clip.id}`); right("export"); E.toast(preview ? "Preview ready" : "Short rendered", "success"); } });
    };
    $("#prevBtn").onclick = () => E.busy($("#prevBtn"), renderJob(true));
    $("#renderBtn").onclick = () => E.busy($("#renderBtn"), renderJob(false));
    const doSplit = async () => { const at = v.currentTime; if (at <= spec.start + 1 || at >= spec.end - 1) return E.toast("Move the playhead inside the clip (at least 1s from each edge) to split.", "warning");
      if (!(await E.confirm({ title: "Split clip?", message: `Split at ${fmt.durMs(at)} into two clips. The second part opens as a new clip.`, confirmLabel: "Split" }))) return;
      try { await save(true); const r = await E.post(`/api/editor/clips/${D.clip.id}/split`, { at }); E.toast("Clip split", "success"); location.href = `/editor/${r.second.id}`; } catch (e) { E.fail(e); } };
    $("#splitBtn").onclick = doSplit;
    document.addEventListener("keydown", (e) => {
      if (e.target.matches("input, textarea, select, [contenteditable]")) return;
      if (e.code === "Space") { e.preventDefault(); $("#playBtn").click(); }
      else if (e.key === "i" || e.key === "I") { spec.start = +Math.min(v.currentTime, spec.end - 1).toFixed(2); commit(); drawTimeline(); updateTimes(); right(curRight); }
      else if (e.key === "o" || e.key === "O") { spec.end = +Math.max(v.currentTime, spec.start + 1).toFixed(2); commit(); drawTimeline(); updateTimes(); right(curRight); }
      else if (e.key === "s" && !e.ctrlKey && !e.metaKey) doSplit();
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); $("#saveBtn").click(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); (e.shiftKey ? $("#redoBtn") : $("#undoBtn")).click(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); $("#redoBtn").click(); }
      else if (e.key === "ArrowLeft") v.currentTime = Math.max(0, v.currentTime - (e.shiftKey ? 1 : 0.1));
      else if (e.key === "ArrowRight") v.currentTime = Math.min(src.duration, v.currentTime + (e.shiftKey ? 1 : 0.1));
    });
    window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
    window.addEventListener("resize", E.debounce(drawTimeline, 200));
    tabs("#lt", left); tabs("#rt", right);
    left("presets"); right("props"); updateDirty(); updateTimes();
    requestAnimationFrame(() => { drawTimeline(); updatePreview(); });
  };

  // ================================================================ ENHANCEMENT
  E.pages.enhance = async function () {
    const P = await presets();
    let kind = E.qs("source") ? "source" : "clip", opts = { preset: "balanced", brightness: 0, contrast: 1, saturation: 1, gamma: 1, temperature: 6500, denoise: 0.2, sharpen: 0.2, auto_levels: false, stabilize: false, target_height: 0, fps: 0, grade: "clean", audio_normalize: true, audio_denoise: false, preview_start: 0 };
    async function loadInputs() {
      const sel = $("#inSel");
      if (kind === "clip") { const cs = (await E.get("/api/library?category=all")).filter((c) => c.kind === "short" && c.video_url);
        sel.innerHTML = cs.length ? cs.map((c) => `<option value="${c.id}">${h(c.title)} (${fmt.dur(c.duration)})</option>`).join("") : '<option value="">No rendered Shorts yet</option>';
        if (E.qs("clip")) sel.value = E.qs("clip"); }
      else { const ps = await E.get("/api/projects"); sel.innerHTML = ps.filter((p) => p.source).map((p) => `<option value="${p.source.id}">${h(p.name)} (${fmt.dur(p.source.duration)})</option>`).join("") || '<option value="">No sources</option>';
        if (E.qs("source")) sel.value = E.qs("source"); }
      estimate();
    }
    $$("#inKind button").forEach((b) => { b.classList.toggle("on", b.dataset.k === kind); b.onclick = () => { kind = b.dataset.k; $$("#inKind button").forEach((x) => x.classList.toggle("on", x === b)); loadInputs(); }; });
    $("#inSel").onchange = estimate;
    const rng = (k, label, min, max, step) => `<div class="range-row"><span>${label}</span><input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${opts[k]}"><output>${opts[k]}</output></div>`;
    $("#enhForm").innerHTML = `<label class="field">Quality preset<select data-k="preset">${P.enhancement_presets.map((p) => `<option value="${p.key}" ${p.key === opts.preset ? "selected" : ""}>${h(p.label)} — ${h(p.desc)}</option>`).join("")}</select></label>
      <label class="field hidden" id="pvStartF">Preview start (seconds)<input type="number" data-k="preview_start" min="0" value="0"></label>
      <label class="field">Color grade<select data-k="grade">${E.options(P.grades.map((g) => [g, fmt.title(g)]), "clean")}</select></label>
      ${rng("brightness", "Brightness", -0.25, 0.25, 0.01)}${rng("contrast", "Contrast", 0.7, 1.5, 0.01)}${rng("saturation", "Saturation", 0, 1.8, 0.01)}${rng("gamma", "Gamma", 0.7, 1.4, 0.01)}
      ${rng("temperature", "White balance (K)", 3000, 10000, 100)}${rng("denoise", "Denoise", 0, 1, 0.05)}${rng("sharpen", "Sharpen", 0, 1, 0.05)}
      <label class="switch"><input type="checkbox" data-k="auto_levels"><span class="track"></span>Auto levels (exposure/contrast correction)</label>
      <label class="switch"><input type="checkbox" data-k="stabilize"><span class="track"></span>Stabilize shaky footage</label>
      <div class="grid g2"><label class="field">Resolution<select data-k="target_height">${E.options([[0, "Keep original"], [720, "720p"], [1080, "1080p"], [1440, "1440p"], [1920, "1920 tall (vertical 1080p)"], [2160, "2160p (4K)"], [3840, "3840 tall (vertical 4K)"]], 0)}</select></label>
        <label class="field">Frame rate<select data-k="fps">${E.options([[0, "Keep original"], [24, "24 fps"], [25, "25 fps"], [30, "30 fps"], [60, "60 fps"]], 0)}</select></label></div>
      <label class="switch"><input type="checkbox" data-k="audio_normalize" checked><span class="track"></span>Audio loudness normalization</label>
      <label class="switch"><input type="checkbox" data-k="audio_denoise"><span class="track"></span>Background noise reduction</label>
      <p class="small faint">Upscaling interpolates pixels — it can't recover detail that was never recorded. Sharpening and contrast are capped to avoid halos and blown highlights.</p>`;
    $$("#enhForm [data-k]").forEach((el) => {
      const upd = () => { const k = el.dataset.k; opts[k] = el.type === "checkbox" ? el.checked : el.tagName === "SELECT" && k !== "preset" && k !== "grade" ? +el.value : el.type === "range" || el.type === "number" ? +el.value : el.value;
        if (el.type === "range") el.nextElementSibling.textContent = el.value; $("#pvStartF").classList.toggle("hidden", opts.preset !== "fast_preview"); };
      el.addEventListener("input", upd); el.addEventListener("change", () => { upd(); estimate(); });
    });
    async function estimate() { const id = $("#inSel").value; if (!id) return ($("#estimate").innerHTML = "<b>—</b>");
      try { const r = await E.post("/api/enhancement/estimate", { input_kind: kind, input_id: +id, options: opts }); $("#estimate").innerHTML = `<b>~${fmt.dur(r.estimated_seconds)}</b> <span class="small faint">${h(r.basis)}</span>`; } catch (e) { $("#estimate").textContent = e.message; } }
    $("#enhStart").onclick = () => E.busy($("#enhStart"), async () => {
      const id = $("#inSel").value; if (!id) throw new Error("Choose an input video first.");
      const r = await E.post("/api/enhancement/process", { input_kind: kind, input_id: +id, options: opts });
      $("#enhJob").innerHTML = E.jobCard(r.job);
      E.watchJob(r.job.id, (j) => { $("#enhJob").innerHTML = E.jobCard(j); if (j.status === "completed") { E.toast("Enhancement finished", "success"); loadResults(j.result && j.result.clip_id); } });
    });
    let results = [];
    async function loadResults(openId) {
      results = await E.get("/api/enhancement/results");
      $("#results").innerHTML = results.length ? results.map((c) => `<div class="card flat hover" style="padding:10px;cursor:pointer" data-r="${c.id}">${E.thumb(c.thumb_url, { dur: c.output_meta && c.output_meta.duration })}<b class="small clamp2 mt-s">${h(c.title)}</b><div class="row between small muted">${E.badge(c.status)}${c.output_meta && c.output_meta.preview_only ? '<span class="badge plain">preview</span>' : ""}</div></div>`).join("") : `<p class="muted small">No enhanced videos yet.</p>`;
      E.icons();
      $$("#results [data-r]").forEach((el) => (el.onclick = () => showCompare(results.find((c) => c.id == el.dataset.r))));
      const first = results.find((c) => c.id == openId) || results.find((c) => c.status === "ready"); if (first) showCompare(first); else $("#compare").innerHTML = E.empty("columns-2", "Nothing to compare yet", "Run an enhancement to see the original and result side by side.");
      E.icons();
    }
    let mode = "split";
    function showCompare(c) {
      if (!c || !c.video_url) return;
      const m = c.output_meta || {}, off = m.compare_offset || 0;
      const box = $("#compare");
      if (mode === "split") {
        box.innerHTML = `<div class="compare" id="cmp"><video id="va" src="${h(m.compare_url)}#t=${off}" muted playsinline></video><video id="vb" class="over" src="${h(c.video_url)}" muted playsinline></video><div class="handle" id="hd"></div><span class="lbl" style="left:10px">Original</span><span class="lbl" style="right:10px">Enhanced</span></div>`;
        const cmp = $("#cmp"), hd = $("#hd"), vb = $("#vb");
        const setX = (x) => { const r = cmp.getBoundingClientRect(); const p = Math.max(0, Math.min(1, (x - r.left) / r.width)); hd.style.left = p * 100 + "%"; vb.style.clipPath = `inset(0 0 0 ${p * 100}%)`; };
        cmp.onmousedown = (e) => { setX(e.clientX); const mv = (ev) => setX(ev.clientX); document.addEventListener("mousemove", mv); document.addEventListener("mouseup", () => document.removeEventListener("mousemove", mv), { once: true }); };
      } else {
        box.innerHTML = `<div class="grid g2"><div><div class="small muted mb">Original</div><div class="compare"><video id="va" src="${h(m.compare_url)}#t=${off}" muted playsinline></video></div></div><div><div class="small muted mb">Enhanced</div><div class="compare"><video id="vb" src="${h(c.video_url)}" muted playsinline></video></div></div></div>`;
      }
      box.insertAdjacentHTML("beforeend", `<div class="row mt small muted"><span>${m.width}×${m.height} · ${fmt.bytes(m.size)}</span><span class="grow"></span><a class="btn btn-sm" href="${h(c.download_url)}"><i data-lucide="download"></i>Download</a><a class="btn btn-sm" href="/publish?clip=${c.id}"><i data-lucide="upload-cloud"></i>Publish</a></div>`);
      E.icons(); applyZoom();
      const va = $("#va"), vb = $("#vb");
      va.addEventListener("loadedmetadata", () => (va.currentTime = off));
      vb.ontimeupdate = () => { if (Math.abs(va.currentTime - off - vb.currentTime) > 0.25) va.currentTime = off + vb.currentTime; };
      $("#playBoth").onclick = () => { if (vb.paused) { vb.play(); va.play(); } else { vb.pause(); va.pause(); } };
      $$("#cmpMode button").forEach((b) => (b.onclick = () => { mode = b.dataset.m; $$("#cmpMode button").forEach((x) => x.classList.toggle("on", x === b)); showCompare(c); }));
    }
    const applyZoom = () => $$("#compare video").forEach((x) => (x.style.transform = `scale(${$("#zoom").value})`));
    $("#zoom").onchange = applyZoom;
    loadInputs(); loadResults(E.qs("result"));
  };

  // ================================================================ SEO
  E.pages.seo = async function () {
    const st = await E.get("/api/settings/diagnostics").catch(() => null);
    if (st) $("#aiStatus").innerHTML = st.ai.ready ? `<span class="badge b-success">AI: ${h(st.ai.provider)} · ${h(st.ai.model || "")}</span>` : `<a class="badge b-warn" href="/settings#ai">Heuristic mode — connect an AI provider</a>`;
    const styles = [["curiosity", "Curiosity"], ["search", "Search optimized"], ["educational", "Educational"], ["emotional", "Emotional"], ["professional", "Professional"], ["tutorial", "Tutorial"], ["question", "Question"], ["short", "Short & punchy"]];
    const on = new Set(styles.map((s) => s[0]));
    $("#styles").innerHTML = styles.map(([k, l]) => `<span class="chip click on" data-s="${k}">${l}</span>`).join("");
    $$("#styles .chip").forEach((c) => (c.onclick = () => { c.classList.toggle("on"); c.classList.contains("on") ? on.add(c.dataset.s) : on.delete(c.dataset.s); }));
    let mode = "clip";
    $$("#srcMode button").forEach((b) => (b.onclick = () => { mode = b.dataset.m; $$("#srcMode button").forEach((x) => x.classList.toggle("on", x === b)); $("#srcClip").classList.toggle("hidden", mode !== "clip"); $("#srcText").classList.toggle("hidden", mode !== "text"); }));
    const clips = (await E.get("/api/shorts")).filter((c) => c.status !== "archived");
    $("#clipSel").innerHTML = clips.length ? clips.map((c) => `<option value="${c.id}">${h(c.title)} · ${fmt.dur(c.duration)}${c.seo ? " · has metadata" : ""}</option>`).join("") : '<option value="">No Shorts yet</option>';
    if (E.qs("clip")) $("#clipSel").value = E.qs("clip");
    const showClip = () => { const c = clips.find((x) => x.id == $("#clipSel").value); $("#clipPrev").innerHTML = c ? `<div class="row nowrap" style="align-items:flex-start"><div style="width:90px;flex:none">${E.thumb(c.thumb_url, { vertical: true })}</div><p class="small muted clamp3 grow">${h(c.transcript_text || "No transcript for this clip — results will be based on its title only.")}</p></div>` : ""; if (c && c.seo && c.seo.titles) renderOut(c.seo, c); else emptyOut(); };
    $("#clipSel").onchange = showClip;
    function emptyOut() { $("#outCard").innerHTML = E.empty("search-check", "Generate metadata", "Titles, description, hashtags and tags will appear here, with an honesty and relevance review."); E.icons(); }
    $("#genBtn").onclick = () => E.busy($("#genBtn"), async () => {
      $("#outCard").innerHTML = `<div class="ai-working">Writing metadata from your content…</div>${E.skeleton(4)}`;
      const body = { language: $("#lang").value, styles: [...on], branding: $("#branding").value, links: $("#links").value, original_url: $("#origUrl").value };
      if (mode === "clip") body.clip_id = +$("#clipSel").value; else { body.text = $("#text").value; body.topic = $("#topic").value; }
      try { const r = await E.post("/api/seo/generate", body); renderOut(r, clips.find((x) => x.id == body.clip_id)); } catch (e) { emptyOut(); throw e; }
    });
    function renderOut(r, clip) {
      const sel = (r.selected && r.selected.title) || (r.titles[0] && r.titles[0].text) || "";
      $("#outCard").innerHTML = `<div class="card-head"><h2><i data-lucide="type"></i>Titles</h2><span class="tag-est">${h(r.method || "")}</span></div>${r.note ? E.notice("info", h(r.note)) : ""}
        <div class="col mt-s" id="titles">${r.titles.map((t, i) => `<label class="card flat row nowrap" style="padding:9px 12px;cursor:pointer"><input type="radio" name="tt" value="${i}" ${t.text === sel ? "checked" : ""}><div class="grow"><span class="tag-est">${h(t.label || t.style)}</span><div>${h(t.text)}</div></div><span class="small faint">${t.text.length}</span></label>`).join("")}</div>
        <label class="field mt">Selected title <span class="hint">(editable)</span><input type="text" id="tIn" maxlength="100" value="${h(sel)}"></label>
        <label class="field mt">Description<textarea id="dIn" rows="8">${h((r.selected && r.selected.description) || r.description || "")}</textarea></label>
        <label class="field mt">Hashtags<input type="text" id="hIn" value="${h((r.hashtags || []).join(" "))}"></label>
        <label class="field mt">Tags <span class="hint">comma-separated · max 500 characters</span><input type="text" id="gIn" value="${h(((r.selected && r.selected.tags) || r.tags || []).join(", "))}"></label>
        <div class="card flat mt" id="review"></div>
        <div class="row end mt">${clip ? `<button class="btn" id="saveSeo"><i data-lucide="save"></i>Save to Short</button><a class="btn btn-primary" id="useUp" href="/publish?clip=${clip.id}"><i data-lucide="upload-cloud"></i>Use in upload</a>` : `<button class="btn" id="copyAll"><i data-lucide="copy"></i>Copy all</button>`}</div>`;
      E.icons();
      $$("#titles input").forEach((x) => (x.onchange = () => { $("#tIn").value = r.titles[+x.value].text; review(); }));
      ["tIn", "dIn", "hIn", "gIn"].forEach((id) => ($("#" + id).oninput = E.debounce(review, 500)));
      if (clip) { $("#saveSeo").onclick = () => E.busy($("#saveSeo"), saveSeo); $("#useUp").onclick = async (e) => { e.preventDefault(); await saveSeo(); location.href = `/publish?clip=${clip.id}`; }; }
      else $("#copyAll").onclick = () => E.copy(`${$("#tIn").value}\n\n${$("#dIn").value}\n\n${$("#hIn").value}\n\nTags: ${$("#gIn").value}`);
      async function saveSeo() { const desc = $("#dIn").value; const hs = $("#hIn").value.trim();
        await E.post("/api/seo/save", { clip_id: clip.id, title: $("#tIn").value, description: desc.includes(hs) ? desc : (desc + (hs ? "\n\n" + hs : "")), tags: $("#gIn").value }); E.toast("Metadata saved to the Short", "success"); }
      async function review() {
        const rv = await E.post("/api/seo/analyze", { clip_id: clip && clip.id, text: clip ? undefined : $("#text").value, title: $("#tIn").value, description: $("#dIn").value, tags: $("#gIn").value, hashtags: $("#hIn").value.split(/\s+/).filter(Boolean) }).catch(() => null);
        if (!rv) return; const ic = { pass: ["check-circle-2", "var(--success)"], warn: ["alert-triangle", "var(--warn)"], fail: ["x-circle", "var(--danger)"] };
        $("#review").innerHTML = `<div class="row nowrap">${E.scoreRing(rv.score)}<div><b>SEO quality review</b><div class="small muted">Relevance, accuracy, length limits, duplication, misleading phrasing and readability.</div></div></div>
          <div class="list mt-s">${rv.checks.map((c) => `<div class="list-item small" style="padding:7px 2px"><i data-lucide="${ic[c.status][0]}" style="color:${ic[c.status][1]};width:16px"></i><b style="width:150px;flex:none">${h(c.name)}</b><span class="muted">${h(c.detail)}</span></div>`).join("")}</div>`;
        E.icons();
      }
      review();
    }
    if (clips.length) showClip(); else emptyOut();
  };

  // ================================================================ LIBRARY
  E.pages.library = function () {
    const cats = [["all", "All"], ["sources", "Imported Sources"], ["generated", "Generated Shorts"], ["drafts", "Drafts"], ["edited", "Edited"], ["enhanced", "Enhanced"], ["ready", "Ready to Upload"], ["scheduled", "Scheduled"], ["uploaded", "Uploaded"], ["failed", "Failed"], ["archived", "Archived"]];
    let cat = E.qs("category") || "all", items = [], selected = new Set();
    $("#cats").innerHTML = cats.map(([k, l]) => `<button data-c="${k}" class="${k === cat ? "on" : ""}">${l}</button>`).join("");
    $$("#cats button").forEach((b) => (b.onclick = () => { cat = b.dataset.c; $$("#cats button").forEach((x) => x.classList.toggle("on", x === b)); selected.clear(); history.replaceState(null, "", `/library?category=${cat}`); load(); }));
    ["q", "sort", "folder"].forEach((id) => ($("#" + id).oninput = E.debounce(load, 300)));
    async function load() {
      $("#items").innerHTML = E.skeleton(4, 220);
      const r = await E.get(`/api/library?category=${cat}&q=${encodeURIComponent($("#q").value)}&sort=${$("#sort").value}&folder=${encodeURIComponent($("#folder").value)}`, undefined, { full: true });
      items = r.data;
      if (r.folders) { const cur = $("#folder").value; $("#folder").innerHTML = `<option value="">All folders</option>` + r.folders.map((f) => `<option ${f === cur ? "selected" : ""}>${h(f)}</option>`).join(""); }
      render();
    }
    function render() {
      const box = $("#items");
      if (!items.length) { box.innerHTML = `<div style="grid-column:1/-1">${E.empty("library", "Nothing here", cat === "all" ? "Rendered Shorts and enhanced videos appear here." : "No items in this category.")}</div>`; E.icons(); updateBatch(); return; }
      if (cat === "sources") {
        box.innerHTML = items.map((s) => `<div class="card hover" style="padding:10px">${E.thumb(s.thumb_url, { dur: s.duration })}<b class="clamp2 mt-s">${h(s.title)}</b><div class="small muted">${s.width}×${s.height} · ${fmt.bytes(s.size)} · ${fmt.date(s.created_at)}</div>
          <div class="row mt-s"><a class="btn btn-sm" href="/shorts?project=${s.project_id}"><i data-lucide="sparkles"></i>Shorts</a><a class="btn btn-sm" href="/enhance?source=${s.id}"><i data-lucide="wand"></i>Enhance</a><button class="btn btn-sm btn-danger btn-icon" data-delp="${s.project_id}"><i data-lucide="trash-2"></i></button></div></div>`).join("");
        E.icons(); box.querySelectorAll("[data-delp]").forEach((b) => (b.onclick = () => { const s = items.find((x) => x.project_id == b.dataset.delp); E.deleteProject({ id: s.project_id, name: s.title }, load); }));
        return;
      }
      box.innerHTML = items.map((c) => `<div class="card clip-card hover rel ${selected.has(c.id) ? "selected" : ""}" style="padding:10px"><input type="checkbox" class="sel" data-sel="${c.id}" ${selected.has(c.id) ? "checked" : ""}>
        ${E.thumb(c.thumb_url, { vertical: true, dur: (c.output_meta && c.output_meta.duration) || c.duration, tl: `<span style="margin-left:24px"></span>${E.badge(c.status)}` })}
        <div class="body"><b class="clamp2">${h(c.title)}</b><div class="small muted ellipsis">${h(c.project_name || "")}${c.folder ? ` · 📁 ${h(c.folder)}` : ""}</div>
          <div class="small faint">${c.output_meta && c.output_meta.width ? `${c.output_meta.width}×${c.output_meta.height} · ` : ""}${fmt.bytes(c.file_size)} · ${fmt.date(c.created_at)}</div>
          <div class="row mt-s">${c.kind === "enhanced" ? '<span class="badge b-info">enhanced</span>' : ""}${c.upload_state ? E.badge(c.upload_state, "YouTube: " + c.upload_state) : ""}</div>
          <div class="row between mt-s"><button class="btn btn-sm" data-a="preview" data-id="${c.id}" ${c.video_url ? "" : "disabled"}><i data-lucide="play"></i>Preview</button><div class="rel"><button class="btn btn-ghost btn-icon btn-sm" data-menu="${c.id}"><i data-lucide="more-horizontal"></i></button></div></div></div></div>`).join("");
      E.icons();
      box.querySelectorAll("[data-sel]").forEach((cb) => (cb.onchange = () => { cb.checked ? selected.add(+cb.dataset.sel) : selected.delete(+cb.dataset.sel); cb.closest(".clip-card").classList.toggle("selected", cb.checked); updateBatch(); }));
      box.querySelectorAll('[data-a="preview"]').forEach((b) => (b.onclick = () => preview(items.find((c) => c.id == b.dataset.id))));
      box.querySelectorAll("[data-menu]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); menu(b, items.find((c) => c.id == b.dataset.menu)); }));
      updateBatch();
    }
    function preview(c) { E.modal({ title: c.title, body: `<div class="vframe" style="max-height:72vh;margin:auto;${c.output_meta && c.output_meta.width > c.output_meta.height ? "aspect-ratio:16/9;max-height:none" : ""}"><video src="${h(c.video_url)}" controls autoplay style="object-fit:contain"></video></div>` }); }
    function menu(btn, c) {
      $$(".dropdown.lm").forEach((d) => d.remove());
      const m = E.el(`<div class="dropdown lm">${c.kind === "short" ? `<a class="item" href="/editor/${c.id}"><i data-lucide="clapperboard"></i>Open editor</a>` : ""}
        <div class="item" data-a="rename"><i data-lucide="pencil"></i>Rename</div>${c.kind === "short" ? `<div class="item" data-a="dup"><i data-lucide="copy"></i>Duplicate</div>` : ""}
        ${c.download_url ? `<a class="item" href="${h(c.download_url)}"><i data-lucide="download"></i>Download MP4</a><a class="item" href="/media/clip/${c.id}/srt"><i data-lucide="captions"></i>Export SRT</a><a class="item" href="/media/clip/${c.id}/vtt"><i data-lucide="captions"></i>Export VTT</a>` : ""}
        ${c.kind === "short" && c.status !== "candidate" ? `<div class="item" data-a="render"><i data-lucide="wand-2"></i>${c.video_url ? "Re-render" : "Render"}</div>` : ""}
        <div class="item" data-a="meta"><i data-lucide="file-json"></i>View metadata</div>
        ${c.video_url ? `<a class="item" href="/enhance?clip=${c.id}"><i data-lucide="sparkles"></i>Enhance</a><a class="item" href="/seo?clip=${c.id}"><i data-lucide="search-check"></i>SEO Studio</a><a class="item" href="/publish?clip=${c.id}"><i data-lucide="upload-cloud"></i>Schedule / Publish</a>` : ""}
        <div class="item" data-a="folder"><i data-lucide="folder-input"></i>Move to folder</div>
        <div class="item" data-a="archive"><i data-lucide="${c.status === "archived" ? "archive-restore" : "archive"}"></i>${c.status === "archived" ? "Restore" : "Archive"}</div>
        <div class="item danger" data-a="delete"><i data-lucide="trash-2"></i>Delete…</div></div>`);
      btn.parentElement.appendChild(m); E.icons(); setTimeout(() => document.addEventListener("click", () => m.remove(), { once: true }), 0);
      const act = (a, fn) => { const el = m.querySelector(`[data-a="${a}"]`); if (el) el.onclick = fn; };
      act("rename", async () => { const n = await E.prompt({ title: "Rename", label: "Title", value: c.title }); if (n) { await E.patch(`/api/clips/${c.id}`, { title: n }).catch(E.fail); load(); } });
      act("dup", async () => { try { await E.post(`/api/clips/${c.id}/duplicate`); E.toast("Duplicated as a draft", "success"); load(); } catch (e) { E.fail(e); } });
      act("render", async () => { try { await E.post("/api/shorts/generate", { clip_ids: [c.id] }); E.toast("Render started", "info"); load(); } catch (e) { E.fail(e); } });
      act("meta", () => E.modal({ title: "Metadata", size: "wide", body: `<dl class="kv"><dt>Source range</dt><dd>${fmt.durMs(c.start)} → ${fmt.durMs(c.end)}</dd><dt>Output</dt><dd>${h(JSON.stringify(c.output_meta || {}))}</dd><dt>Edit preset</dt><dd>${h((c.edit_spec || {}).preset || "—")}</dd><dt>SEO title</dt><dd>${h(((c.seo || {}).selected || {}).title || "—")}</dd><dt>SEO description</dt><dd style="white-space:pre-wrap">${h(((c.seo || {}).selected || {}).description || "—")}</dd><dt>Tags</dt><dd>${h((((c.seo || {}).selected || {}).tags || []).join(", ") || "—")}</dd><dt>Transcript</dt><dd>${h(c.transcript_text || "—")}</dd></dl>` }));
      act("folder", async () => { const f = await E.prompt({ title: "Move to folder", label: "Folder name (empty = none)", value: c.folder || "" }); if (f !== null) { await E.patch(`/api/clips/${c.id}`, { folder: f }).catch(E.fail); load(); } });
      act("archive", async () => { await E.patch(`/api/clips/${c.id}`, { archived: c.status !== "archived" }).catch(E.fail); load(); });
      act("delete", async () => { if (!(await E.confirm({ title: `Delete “${c.title}”?`, danger: true, confirmLabel: "Delete", html: true, message: `<p class="muted">Removes the rendered video, preview, thumbnail and caption files from this computer and deletes the clip record. The original source video is <b>not</b> deleted. Videos already on YouTube are not affected and their upload history is kept.</p>` }))) return;
        try { const r = await E.delete(`/api/clips/${c.id}`); E.toast(`Deleted (${r.files_removed} files)`, "success"); load(); } catch (e) { E.fail(e); } });
    }
    function updateBatch() { $("#batch").classList.toggle("hidden", !selected.size); $("#selCount").textContent = `${selected.size} selected`; }
    $$("#batch [data-b]").forEach((b) => (b.onclick = async () => {
      const action = b.dataset.b, ids = [...selected]; let folder;
      if (action === "delete" && !(await E.confirm({ title: `Delete ${ids.length} item(s)?`, danger: true, confirmLabel: "Delete", message: "Rendered files and records are removed from this computer. Source videos and YouTube uploads are not affected." }))) return;
      if (action === "folder") { folder = await E.prompt({ title: "Move to folder", label: "Folder name" }); if (folder === null) return; }
      try { await E.post("/api/library/batch", { ids, action, folder }); E.toast("Done", "success"); selected.clear(); load(); } catch (e) { E.fail(e); }
    }));
    $("#storageBtn").onclick = async () => {
      const s = await E.get("/api/library/storage");
      E.modal({ title: "Storage", size: "wide", body: `<p class="small muted">${h(s.path)} · ${fmt.bytes(s.total)} used · ${fmt.bytes(s.free)} free on disk</p><div class="bars mt">${Object.entries(s.folders).map(([k, v]) => `<div class="bar-row"><span>${h(k)}</span>${E.progress((100 * v) / Math.max(1, s.total))}<span class="num" style="width:70px">${fmt.bytes(v)}</span></div>`).join("")}</div>
        <div class="divider"></div><b>Cleanup</b><label class="check mt-s"><input type="checkbox" id="cTmp" checked> Temporary render folders</label><label class="check"><input type="checkbox" id="cPrev"> Preview renders</label><label class="check"><input type="checkbox" id="cOrph"> Orphaned render files not linked to any clip</label><p class="small faint mt-s">Originals, final Shorts and project data are never removed by cleanup.</p>`,
        actions: [{ label: "Close" }, { label: "Clean up", kind: "btn-primary", onClick: async ({ body }) => { const r = await E.post("/api/library/cleanup", { temporary: body.querySelector("#cTmp").checked, previews: body.querySelector("#cPrev").checked, orphans: body.querySelector("#cOrph").checked }); E.toast(`Removed ${r.removed} item(s)`, "success"); } }] });
    };
    load();
  };

  // ================================================================ JOBS
  E.pages.jobs = function () {
    let page = 1;
    $$("#tabs button").forEach((b) => (b.onclick = () => { $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b)); $("#jobsPane").classList.toggle("hidden", b.dataset.t !== "jobs"); $("#auditPane").classList.toggle("hidden", b.dataset.t !== "audit"); if (b.dataset.t === "audit") loadAudit(); }));
    $("#st").onchange = $("#ty").onchange = () => { page = 1; load(); };
    async function load() {
      const r = await E.get(`/api/jobs?page=${page}&status=${$("#st").value}&type=${$("#ty").value}`, undefined, { full: true });
      const rows = r.data, pages = Math.max(1, Math.ceil(r.total / r.per_page));
      $("#rows").innerHTML = rows.length ? rows.map((j) => {
        const dur = j.started_at && j.finished_at ? (new Date(j.finished_at) - new Date(j.started_at)) / 1000 : null;
        const active = ["queued", "processing", "validating", "paused"].includes(j.status);
        return `<tr><td class="mono">${j.id}</td><td>${h(fmt.title(j.type))}</td><td>${E.badge(j.status)}</td><td>${active ? E.progress(j.progress, j.status === "queued") : ""}<div class="small muted clamp2" title="${h(j.error || j.message || "")}">${h(j.error || j.message || "")}</div></td>
          <td class="small">${fmt.dt(j.created_at)}</td><td class="small">${dur != null ? fmt.dur(dur) : "—"}</td>
          <td><div class="row nowrap end"><button class="btn btn-sm btn-ghost" data-log="${j.id}" title="Log"><i data-lucide="scroll-text"></i></button>
            ${j.status === "processing" ? `<button class="btn btn-sm btn-ghost" data-pause="${j.id}" title="Pause"><i data-lucide="pause"></i></button>` : ""}${j.status === "paused" ? `<button class="btn btn-sm btn-ghost" data-resume="${j.id}" title="Resume"><i data-lucide="play"></i></button>` : ""}
            ${active ? `<button class="btn btn-sm btn-ghost" data-cancel="${j.id}" title="Cancel"><i data-lucide="x-circle"></i></button>` : ""}${["failed", "cancelled"].includes(j.status) ? `<button class="btn btn-sm" data-retry="${j.id}"><i data-lucide="rotate-ccw"></i>Retry</button>` : ""}</div></td></tr>`;
      }).join("") : `<tr><td colspan="7">${E.empty("activity", "No jobs", "Background jobs appear here as you work.")}</td></tr>`;
      $("#pager").innerHTML = `<button class="btn btn-sm" ${page <= 1 ? "disabled" : ""} id="pp">Prev</button><span class="small muted">Page ${page} of ${pages} · ${r.total} jobs</span><button class="btn btn-sm" ${page >= pages ? "disabled" : ""} id="np">Next</button>`;
      $("#pp").onclick = () => { page--; load(); }; $("#np").onclick = () => { page++; load(); };
      E.icons();
      const act = (attr, fn) => $$(`[data-${attr}]`).forEach((b) => (b.onclick = async () => { try { await fn(b.dataset[attr]); load(); } catch (e) { E.fail(e); } }));
      act("cancel", (id) => E.post(`/api/jobs/${id}/cancel`)); act("retry", (id) => E.post(`/api/jobs/${id}/retry`));
      act("pause", (id) => E.post(`/api/jobs/${id}/pause`)); act("resume", (id) => E.post(`/api/jobs/${id}/resume`));
      $$("[data-log]").forEach((b) => (b.onclick = async () => { const j = await E.get(`/api/jobs/${b.dataset.log}`); E.modal({ title: `Job #${j.id} · ${fmt.title(j.type)}`, size: "wide", body: `<div class="row mb">${E.badge(j.status)}<span class="small muted">${h(j.message || "")}</span></div>${j.error ? E.notice("danger", h(j.error)) : ""}<pre class="mono mt" style="white-space:pre-wrap;max-height:55vh;overflow:auto;background:var(--surface-2);padding:12px;border-radius:10px">${h(j.log || "No log output.")}</pre><details><summary class="small">Parameters & result</summary><pre class="mono">${h(JSON.stringify({ params: j.params, result: j.result }, null, 2))}</pre></details>` }); E.icons(); }));
    }
    async function loadAudit() {
      const a = await E.get("/api/audit?limit=200");
      $("#auditRows").innerHTML = a.length ? a.map((x) => `<tr><td class="small">${fmt.dt(x.created_at)}</td><td>${h(x.action)}</td><td class="small">${h(x.target)}</td><td>${E.badge(x.result === "ok" ? "completed" : x.result, x.result)}</td><td class="small muted">${h(x.details || "")}</td></tr>`).join("") : `<tr><td colspan="5" class="muted">No events yet.</td></tr>`;
    }
    load(); setInterval(() => { if (!$("#jobsPane").classList.contains("hidden")) load(); }, 4000);
  };
})();
