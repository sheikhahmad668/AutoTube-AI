/* ELEX core: API client, UI primitives, theme, notifications, job watcher. */
(function () {
  "use strict";
  const ELEX = (window.ELEX = { pages: {} });
  const csrf = () => document.querySelector('meta[name="csrf-token"]').content;

  // ---------------------------------------------------------------- utils
  const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  ELEX.h = h;
  ELEX.$ = (sel, root = document) => root.querySelector(sel);
  ELEX.$$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  ELEX.el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  ELEX.icons = () => { if (window.lucide) window.lucide.createIcons({ attrs: { "stroke-width": 1.8 } }); };
  ELEX.debounce = (fn, ms = 350) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
  ELEX.qs = (k) => new URLSearchParams(location.search).get(k);

  const fmt = (ELEX.fmt = {
    dur(s) { if (s == null || isNaN(s)) return "—"; s = Math.max(0, s); const h_ = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
      return h_ ? `${h_}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`; },
    durMs(s) { if (s == null) return "—"; const m = Math.floor(s / 60), sec = (s % 60).toFixed(1); return `${m}:${sec.padStart(4, "0")}`; },
    bytes(b) { if (b == null) return "—"; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; } return `${b.toFixed(i ? 1 : 0)} ${u[i]}`; },
    num(n) { if (n == null || n === "") return "—"; n = Number(n); if (Math.abs(n) >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
      if (Math.abs(n) >= 1e4) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "K"; return n.toLocaleString(); },
    full(n) { return n == null ? "—" : Number(n).toLocaleString(); },
    date(iso) { if (!iso) return "—"; const d = new Date(iso); return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }); },
    dt(iso) { if (!iso) return "—"; const d = new Date(iso); return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); },
    dtTz(iso, tz) { if (!iso) return "—"; try { return new Date(iso).toLocaleString(undefined, { timeZone: tz, month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }) + ` (${tz})`; } catch (e) { return fmt.dt(iso); } },
    ago(iso) { if (!iso) return "—"; const s = (Date.now() - new Date(iso).getTime()) / 1000; if (s < 0) return "in " + fmt.until(iso);
      if (s < 60) return "just now"; if (s < 3600) return `${Math.floor(s / 60)}m ago`; if (s < 86400) return `${Math.floor(s / 3600)}h ago`; if (s < 86400 * 30) return `${Math.floor(s / 86400)}d ago`; return fmt.date(iso); },
    until(iso) { const s = (new Date(iso).getTime() - Date.now()) / 1000; if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`; if (s < 86400) return `${Math.round(s / 3600)}h`; return `${Math.round(s / 86400)}d`; },
    pct(v, d = 1) { return v == null ? "—" : `${Number(v).toFixed(d)}%`; },
    title(s) { return String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()); },
  });

  // ---------------------------------------------------------------- API
  ELEX.api = async function (method, url, body, opts = {}) {
    const init = { method, headers: { "X-ELEX-CSRF": csrf(), Accept: "application/json" }, credentials: "same-origin" };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(url, init); } catch (e) { throw Object.assign(new Error("Can't reach the ELEX server. Is it still running?"), { code: "network" }); }
    const ct = res.headers.get("content-type") || "";
    if (!ct.includes("json")) { if (!res.ok) throw new Error(`Request failed (${res.status})`); return opts.raw ? res : await res.text(); }
    const js = await res.json();
    if (!res.ok || js.ok === false) {
      const err = new Error((js.error && js.error.message) || `Request failed (${res.status})`);
      err.code = js.error && js.error.code; err.status = res.status; throw err;
    }
    return opts.full ? js : js.data;
  };
  ["get", "post", "put", "patch", "delete"].forEach((m) => (ELEX[m] = (u, b, o) => ELEX.api(m.toUpperCase(), u, b, o)));

  ELEX.upload = function (url, formData, onProgress) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", url); x.setRequestHeader("X-ELEX-CSRF", csrf());
      x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded, e.total);
      x.onload = () => { let js = {}; try { js = JSON.parse(x.responseText); } catch (e) {}
        if (x.status >= 200 && x.status < 300 && js.ok !== false) resolve(js.data); else reject(new Error((js.error && js.error.message) || `Upload failed (${x.status})`)); };
      x.onerror = () => reject(new Error("Network error during upload."));
      x.send(formData);
    });
  };

  // ---------------------------------------------------------------- toasts / modals
  const TOAST_IC = { success: "check-circle-2", error: "alert-octagon", info: "info", warning: "alert-triangle" };
  ELEX.toast = function (msg, type = "info", ms = 4800) {
    const t = ELEX.el(`<div class="toast ${type}"><i data-lucide="${TOAST_IC[type] || "info"}"></i><div class="grow">${h(msg)}</div></div>`);
    ELEX.$("#toasts").appendChild(t); ELEX.icons();
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 320); }, type === "error" ? ms + 3000 : ms);
  };
  ELEX.fail = (e) => ELEX.toast(e && e.message ? e.message : String(e), "error");

  ELEX.modal = function ({ title, body = "", actions = [], size = "", onClose } = {}) {
    const back = ELEX.el(`<div class="modal-back" role="dialog" aria-modal="true"><div class="modal ${size}">
      <div class="modal-head"><h2>${h(title || "")}</h2><button class="btn btn-ghost btn-icon btn-sm" data-close aria-label="Close"><i data-lucide="x"></i></button></div>
      <div class="modal-body"></div>${actions.length ? '<div class="modal-foot"></div>' : ""}</div></div>`);
    const bodyEl = back.querySelector(".modal-body");
    if (typeof body === "string") bodyEl.innerHTML = body; else bodyEl.appendChild(body);
    const close = () => { back.remove(); document.removeEventListener("keydown", esc); onClose && onClose(); };
    const esc = (e) => e.key === "Escape" && close();
    document.addEventListener("keydown", esc);
    back.addEventListener("mousedown", (e) => e.target === back && close());
    back.querySelector("[data-close]").onclick = close;
    const foot = back.querySelector(".modal-foot");
    actions.forEach((a) => {
      const b = ELEX.el(`<button class="btn ${a.kind || ""}">${a.icon ? `<i data-lucide="${a.icon}"></i>` : ""}${h(a.label)}</button>`);
      b.onclick = async () => { if (!a.onClick) return close(); b.classList.add("loading");
        try { const r = await a.onClick({ close, body: bodyEl, button: b }); if (r !== false) close(); } catch (e) { ELEX.fail(e); } finally { b.classList.remove("loading"); } };
      foot.appendChild(b);
    });
    document.body.appendChild(back); ELEX.icons();
    return { close, body: bodyEl, el: back };
  };

  ELEX.confirm = function ({ title = "Are you sure?", message = "", confirmLabel = "Confirm", danger = false, html = false }) {
    return new Promise((resolve) => {
      let done = false;
      ELEX.modal({ title, body: html ? message : `<p class="muted">${h(message)}</p>`, onClose: () => !done && resolve(false),
        actions: [{ label: "Cancel", onClick: () => { done = true; resolve(false); } },
                  { label: confirmLabel, kind: danger ? "btn-danger" : "btn-primary", onClick: ({ body }) => { done = true; resolve(body); } }] });
    });
  };

  ELEX.prompt = function ({ title, label, value = "", placeholder = "" }) {
    return new Promise((resolve) => {
      let done = false;
      const m = ELEX.modal({ title, body: `<label class="field">${h(label)}<input type="text" id="promptVal" value="${h(value)}" placeholder="${h(placeholder)}"></label>`,
        onClose: () => !done && resolve(null),
        actions: [{ label: "Cancel", onClick: () => { done = true; resolve(null); } },
                  { label: "Save", kind: "btn-primary", onClick: ({ body }) => { done = true; resolve(body.querySelector("#promptVal").value); } }] });
      setTimeout(() => m.body.querySelector("input").focus(), 50);
    });
  };

  ELEX.busy = async function (btn, fn) {
    if (btn) { btn.classList.add("loading"); btn.disabled = true; }
    try { return await fn(); } catch (e) { ELEX.fail(e); throw e; } finally { if (btn) { btn.classList.remove("loading"); btn.disabled = false; } }
  };

  // ---------------------------------------------------------------- small renderers
  const STATUS = {
    completed: "b-success", ready: "b-success", published: "b-success", uploaded: "b-success", connected: "b-success",
    scheduled: "b-accent", queued: "b-info", draft: "", candidate: "", awaiting_approval: "b-warn", waiting_approval: "b-warn",
    processing: "b-info b-live", rendering: "b-info b-live", uploading: "b-info b-live", validating: "b-info b-live", importing: "b-info b-live", downloading: "b-info b-live",
    paused: "b-warn", failed: "b-danger", cancelled: "", expired: "b-danger", archived: "", revoked: "b-danger",
  };
  ELEX.badge = (s, label) => `<span class="badge ${STATUS[s] ?? ""}">${h(label || fmt.title(s || "unknown"))}</span>`;
  ELEX.empty = (icon, title, text, action = "") => `<div class="empty"><div class="ic"><i data-lucide="${icon}"></i></div><h3>${h(title)}</h3><p>${h(text)}</p>${action ? `<div class="mt">${action}</div>` : ""}</div>`;
  ELEX.skeleton = (n = 3, hgt = 64) => Array.from({ length: n }, () => `<div class="skeleton" style="height:${hgt}px;margin-bottom:10px"></div>`).join("");
  ELEX.progress = (pct, indet) => `<div class="progress ${indet ? "indeterminate" : ""}"><i style="width:${Math.max(2, pct || 0)}%"></i></div>`;
  ELEX.scoreRing = (v, label = "") => `<div class="score-ring" style="--v:${Math.round(v || 0)}" title="${h(label)}"><b>${v == null ? "—" : Math.round(v)}</b></div>`;
  ELEX.notice = (type, text, icon) => `<div class="notice ${type}"><i data-lucide="${icon || { info: "info", warn: "alert-triangle", danger: "alert-octagon", success: "check-circle-2" }[type]}"></i><div>${text}</div></div>`;
  ELEX.thumb = (url, opts = {}) => `<div class="thumb ${opts.vertical ? "v" : ""}">${url ? `<img src="${h(url)}" alt="" loading="lazy">` : `<div class="ph"><i data-lucide="${opts.icon || "film"}"></i></div>`}${opts.dur != null ? `<span class="dur">${fmt.dur(opts.dur)}</span>` : ""}${opts.tl ? `<div class="tl">${opts.tl}</div>` : ""}</div>`;
  ELEX.copy = async (text) => { try { await navigator.clipboard.writeText(text); ELEX.toast("Copied to clipboard", "success", 2000); } catch (e) { ELEX.toast("Copy failed — select and copy manually.", "error"); } };
  ELEX.options = (arr, sel) => arr.map((o) => { const [v, l] = Array.isArray(o) ? o : [o.value ?? o.key ?? o.id ?? o, o.label ?? o.title ?? o.name ?? o]; return `<option value="${h(v)}" ${String(v) === String(sel) ? "selected" : ""}>${h(l)}</option>`; }).join("");

  // ---------------------------------------------------------------- job watcher
  const watched = new Map(); let watchTimer = null;
  ELEX.watchJob = function (jobId, onUpdate) {
    if (!jobId) return;
    const set = watched.get(jobId) || []; set.push(onUpdate); watched.set(jobId, set);
    if (!watchTimer) watchTimer = setInterval(pollJobs, 1500);
    pollJobs();
  };
  async function pollJobs() {
    if (!watched.size) { clearInterval(watchTimer); watchTimer = null; return; }
    let data; try { data = await ELEX.post("/api/jobs/batch-status", { ids: [...watched.keys()] }); } catch (e) { return; }
    for (const [id, cbs] of watched) {
      const j = data[id]; if (!j) continue;
      cbs.forEach((cb) => { try { cb(j); } catch (e) { console.error(e); } });
      if (["completed", "failed", "cancelled", "waiting_approval"].includes(j.status)) watched.delete(Number(id));
    }
  }
  ELEX.jobCard = (j) => `<div class="col" style="gap:6px"><div class="row between"><b>${h(fmt.title(j.type))} #${j.id}</b>${ELEX.badge(j.status)}</div>
    ${["queued", "processing", "validating", "paused"].includes(j.status) ? ELEX.progress(j.progress, j.status === "queued" || (j.progress || 0) < 1) : ""}
    <div class="small muted">${h(j.error || j.message || "")}</div></div>`;

  // ---------------------------------------------------------------- shell
  function setupShell() {
    const app = ELEX.$("#app");
    if (document.documentElement.classList.contains("sb-collapsed") && innerWidth > 860) app.classList.add("collapsed");
    ELEX.$("#collapseBtn").onclick = () => { app.classList.toggle("collapsed"); try { localStorage.setItem("elex-sidebar", app.classList.contains("collapsed") ? "collapsed" : "open"); } catch (e) {} };
    ELEX.$("#menuBtn").onclick = (e) => { e.stopPropagation(); app.classList.toggle("mobile-open"); };
    document.addEventListener("click", (e) => { if (innerWidth <= 860 && !e.target.closest(".sidebar")) app.classList.remove("mobile-open"); });
    ELEX.$("#themeBtn").onclick = () => {
      const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = t; try { localStorage.setItem("elex-theme", t); } catch (e) {}
      ELEX.put("/api/settings", { theme: t }).catch(() => {}); document.dispatchEvent(new CustomEvent("elex:theme"));
    };
    // dropdown toggles
    const toggle = (btn, menu, onOpen) => { ELEX.$(btn).onclick = (e) => { e.stopPropagation(); const m = ELEX.$(menu); const was = m.classList.contains("hidden");
      ELEX.$$(".dropdown").forEach((d) => d.classList.add("hidden")); if (was) { m.classList.remove("hidden"); onOpen && onOpen(m); } }; };
    document.addEventListener("click", (e) => { if (!e.target.closest(".dropdown")) ELEX.$$(".topbar .dropdown").forEach((d) => d.classList.add("hidden")); });
    toggle("#bellBtn", "#bellMenu", renderBell);
    toggle("#acctBtn", "#acctMenu", renderAccount);
    // search
    const sIn = ELEX.$("#globalSearch"), sOut = ELEX.$("#searchResults");
    sIn.addEventListener("input", ELEX.debounce(async () => {
      const q = sIn.value.trim(); if (q.length < 2) return sOut.classList.add("hidden");
      try { const r = await ELEX.get(`/api/search?q=${encodeURIComponent(q)}`);
        sOut.innerHTML = r.length ? r.map((x) => `<a class="item" href="${h(x.link)}"><span class="badge plain">${h(x.type)}</span><span class="ellipsis">${h(x.title)}</span></a>`).join("") : `<div class="item muted">No matches</div>`;
        sOut.classList.remove("hidden"); } catch (e) {}
    }, 250));
    sIn.addEventListener("blur", () => setTimeout(() => sOut.classList.add("hidden"), 200));
    refreshBell(); setInterval(refreshBell, 20000);
    loadAccount();
  }
  let notifs = [];
  async function refreshBell() {
    try { const r = await ELEX.get("/api/notifications", undefined, { full: true }); notifs = r.data;
      const c = ELEX.$("#bellCount"); c.textContent = r.unread > 9 ? "9+" : r.unread; c.classList.toggle("hidden", !r.unread); } catch (e) {}
  }
  function renderBell(m) {
    const ic = { success: "check-circle-2", error: "alert-octagon", warning: "alert-triangle", info: "bell" };
    m.innerHTML = `<div class="row between" style="padding:6px 8px"><b>Notifications</b><button class="btn btn-ghost btn-sm" id="markRead">Mark all read</button></div>` +
      (notifs.length ? notifs.map((n) => `<a class="item" href="${h(n.link || "#")}" style="align-items:flex-start;${n.read ? "opacity:.6" : ""}"><i data-lucide="${ic[n.level] || "bell"}"></i><div class="grow"><div style="white-space:normal">${h(n.message)}</div><div class="small faint">${fmt.ago(n.created_at)}</div></div></a>`).join("")
        : `<div class="empty"><p>No notifications yet.</p></div>`);
    ELEX.icons();
    m.querySelector("#markRead").onclick = async (e) => { e.stopPropagation(); await ELEX.post("/api/notifications/read", {}); refreshBell().then(() => renderBell(m)); };
  }
  let channels = [];
  async function loadAccount() {
    try { channels = await ELEX.get("/api/youtube/channels"); } catch (e) { channels = []; }
    ELEX.channels = channels;
    const a = channels.find((c) => c.is_active) || channels[0];
    ELEX.$("#acctName").textContent = a ? a.title : "Connect channel";
    const av = ELEX.$("#acctAvatar");
    if (a && a.thumbnail) { av.src = a.thumbnail; av.style.display = ""; } else av.style.display = "none";
    document.dispatchEvent(new CustomEvent("elex:channels", { detail: channels }));
  }
  ELEX.reloadAccount = loadAccount;
  function renderAccount(m) {
    m.innerHTML = (channels.length ? channels.map((c) => `<div class="item" data-ch="${c.id}"><img class="avatar" style="width:26px;height:26px" src="${h(c.thumbnail || "")}" alt=""><div class="grow"><div class="ellipsis">${h(c.title)}</div><div class="small faint">${c.status === "connected" ? (c.is_active ? "Active channel" : "Switch to this channel") : "Needs reconnect"}</div></div>${c.is_active ? '<i data-lucide="check"></i>' : ""}</div>`).join("") + '<div class="divider" style="margin:6px 0"></div>' : "") +
      `<a class="item" href="/settings#youtube"><i data-lucide="plus-circle"></i>Connect YouTube channel</a><a class="item" href="/settings"><i data-lucide="settings"></i>Settings</a><a class="item" href="/settings#diagnostics"><i data-lucide="stethoscope"></i>Diagnostics</a>`;
    ELEX.icons();
    m.querySelectorAll("[data-ch]").forEach((el) => el.onclick = async () => { try { await ELEX.post(`/api/youtube/channels/${el.dataset.ch}/activate`); ELEX.toast("Active channel switched", "success"); loadAccount(); m.classList.add("hidden"); } catch (e) { ELEX.fail(e); } });
  }

  // ---------------------------------------------------------------- charts
  ELEX.chartColors = () => { const cs = getComputedStyle(document.documentElement);
    return { text: cs.getPropertyValue("--muted").trim(), grid: cs.getPropertyValue("--border").trim(), accent: "#8B5CF6", blue: "#5B7CFA", cyan: "#22D3EE", green: "#34D399", red: "#F87171", amber: "#FBBF24",
      palette: ["#8B5CF6", "#22D3EE", "#5B7CFA", "#34D399", "#FBBF24", "#F87171", "#F472B6", "#A3E635", "#FB923C", "#94A3B8"] }; };
  ELEX.chart = function (canvas, config) {
    if (!window.Chart) { canvas.parentElement.innerHTML = '<p class="muted small">Charts library could not load (offline?).</p>'; return null; }
    const c = ELEX.chartColors();
    Chart.defaults.color = c.text; Chart.defaults.font.family = "Inter, system-ui, sans-serif"; Chart.defaults.borderColor = c.grid;
    if (canvas._chart) canvas._chart.destroy();
    config.options = Object.assign({ responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { boxWidth: 10, boxHeight: 10, usePointStyle: true } } } }, config.options || {});
    canvas._chart = new Chart(canvas, config); return canvas._chart;
  };
  ELEX.gradientFill = (ctx, color) => { const g = ctx.createLinearGradient(0, 0, 0, 260); g.addColorStop(0, color + "55"); g.addColorStop(1, color + "00"); return g; };

  // ---------------------------------------------------------------- boot
  ELEX.boot = function (page) {
    setupShell();
    const fn = ELEX.pages[page];
    if (fn) { try { fn(window.ELEX_CTX || {}); } catch (e) { console.error(e); ELEX.fail(e); } }
    ELEX.icons();
    // lucide loads deferred; re-run once it's ready
    const t = setInterval(() => { if (window.lucide) { ELEX.icons(); clearInterval(t); } }, 150);
    setTimeout(() => clearInterval(t), 8000);
  };
})();
