/* NYXPULL interface logic.
 *
 * Runs in two places:
 *  - desktop: inside pywebview, with the Python bridge at window.pywebview.api
 *    (see desktop/bridge.py). Python sends events through NYX.emit(name, data).
 *  - web (GitHub Pages): no bridge. The landing page is shown, and the app
 *    screen works as a preview that points to the desktop app for downloads.
 *
 * Every visible text comes from i18n/<lang>.json (data-t attributes or t()).
 */
"use strict";

const LANGS = ["en", "tr", "de", "es"];
const VIDEO_QUALITIES = ["quality_best", "quality_2160", "quality_1440", "quality_1080", "quality_720", "quality_480", "quality_360", "quality_240", "quality_144"];
const AUDIO_QUALITIES = ["audio_best", "audio_320", "audio_256", "audio_192", "audio_128", "audio_64", "audio_32"];
const VIDEO_FORMATS = ["MP4", "MKV", "WEBM", "AVI"];
const AUDIO_FORMATS = ["MP3", "M4A", "WAV", "FLAC", "OPUS"];
const SPONSOR_MODES = ["off", "mark", "remove"];
const DIRECT_MEDIA = /\.(mp4|m4v|webm|mkv|mov|mp3|m4a|aac|ogg|opus|flac|wav)(\?|#|$)/i;
const URL_RE = /https?:\/\/[^\s,]+/g;
const RELEASES = "https://github.com/Polinzfr/NYXPULL/releases";
const REPO = "https://github.com/Polinzfr/NYXPULL";
const SAT_SLOTS = [["-34px", "14px"], ["300px", "70px"], ["-14px", "300px"], ["296px", "262px"]];

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/** Small element builder: h("div", {class: "x", onclick: fn}, "text", child). */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
    else if (value === true) el.setAttribute(key, "");
    else el.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/* ------------------------------------------------------------------ */
/* Events from Python                                                  */
/* ------------------------------------------------------------------ */
const NYX = {
  handlers: {},
  on(name, fn) { (this.handlers[name] ||= []).push(fn); },
  emit(name, data) { (this.handlers[name] || []).forEach((fn) => { try { fn(data); } catch (e) { console.error(e); } }); },
};
window.NYX = NYX;

/* ------------------------------------------------------------------ */
/* State                                                               */
/* ------------------------------------------------------------------ */
const S = {
  desktop: false,
  boot: null,          // get_state() result (desktop)
  settings: {},
  lang: "en",
  dict: {},
  en: {},
  tasks: new Map(),
  kind: "video",
  format: "MP4",
  quality: "quality_best",
  sponsor: "off",
  metadata: false,
  subtitles: false,
  trim: false,
  info: null,           // last analysis result
  view: "pull",
};

const api = (name, ...args) => window.pywebview.api[name](...args);

/* ------------------------------------------------------------------ */
/* Translations                                                        */
/* ------------------------------------------------------------------ */
async function loadDict(lang) {
  const res = await fetch(`i18n/${lang}.json`, { cache: "no-cache" });
  if (!res.ok) throw new Error(`i18n ${lang}: ${res.status}`);
  return res.json();
}

function t(key, params) {
  let text = S.dict[key] ?? S.en[key] ?? key;
  if (params) text = text.replace(/\{(\w+)\}/g, (m, name) => (name in params ? params[name] : m));
  return text;
}

function errorText(key, params, fallback) {
  if (key && (S.dict[key] || S.en[key])) return t(key, params || {});
  return fallback || t("nx_error_generic");
}

async function setLang(lang, save = true) {
  if (!LANGS.includes(lang)) lang = "en";
  try {
    S.dict = await loadDict(lang);
  } catch (e) {
    console.error(e);
    S.dict = S.en;
    lang = "en";
  }
  S.lang = lang;
  document.documentElement.lang = lang;
  applyTexts();
  if (save) {
    if (S.desktop) await saveSetting({ language: lang }, false);
    else try { localStorage.setItem("nyx-lang", lang); } catch (_) { /* private mode */ }
  }
}

function applyTexts(root = document) {
  $$("[data-t]", root).forEach((el) => { el.textContent = t(el.dataset.t); });
  $$(".lang-toggle").forEach((btn) => {
    btn.replaceChildren(...LANGS.map((code, i) => [i ? " · " : "", code === S.lang ? h("b", { class: "accent" }, code.toUpperCase()) : code.toUpperCase()]).flat());
  });
  const link = $("#link");
  if (link) link.placeholder = t("nx_link_placeholder");
  const search = $("#archive-search");
  if (search) search.placeholder = t("nx_search");
  if ($("#app") && !$("#app").hidden) renderAll();
}

function nextLang() {
  const i = LANGS.indexOf(S.lang);
  setLang(LANGS[(i + 1) % LANGS.length]);
}

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */
function fmtDuration(sec) {
  if (sec === null || sec === undefined || sec === "") return "";
  sec = Math.max(0, Math.round(Number(sec)));
  const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
  const p = (n) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${mm}:${p(ss)}`;
}

function fmtCount(n) {
  if (n === null || n === undefined) return "";
  try { return new Intl.NumberFormat(S.lang, { notation: "compact" }).format(n); } catch (_) { return String(n); }
}

function fmtDate(iso) {
  try { return new Intl.DateTimeFormat(S.lang, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso)); } catch (_) { return iso || ""; }
}

function findUrls(text) {
  return [...new Set((text || "").match(URL_RE) || [])];
}

function thumb(src, cls = "thumb") {
  return src ? h("img", { class: cls, src, alt: "", loading: "lazy", referrerpolicy: "no-referrer", onerror: (e) => { e.target.style.visibility = "hidden"; } })
             : h("div", { class: cls });
}

let toastTimer = null;
function toast(message, { bad = false, actions = [], ms = 3600 } = {}) {
  const el = $("#toast");
  el.replaceChildren(h("span", {}, message), ...actions.map(([label, fn]) =>
    h("button", { class: "chip-btn", type: "button", onclick: () => { hideToast(); fn(); } }, label)));
  el.classList.toggle("bad", bad);
  el.hidden = false;
  clearTimeout(toastTimer);
  if (ms) toastTimer = setTimeout(hideToast, ms);
}
function hideToast() { $("#toast").hidden = true; }

function openExternal(url) {
  if (S.desktop) api("open_url", url);
  else window.open(url, "_blank", "noopener");
}

/* ------------------------------------------------------------------ */
/* Screens: intro, boot, app                                           */
/* ------------------------------------------------------------------ */
function show(id) {
  ["intro", "boot", "app"].forEach((name) => { $("#" + name).hidden = name !== id; });
}

function buildIntro() {
  const heights = [30, 55, 40, 70, 90, 60, 45, 80, 100, 75, 50, 65, 85, 95, 70, 40, 60, 88, 72, 50, 35, 62, 78, 92, 58, 44, 68, 38];
  $(".bars").replaceChildren(...heights.map((v, i) => h("i", { style: { height: v + "%", animationDelay: `-${(i * 0.11).toFixed(2)}s` } })));
  const intro = $("#intro");
  intro.addEventListener("mousemove", (e) => {
    const lens = $(".lens");
    lens.style.setProperty("--x", (e.clientX / innerWidth) * 100 + "%");
    lens.style.setProperty("--y", (e.clientY / innerHeight) * 100 + "%");
    const crt = $("#crt");
    const rx = 6 - (e.clientY / innerHeight - 0.5) * 6, ry = -8 + (e.clientX / innerWidth - 0.5) * 10;
    crt.style.transform = `perspective(1200px) rotateX(${rx}deg) rotateY(${ry}deg)`;
  });
  $("#enter-btn").addEventListener("click", () => enterApp());
  // Drop a link on the screen: open the studio with it.
  const crt = $("#crt");
  crt.addEventListener("dragover", (e) => { e.preventDefault(); crt.classList.add("drag"); });
  crt.addEventListener("dragleave", () => crt.classList.remove("drag"));
  crt.addEventListener("drop", (e) => {
    e.preventDefault();
    crt.classList.remove("drag");
    const text = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
    enterApp(text);
  });
  // Highlight the section in view on the side menu.
  const links = $$(".side-nav a");
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      links.forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + entry.target.id));
    });
  }, { root: intro, threshold: 0.4 });
  ["intro-top", "how", "compare", "faq", "get"].forEach((id) => observer.observe($("#" + id)));
}

function enterApp(pendingText) {
  runBoot(() => {
    showApp();
    if (pendingText) { $("#link").value = pendingText.trim(); submitLink(); }
    else if (!tourDone()) startTour();
  });
}

function runBoot(done) {
  const boot = $("#boot");
  const checks = $("#boot-checks");
  if (S.desktop) {
    const engine = `${t("nx_engine")} ${S.boot.engine ? "OK" : t("nx_boot_missing")}`;
    const ffmpeg = `FFMPEG ${S.boot.ffmpeg ? "OK" : t("nx_boot_missing")}`;
    checks.textContent = `${engine} · ${ffmpeg}`;
  } else {
    checks.textContent = t("nx_web_mode");
  }
  show("boot");
  // Restart the CSS animations each time the boot screen is shown.
  $$("#boot .tv, #boot .fill").forEach((el) => { el.style.animation = "none"; void el.offsetWidth; el.style.animation = ""; });
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    boot.classList.add("out");
    setTimeout(() => { boot.classList.remove("out"); done(); }, 420);
  };
  boot.onclick = finish;
  setTimeout(finish, 2300);
}

function showApp() {
  show("app");
  document.body.classList.toggle("web", !S.desktop);
  renderAll();
  setView(S.view);
  $("#link").focus();
}

/* ------------------------------------------------------------------ */
/* App: navigation and status                                          */
/* ------------------------------------------------------------------ */
function setView(name) {
  S.view = name;
  $$(".tile").forEach((tile) => {
    const on = tile.dataset.view === name;
    tile.classList.toggle("on", on);
    tile.setAttribute("aria-current", on ? "page" : "false");
  });
  $$(".view").forEach((v) => { v.hidden = v.id !== "view-" + name; });
  if (name === "archive") renderArchive();
  if (name === "settings") renderSettings();
  if (name === "orbit") renderOrbit();
  if (name === "lab") {
    import("./lab.js").then((lab) => lab.mount()).catch((e) => { console.error(e); toast(t("nx_lab_failed")); });
  }
}

function activeTasks() {
  return [...S.tasks.values()].filter((task) => ["pending", "running", "paused"].includes(task.status));
}

function renderStatus() {
  const engine = $("#status-engine");
  if (S.desktop) {
    engine.replaceChildren(h("span", { class: "live" }, "● "), `${t("nx_engine")} ${S.boot.engine || "?"} · `, h("span", { class: "live" }, t("nx_live")));
  } else {
    engine.textContent = "● " + t("nx_web_mode");
  }
  const active = activeTasks();
  const speed = active.map((task) => task.status === "running" ? task.speed : "").filter((s) => s && s !== "—");
  $("#status-orbit").textContent = t("nx_in_orbit", { count: active.length }) + (speed.length === 1 ? ` · ${speed[0]}` : "");
  const badge = $("#orbit-badge");
  badge.hidden = !active.length;
  badge.textContent = active.length;
}

function renderAll() {
  renderStatus();
  renderChips();
  renderSats();
  if (S.info) renderResult(S.info);
  if (S.view === "orbit") renderOrbit();
  if (S.view === "archive") renderArchive();
  if (S.view === "settings") renderSettings();
}

/* ------------------------------------------------------------------ */
/* Pull screen                                                         */
/* ------------------------------------------------------------------ */
function chip(label, pressed, onclick, cls = "chip") {
  return h("button", { class: cls, type: "button", "aria-pressed": String(!!pressed), onclick }, label);
}

function setKind(kind) {
  S.kind = kind;
  const isVideo = kind === "video";
  const formats = isVideo ? VIDEO_FORMATS : AUDIO_FORMATS;
  const def = S.settings.default_format;
  S.format = formats.includes(def) ? def : formats[0];
  S.quality = isVideo ? (S.settings.default_quality_key || "quality_best") : (S.settings.default_audio_quality_key || "audio_best");
  if (!(isVideo ? VIDEO_QUALITIES : AUDIO_QUALITIES).includes(S.quality)) S.quality = isVideo ? "quality_best" : "audio_best";
  renderChips();
}

function renderChips() {
  const isVideo = S.kind === "video";
  $("#chips-kind").replaceChildren(
    chip(t("nx_video"), isVideo, () => setKind("video"), "chip kind"),
    chip(t("nx_audio"), !isVideo, () => setKind("audio"), "chip kind"),
  );
  $("#chips-format").replaceChildren(...(isVideo ? VIDEO_FORMATS : AUDIO_FORMATS).map((f) =>
    chip(f, S.format === f, () => { S.format = f; renderChips(); })));
  $("#chips-quality").replaceChildren(...(isVideo ? VIDEO_QUALITIES : AUDIO_QUALITIES).map((q) =>
    chip(t(q), S.quality === q, () => { S.quality = q; renderChips(); })));
  const sponsorLabel = t("nx_sponsor_" + S.sponsor);
  $("#chips-extra").replaceChildren(
    chip("✂ " + t("nx_trim"), S.trim, () => { S.trim = !S.trim; $("#trim").hidden = !S.trim; renderChips(); }),
    chip(sponsorLabel, S.sponsor !== "off", () => {
      S.sponsor = SPONSOR_MODES[(SPONSOR_MODES.indexOf(S.sponsor) + 1) % SPONSOR_MODES.length];
      renderChips();
      if (S.desktop) saveSetting({ sponsorblock: S.sponsor }, false);
    }),
    chip(t("nx_metadata"), S.metadata, () => {
      S.metadata = !S.metadata;
      renderChips();
      if (S.desktop) saveSetting({ embed_metadata: S.metadata }, false);
    }),
    chip(t("nx_subtitles"), S.subtitles, () => { S.subtitles = !S.subtitles; renderChips(); }),
  );
  $("#trim").hidden = !S.trim;
}

function options() {
  return {
    format: S.format,
    quality: S.quality,
    sponsorblock: S.sponsor,
    metadata: S.metadata,
    subtitles: S.subtitles,
    trim_start: S.trim ? $("#trim-start").value : "",
    trim_end: S.trim ? $("#trim-end").value : "",
  };
}

async function submitLink() {
  const raw = $("#link").value.trim();
  if (!raw) { $("#link").focus(); return; }
  const urls = findUrls(raw);
  if (!urls.length) { showResultError(t("err_enter_valid_link")); return; }
  if (urls.length > 1) { renderResult({ kind: "batch", urls }); return; }
  const url = urls[0];
  if (!S.desktop) { renderResult({ kind: "web", url }); return; }

  const btn = $("#pull-btn");
  btn.disabled = true;
  $("#portal").classList.add("busy");
  const result = $("#result");
  result.hidden = false;
  result.replaceChildren(h("div", { class: "mono label accent-2" }, t("nx_analyzing")));
  try {
    const res = await api("analyze", url);
    if (!res.ok) { showResultError(errorText(res.error_key, res.error_params, res.error)); return; }
    S.info = res.info;
    renderResult(res.info);
  } catch (e) {
    showResultError(String(e));
  } finally {
    btn.disabled = false;
    $("#portal").classList.remove("busy");
  }
}

function showResultError(message) {
  S.info = null;
  const result = $("#result");
  result.hidden = false;
  result.replaceChildren(h("div", { class: "err" }, message));
}

async function enqueue(items) {
  const res = await api("enqueue", items, options());
  if (!res.ok) { toast(errorText(res.error_key, res.error_params, res.error), { bad: true }); return false; }
  toast(res.ids.length > 1 ? t("nx_added_many", { count: res.ids.length }) : t("nx_added"), {
    actions: [[t("nx_menu_orbit"), () => setView("orbit")]],
  });
  return true;
}

/* Brief "added" confirmation; the button stays usable so the same link can
   be downloaded again with other options. */
function flashAdded(btn, label) {
  clearTimeout(btn._flash);
  btn.classList.add("added");
  btn.textContent = "✓ " + t("nx_added");
  btn._flash = setTimeout(() => { btn.classList.remove("added"); btn.textContent = label; }, 1600);
}

function renderResult(info) {
  const result = $("#result");
  result.hidden = false;
  if (info.kind === "video") {
    // A Spotify song is audio: switch once (the user can switch back).
    if (info.tags && S.kind !== "audio") setKind("audio");
    const meta = [info.channel, fmtDuration(info.duration), info.platform, info.views ? t("nx_channel_views", { views: fmtCount(info.views) }) : ""].filter(Boolean).join(" · ");
    const go = h("button", { class: "go", type: "button", disabled: info.error ? true : null, onclick: async () => {
      go.disabled = true;
      const ok = await enqueue([{ url: info.url, title: info.title, thumbnail: info.thumbnail, platform: info.platform,
        filename: info.tags ? info.title : undefined, tags: info.tags || undefined }]);
      go.disabled = false;
      if (ok) flashAdded(go, t("nx_download"));
    } }, t("nx_download"));
    result.replaceChildren(h("div", { class: "card" },
      thumb(info.thumbnail, ""),
      h("div", { class: "info" }, h("div", { class: "ttl" }, info.title), h("div", { class: "mono small muted" }, meta),
        info.error ? h("div", { class: "err small" }, info.error) : null,
        info.tags ? h("div", { class: "muted small" }, t("nx_spotify_note")) : null),
      go));
    return;
  }
  if (info.kind === "playlist") {
    // Spotify lists are songs: switch to audio once (the user can switch back).
    if (info.source === "spotify" && S.kind !== "audio") setKind("audio");
    const boxes = info.entries.map((entry) => h("input", { type: "checkbox", checked: true, "data-i": entry.index }));
    const count = () => boxes.filter((b) => b.checked).length;
    const go = h("button", { class: "go", type: "button" });
    const sync = () => { go.textContent = t("nx_download_selected", { count: count() }); go.disabled = !count(); };
    boxes.forEach((b) => b.addEventListener("change", sync));
    go.addEventListener("click", async () => {
      const spotify = info.source === "spotify";
      const items = info.entries.filter((_, i) => boxes[i].checked).map((entry) => ({ url: entry.url, title: entry.title, thumbnail: entry.thumbnail || (spotify ? info.thumbnail : ""), platform: spotify ? "Spotify" : "", filename: spotify ? entry.title : undefined, tags: entry.tags || undefined }));
      go.disabled = true;
      await enqueue(items);
      sync();
    });
    sync();
    result.replaceChildren(
      h("div", { class: "card" }, thumb(info.thumbnail, ""), h("div", { class: "info" },
        h("div", { class: "ttl" }, info.title), h("div", { class: "mono small muted" }, `${info.channel} · ${t("nx_playlist_count", { count: info.count })}`),
        info.source === "spotify" ? h("div", { class: "muted small" }, t("nx_spotify_note")) : null)),
      h("div", { class: "pl-tools" },
        h("button", { class: "chip-btn", type: "button", onclick: () => { boxes.forEach((b) => { b.checked = true; }); sync(); } }, t("nx_select_all")),
        h("button", { class: "chip-btn", type: "button", onclick: () => { boxes.forEach((b) => { b.checked = false; }); sync(); } }, t("nx_select_none")),
        go),
      h("ul", { class: "pl-list" }, info.entries.map((entry, i) => h("li", {},
        h("label", {}, boxes[i], h("span", { class: "mono small muted" }, String(entry.index).padStart(2, "0")), h("span", { class: "t" }, entry.title)),
        h("span", { class: "mono small muted" }, fmtDuration(entry.duration))))),
    );
    return;
  }
  if (info.kind === "batch") {
    const go = h("button", { class: "go", type: "button" }, t("nx_batch_add"));
    if (S.desktop) {
      go.addEventListener("click", async () => {
        go.disabled = true;
        const ok = await enqueue(info.urls.map((url) => ({ url })));
        go.disabled = false;
        if (ok) flashAdded(go, t("nx_batch_add"));
      });
    } else {
      go.addEventListener("click", () => openExternal(RELEASES));
    }
    result.replaceChildren(
      h("div", { class: "pl-tools" }, h("span", { class: "mono label" }, t("nx_batch_found", { count: info.urls.length })), go),
      h("ul", { class: "pl-list" }, info.urls.map((url) => h("li", {}, h("span", { class: "t mono small" }, url)))),
    );
    return;
  }
  if (info.kind === "web") {
    const direct = DIRECT_MEDIA.test(info.url);
    const support = h("div", { class: "mono small muted" }, t("nx_site_checking"));
    siteSupport(info.url).then((found) => {
      if (!found) { support.textContent = t("nx_site_unknown", { site: hostOf(info.url) }); return; }
      support.textContent = t("nx_site_ok", { site: found });
      support.classList.remove("muted");
    });
    result.replaceChildren(...[
      direct ? null : h("div", { class: "card" }, h("div", { class: "info" }, support)),
      direct ? h("div", { class: "card" }, h("div", { class: "info" }, h("div", {}, t("nx_web_direct")), h("div", { class: "mono small muted t" }, info.url)),
        h("a", { class: "go", href: info.url, download: "", target: "_blank", rel: "noopener", style: { display: "inline-flex", alignItems: "center", textDecoration: "none" } }, t("nx_web_direct_btn"))) : null,
      h("div", { class: "card" }, h("div", { class: "info" }, h("div", { class: "ttl" }, t("nx_web_needs_desktop")), h("div", { class: "muted" }, t("nx_web_needs_desktop_d"))),
        h("button", { class: "go", type: "button", onclick: () => openExternal(RELEASES) }, t("nx_get_btn"))),
    ].filter(Boolean));
  }
}

/* "Is this site supported?" for the web version: answered from
   supported-sites.json (generated from yt-dlp by packaging/gen_supported_sites.py),
   loaded once, only when needed. Subdomains fall back to their parent. */
let supportedSites = null;
function hostOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return ""; }
}
async function siteSupport(url) {
  if (!supportedSites) {
    supportedSites = fetch("supported-sites.json").then((r) => (r.ok ? r.json() : { sites: {} })).then((d) => d.sites || {}).catch(() => ({}));
  }
  const sites = await supportedSites;
  const labels = hostOf(url).split(".");
  for (let i = 0; i < labels.length - 1; i++) {
    const host = labels.slice(i).join(".");
    if (sites[host]) return host;
  }
  return "";
}

/* Satellites around the portal: the active downloads (at most four).
   Updated in place, so progress updates do not restart their animation. */
const satEls = new Map();
function renderSats() {
  const box = $("#sats");
  const list = activeTasks().concat([...S.tasks.values()].filter((task) => task.status === "completed" && Date.now() - (task._doneAt || 0) < 6000));
  const shown = list.slice(0, SAT_SLOTS.length);
  const ids = new Set(shown.map((task) => task.id));
  for (const [id, el] of satEls) {
    if (ids.has(id)) continue;
    satEls.delete(id);
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 400);
  }
  shown.forEach((task, i) => {
    let el = satEls.get(task.id);
    if (!el) {
      el = h("div", { class: "sat", onclick: () => setView("orbit") },
        h("span", { class: "ring" }), h("span", {}, h("span", { class: "t" }), h("span", { class: "m" })));
      el.style.left = SAT_SLOTS[i][0];
      el.style.top = SAT_SLOTS[i][1];
      box.append(el);
      satEls.set(task.id, el);
    }
    const done = task.status === "completed";
    const ring = el.querySelector(".ring");
    ring.classList.toggle("done", done);
    ring.style.setProperty("--p", done ? 100 : Math.round(task.percent || 0));
    setText(el.querySelector(".t"), task.title || task.url);
    setText(el.querySelector(".m"), satMeta(task));
    el.title = task.title || task.url;
    if (el.style.left !== SAT_SLOTS[i][0]) el.style.left = SAT_SLOTS[i][0];
    if (el.style.top !== SAT_SLOTS[i][1]) el.style.top = SAT_SLOTS[i][1];
  });
  const running = activeTasks();
  const avg = running.length ? running.reduce((sum, task) => sum + (task.percent || 0), 0) / running.length : 0;
  $(".ring-prog").style.setProperty("--p", avg.toFixed(1));
}

function setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

function stageOf(task) {
  if (task.status === "running") return task.percent >= 100 ? "converting" : "downloading";
  return task.status;
}

function satMeta(task) {
  const stage = stageOf(task);
  if (stage === "downloading") return `${Math.round(task.percent)}% · ${task.format}`;
  return `${t("nx_st_" + stage)} · ${task.format}`;
}

/* ------------------------------------------------------------------ */
/* Orbit (queue)                                                       */
/* ------------------------------------------------------------------ */
const rowEls = new Map();
function renderOrbit() {
  const tasks = [...S.tasks.values()].reverse();
  const list = $("#task-list");
  $("#orbit-empty").hidden = tasks.length > 0;
  const ids = new Set(tasks.map((task) => task.id));
  for (const [id, li] of rowEls) {
    if (!ids.has(id)) { rowEls.delete(id); li.remove(); }
  }
  tasks.forEach((task, i) => {
    let li = rowEls.get(task.id);
    if (!li) { li = taskRow(); rowEls.set(task.id, li); }
    updateRow(li, task);
    if (list.children[i] !== li) list.insertBefore(li, list.children[i] || null);
  });
}

function taskRow() {
  const bar = h("div", { class: "bar" }, h("i"));
  const err = h("div", { class: "err small" });
  const li = h("li", { class: "task" }, h("span", { class: "ring big" }),
    h("div", { class: "info" }, h("span", { class: "t" }), h("div", { class: "m" }), bar, err),
    h("div", { class: "actions" }));
  li._parts = { ring: li.firstChild, title: li.querySelector(".t"), meta: li.querySelector(".m"), bar, fill: bar.firstChild, err, actions: li.lastChild };
  return li;
}

/* Fills a row in place: the bar keeps its element, so its width animates. */
function updateRow(li, task) {
  const p = li._parts;
  const stage = stageOf(task);
  const percent = stage === "completed" ? 100 : task.percent || 0;
  const cls = `task ${stage}`;
  if (li.className !== cls) li.className = cls;
  p.ring.className = "ring big" + (stage === "completed" ? " done" : stage === "failed" ? " fail" : "");
  p.ring.style.setProperty("--p", Math.round(percent));
  setText(p.title, task.title || task.url);
  p.title.title = task.title || "";
  const meta = [t("nx_st_" + stage), `${task.format} · ${t(task.quality)}`];
  if (stage === "downloading") {
    meta.push(`${task.percent.toFixed(0)}%`);
    if (task.speed && task.speed !== "—") meta.push(task.speed);
    if (task.eta && task.eta !== "—") meta.push(t("nx_eta", { eta: task.eta }));
  }
  if (task.trim) meta.push("✂");
  const metaKey = meta.join("|");
  if (p.meta._key !== metaKey) {
    p.meta._key = metaKey;
    p.meta.replaceChildren(...meta.map((text, i) => h("span", i === 0 ? { class: "stage" } : {}, text)));
  }
  const failed = stage === "failed";
  p.bar.hidden = failed;
  p.err.hidden = !failed;
  if (failed) setText(p.err, errorText(task.error_key, task.error_params, task.error));
  else p.fill.style.width = percent + "%";

  // Buttons only change with the status (or language), so hovering and
  // clicking are not disturbed by progress updates.
  const actionsKey = `${task.status}|${S.lang}|${task.file ? 1 : 0}`;
  if (li._actionsKey === actionsKey) return;
  li._actionsKey = actionsKey;
  const id = task.id;
  const act = (label, fn) => h("button", { class: "icon-btn", type: "button", onclick: fn }, label);
  const actions = [];
  if (task.status === "running") actions.push(act(t("nx_pause"), () => api("pause", id)), act(t("nx_cancel"), () => api("cancel", id)));
  if (task.status === "paused") actions.push(act(t("nx_resume"), () => api("resume", id)), act(t("nx_cancel"), () => api("cancel", id)));
  if (task.status === "pending") actions.push(act(t("nx_cancel"), () => api("cancel", id)));
  if (task.status === "failed" || task.status === "cancelled") actions.push(act(t("nx_retry"), async () => {
    const res = await api("retry", id);
    if (res.ok) { S.tasks.delete(id); renderOrbit(); }
  }));
  if (task.status === "completed" && task.file) actions.push(act(t("nx_open"), () => api("open_file", task.file)), act(t("nx_show"), () => api("show_file", task.file)));
  p.actions.replaceChildren(...actions);
}

let renderQueued = false;
function scheduleRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    renderStatus();
    renderSats();
    if (S.view === "orbit") renderOrbit();
  });
}

NYX.on("task", (task) => {
  const old = S.tasks.get(task.id);
  if (task.status === "completed" && (!old || old.status !== "completed")) {
    task._doneAt = Date.now();
    setTimeout(scheduleRender, 6100);
    if (S.view === "archive") renderArchive();
  } else if (old && old._doneAt) {
    task._doneAt = old._doneAt;
  }
  S.tasks.set(task.id, task);
  scheduleRender();
});
NYX.on("tasks", (list) => {
  S.tasks = new Map(list.map((task) => [task.id, task]));
  scheduleRender();
});
NYX.on("restored", (count) => toast(t("nx_restored", { count })));
NYX.on("clipboard", (url) => {
  toast(t("nx_clip_found") + " " + url, {
    ms: 9000,
    actions: [[t("nx_clip_yes"), () => { setView("pull"); $("#link").value = url; submitLink(); }], [t("nx_dismiss"), () => {}]],
  });
});

NYX.on("navigate", (view) => {
  if ($("#app").hidden) showApp();
  setView(view);
});

NYX.on("external", (url) => {
  if ($("#app").hidden) showApp();
  setView("pull");
  $("#link").value = url;
  submitLink();
});

/* ------------------------------------------------------------------ */
/* Archive (history)                                                   */
/* ------------------------------------------------------------------ */
async function renderArchive() {
  if (!S.desktop) { $("#archive-list").replaceChildren(); $("#archive-empty").hidden = false; return; }
  const entries = await api("history");
  const query = $("#archive-search").value.trim().toLowerCase();
  const shown = entries.filter((e) => !query || (e.title || "").toLowerCase().includes(query) || (e.platform || "").toLowerCase().includes(query));
  $("#archive-empty").hidden = shown.length > 0;
  $("#archive-list").replaceChildren(...shown.map((entry) => {
    const ext = (entry.file_path.split(".").pop() || "").toUpperCase();
    const act = (label, fn) => h("button", { class: "icon-btn", type: "button", onclick: fn }, label);
    return h("li", { class: "arc" + (entry.exists ? "" : " gone") }, thumb(entry.thumbnail_url),
      h("div", { class: "body" },
        h("span", { class: "t", title: entry.title }, entry.title),
        h("span", { class: "m" }, [entry.platform, ext, fmtDate(entry.downloaded_at)].filter(Boolean).join(" · ")),
        entry.exists ? null : h("span", { class: "m err" }, t("nx_missing_file")),
        h("div", { class: "actions" },
          entry.exists ? act(t("nx_open"), () => api("open_file", entry.file_path)) : null,
          entry.exists ? act(t("nx_show"), () => api("show_file", entry.file_path)) : null,
          act(t("nx_remove"), async () => { await api("remove_history", entry.entry_id); renderArchive(); }))));
  }));
}

/* ------------------------------------------------------------------ */
/* Settings                                                            */
/* ------------------------------------------------------------------ */
let savedTimer = null;
async function saveSetting(changes, flash = true) {
  if (!S.desktop) return;
  const res = await api("save_settings", changes);
  if (res && res.ok) S.settings = res.settings;
  if (flash) {
    const flag = $("#saved-flag");
    flag.hidden = false;
    clearTimeout(savedTimer);
    savedTimer = setTimeout(() => { flag.hidden = true; }, 1400);
  }
}

function field(label, control, hint) {
  return h("label", { class: "field" }, h("span", {}, label), control, hint ? h("span", { class: "hint" }, hint) : null);
}

function select(key, values, labelOf) {
  const el = h("select", { onchange: () => saveSetting({ [key]: el.value }) },
    values.map((v) => h("option", { value: v, selected: String(S.settings[key]) === String(v) ? true : null }, labelOf ? labelOf(v) : v)));
  return el;
}

function numberInput(key, min, max) {
  const el = h("input", { type: "number", min, max, value: S.settings[key], onchange: () => {
    let v = Math.round(Number(el.value) || 0);
    v = Math.min(max, Math.max(min, v));
    el.value = v;
    saveSetting({ [key]: v });
  } });
  return el;
}

function toggle(key, label, disabled, note) {
  const box = h("input", { type: "checkbox", checked: S.settings[key] ? true : null, disabled: disabled ? true : null,
    onchange: () => saveSetting({ [key]: box.checked }) });
  return h("label", { class: "toggle" }, box, h("span", {}, label, note ? h("span", { class: "hint" }, ` (${note})`) : null));
}

function filenamePreview(template) {
  const sample = { title: "Me at the zoo", channel: "jawed", date: "20050423", id: "jNQXAC9IVRw", site: "Youtube", playlist: "Playlist", index: "1" };
  const name = (template || "{title}").replace(/\{(\w+)\}/g, (m, k) => sample[k] ?? m);
  return `${name}_1080p.mp4`;
}

function renderSettings() {
  const box = $("#settings");
  if (!S.desktop) {
    box.replaceChildren(h("div", { class: "group" },
      h("h3", {}, t("nx_set_general")),
      field(t("nx_language"), (() => { const el = h("select", { onchange: () => setLang(el.value) }, LANGS.map((code) => h("option", { value: code, selected: code === S.lang ? true : null }, t("lang_" + code)))); return el; })()),
      h("div", { class: "row" }, h("button", { class: "icon-btn", type: "button", onclick: startTour }, t("nx_tour_replay"))),
      h("p", { class: "muted" }, t("nx_web_needs_desktop_d")),
      h("button", { class: "go", type: "button", onclick: () => openExternal(RELEASES) }, t("nx_get_btn"))));
    return;
  }
  const st = S.settings;
  const lang = h("select", { onchange: () => setLang(lang.value) }, LANGS.map((code) => h("option", { value: code, selected: code === S.lang ? true : null }, t("lang_" + code))));

  const folder = h("input", { value: st.output_dir, readonly: true });
  const tpl = h("input", { value: st.filename_template, spellcheck: "false" });
  const preview = h("span", { class: "hint mono" });
  const updatePreview = () => { preview.textContent = `${t("nx_preview")}: ${filenamePreview(tpl.value)}`; };
  tpl.addEventListener("input", updatePreview);
  tpl.addEventListener("change", () => saveSetting({ filename_template: tpl.value }));
  updatePreview();
  const tokens = h("div", { class: "tokens" }, (S.boot.filename_tokens || []).map((token) => h("button", { class: "chip", type: "button", onclick: () => {
    const sep = tpl.value && !/[\s\-_]$/.test(tpl.value) ? " - " : "";
    tpl.value += sep + `{${token}}`;
    updatePreview();
    saveSetting({ filename_template: tpl.value });
  } }, `{${token}}`)));

  const general = h("div", { class: "group" }, h("h3", {}, t("nx_set_general")),
    field(t("nx_language"), lang),
    field(t("nx_folder"), h("div", { class: "row" }, folder,
      h("button", { class: "icon-btn", type: "button", onclick: async () => { const f = await api("pick_folder"); if (f) { folder.value = f; S.settings.output_dir = f; } } }, t("nx_change")),
      h("button", { class: "icon-btn", type: "button", onclick: () => api("open_output_folder") }, t("nx_open")))),
    h("div", { class: "field" }, h("span", {}, t("nx_filename")), tpl, tokens, preview, h("span", { class: "hint" }, t("nx_filename_hint"))),
    field(t("nx_default_format"), select("default_format", VIDEO_FORMATS.concat(AUDIO_FORMATS))),
    field(t("nx_default_quality"), select("default_quality_key", VIDEO_QUALITIES, t)),
    field(t("nx_default_audio"), select("default_audio_quality_key", AUDIO_QUALITIES, t)));

  const downloads = h("div", { class: "group" }, h("h3", {}, t("nx_set_downloads")),
    field(t("nx_parallel"), numberInput("concurrent_downloads", 1, 5)),
    field(t("nx_fragments"), numberInput("concurrent_fragments", 1, 16)),
    field(t("nx_speed_limit"), numberInput("speed_limit_kbps", 0, 1000000)),
    field(t("nx_sub_langs"), (() => { const el = h("input", { value: (st.subtitle_langs || []).join(", "), placeholder: t("nx_sub_langs_hint"), onchange: () => saveSetting({ subtitle_langs: el.value }) }); return el; })()),
    toggle("embed_thumbnail", t("nx_embed_cover")));

  const cookieValues = ["auto", "firefox", "chrome", "edge", "brave", "file", "disabled"];
  const cookieLabel = (v) => ({ auto: t("nx_cookie_auto"), disabled: t("nx_cookie_off"), file: t("nx_cookie_file") }[v] || v.charAt(0).toUpperCase() + v.slice(1));
  const cookieSelect = select("cookie_source", cookieValues, cookieLabel);
  const cookiePath = h("input", { value: st.cookie_file_path || "", readonly: true });
  const cookieRow = h("div", { class: "row" }, cookiePath, h("button", { class: "icon-btn", type: "button", onclick: async () => {
    const path = await api("pick_cookie_file");
    if (path) { cookiePath.value = path; S.settings.cookie_source = "file"; cookieSelect.value = "file"; cookieRow.hidden = false; }
  } }, t("nx_cookie_pick")));
  cookieRow.hidden = st.cookie_source !== "file";
  cookieSelect.addEventListener("change", () => { cookieRow.hidden = cookieSelect.value !== "file"; });
  const session = h("div", { class: "group" }, h("h3", {}, t("nx_set_session")),
    field(t("nx_cookie_source"), cookieSelect), cookieRow, h("p", { class: "hint" }, t("nx_cookie_hint")));

  const behaviour = h("div", { class: "group" }, h("h3", {}, t("nx_set_behaviour")),
    toggle("clipboard_autodetect", t("nx_clipboard"), !S.boot.clipboard_supported, S.boot.clipboard_supported ? null : t("nx_clipboard_na")),
    toggle("open_folder_after_download", t("nx_open_after")),
    S.boot.tray_supported ? field(t("nx_close_action"), select("close_action", ["ask", "tray", "quit"], (v) => t("nx_close_opt_" + v))) : null,
    toggle("browser_extension", t("nx_browser_ext"), false, t("nx_browser_ext_hint")),
    toggle("auto_update_check", t("nx_auto_update")),
    h("div", { class: "row" }, h("button", { class: "icon-btn", type: "button", onclick: startTour }, t("nx_tour_replay"))));

  const updateStatus = h("span", { class: "hint" });
  const updateActions = h("div", { class: "row" });
  const checkBtn = h("button", { class: "icon-btn", type: "button", onclick: () => checkUpdate(updateStatus, updateActions) }, t("nx_check_update"));
  const engine = h("div", { class: "group" }, h("h3", {}, t("nx_set_engine")),
    h("div", { class: "mono" }, t("nx_engine_version", { version: S.boot.engine || "?" })),
    h("div", { class: "row" }, checkBtn, updateStatus), updateActions,
    S.boot.ffmpeg ? h("div", { class: "hint" }, "FFmpeg OK") : h("div", { class: "err small" }, t("nx_ffmpeg_missing")),
    S.boot.node ? null : h("div", { class: "hint" }, t("nx_js_missing")),
    h("div", { class: "hint" }, t("nx_about"), " ", h("a", { href: "#", onclick: (e) => { e.preventDefault(); openExternal(REPO); } }, "GitHub")));

  const sounds = h("div", { class: "group" }, h("h3", {}, t("nx_set_sounds")),
    toggle("sound_notifications", t("nx_sounds")),
    soundPicker("success", t("success_sound_label")),
    soundPicker("error", t("error_sound_label")));

  box.replaceChildren(general, downloads, session, behaviour, sounds, engine);
}

/* One sound row: system default / a Windows sound / your own file, a test
   button and a volume slider (saved as 0.0–1.0). */
function soundPicker(kind, label) {
  const pathKey = kind + "_sound_path";
  const volumeKey = kind + "_sound_volume";
  const current = S.settings[pathKey] || "";
  const options = [{ name: t("sound_system_default"), path: "" }].concat(S.boot.system_sounds || []);
  if (current && !options.some((o) => o.path === current)) options.push({ name: `${t("sound_custom_prefix")} ${current.split(/[\\/]/).pop()}`, path: current });
  const sel = h("select", { onchange: () => saveSetting({ [pathKey]: sel.value }) },
    options.map((o) => h("option", { value: o.path, selected: o.path === current ? true : null }, o.name)));
  const pick = h("button", { class: "icon-btn", type: "button", onclick: async () => {
    const path = await api("pick_sound_file", kind);
    if (path) { S.settings[pathKey] = path; renderSettings(); }
  } }, t("sound_browse").replace(/\s*(\.\.\.|…)$/, ""));
  const test = h("button", { class: "icon-btn", type: "button", title: t("nx_sound_test"), onclick: () => api("test_sound", kind) }, "▶ " + t("nx_sound_test"));
  const volume = h("input", { type: "range", min: 0, max: 100, value: Math.round((S.settings[volumeKey] ?? 1) * 100),
    onchange: () => saveSetting({ [volumeKey]: Number(volume.value) / 100 }) });
  return h("div", { class: "field" }, h("span", {}, label), h("div", { class: "row" }, sel, pick, test),
    h("div", { class: "row" }, h("span", { class: "hint" }, t("sound_volume_label")), volume));
}

/* Close (X) button with close_action "ask": tray or quit, with "always ask". */
NYX.on("close_ask", () => {
  if ($("#close-dialog")) return;
  const always = h("input", { type: "checkbox", checked: true });
  const finish = (action) => { dialog.close(); dialog.remove(); if (action) api("close_choice", action, always.checked); };
  const dialog = h("dialog", { class: "modal", id: "close-dialog", oncancel: (e) => { e.preventDefault(); finish(null); } },
    h("h3", { class: "display" }, t("nx_close_title")),
    h("p", { class: "muted" }, t("nx_close_text")),
    h("label", { class: "toggle" }, always, h("span", {}, t("nx_close_always_ask"), h("span", { class: "hint" }, ` (${t("nx_close_hint")})`))),
    h("div", { class: "modal-actions" },
      h("button", { class: "chip-btn", type: "button", onclick: () => finish(null) }, t("nx_cancel")),
      h("button", { class: "chip-btn", type: "button", onclick: () => finish("quit") }, t("nx_close_quit")),
      h("button", { class: "go", type: "button", onclick: () => finish("tray") }, t("nx_close_tray"))));
  document.body.append(dialog);
  dialog.showModal();
});

async function checkUpdate(statusEl, actionsEl) {
  statusEl.textContent = t("nx_checking");
  actionsEl.replaceChildren();
  const res = await api("check_update");
  if (!res || res.error) { statusEl.textContent = t("err_network"); return res; }
  if (!res.available) { statusEl.textContent = t("nx_up_to_date"); return res; }
  statusEl.textContent = t("nx_update_available", { version: res.latest });
  if (S.boot.frozen) {
    actionsEl.replaceChildren(h("span", { class: "hint" }, t("nx_update_frozen")), h("button", { class: "icon-btn", type: "button", onclick: () => openExternal(RELEASES) }, t("nx_get_btn")));
    return res;
  }
  const btn = h("button", { class: "icon-btn", type: "button", onclick: () => runUpdate(statusEl, actionsEl) }, t("nx_update_now"));
  actionsEl.replaceChildren(btn);
  return res;
}

async function runUpdate(statusEl, actionsEl) {
  statusEl.textContent = t("nx_updating");
  actionsEl.replaceChildren();
  const res = await api("run_update");
  if (res.frozen) { statusEl.textContent = t("nx_update_frozen"); return; }
  if (!res.ok) { statusEl.textContent = t("nx_update_failed"); return; }
  statusEl.textContent = t("nx_updated");
  actionsEl.replaceChildren(h("button", { class: "icon-btn", type: "button", onclick: () => api("restart") }, t("nx_restart")));
}

function showNotice(content, actions = []) {
  const box = $("#notice");
  box.replaceChildren(h("span", {}, content), ...actions);
  box.hidden = false;
}

async function startupChecks() {
  if (!S.boot.ffmpeg) showNotice(t("nx_ffmpeg_missing"));
  if (!S.settings.auto_update_check) return;
  const status = h("span", {});
  const actions = h("span", { class: "row" });
  const res = await checkUpdate(status, actions);
  if (res && res.available && S.boot.ffmpeg) {
    showNotice(t("nx_update_available", { version: res.latest }), [
      h("button", { class: "chip-btn", type: "button", onclick: () => { setView("settings"); $("#notice").hidden = true; } }, t("nx_menu_settings")),
      h("button", { class: "chip-btn", type: "button", onclick: () => { $("#notice").hidden = true; } }, t("nx_dismiss")),
    ]);
  }
}

/* ------------------------------------------------------------------ */
/* Tour: introduces the menus one by one (first run; Settings to replay) */
/* ------------------------------------------------------------------ */
function tourSteps() {
  const steps = [
    { key: "welcome" },
    { key: "pull", target: '.tile[data-view="pull"]', view: "pull" },
    { key: "link", target: "#linkbar", view: "pull" },
    { key: "opts", target: "#opts", view: "pull" },
    { key: "orbit", target: '.tile[data-view="orbit"]' },
    { key: "archive", target: '.tile[data-view="archive"]' },
    { key: "settings", target: '.tile[data-view="settings"]' },
  ];
  if (!S.desktop) steps.push({ key: "lab", target: '.tile[data-view="lab"]' });
  steps.push({ key: "lang", target: ".menu-lang" });
  steps.push({ key: S.desktop ? "end" : "end_web" });
  return steps;
}

function markTourDone() {
  if (S.desktop) { S.settings.tour_done = true; api("save_settings", { tour_done: true }); }
  else { try { localStorage.setItem("nyx-tour-done", "1"); } catch (_) { /* private mode */ } }
}

function tourDone() {
  if (S.desktop) return !!S.settings.tour_done;
  try { return localStorage.getItem("nyx-tour-done") === "1"; } catch (_) { return true; }
}

function startTour() {
  if ($("#tour")) return;
  const steps = tourSteps();
  let index = 0;
  const spot = h("div", { class: "tour-spot", "aria-hidden": "true" });
  const count = h("span", { class: "mono label" });
  const title = h("h3", { class: "display", id: "tour-title" });
  const text = h("p", { class: "muted", id: "tour-text" });
  const back = h("button", { class: "chip-btn", type: "button", onclick: () => go(index - 1) }, t("nx_tour_back"));
  const next = h("button", { class: "go", type: "button", onclick: () => go(index + 1) });
  const skip = h("button", { class: "chip-btn tour-skip", type: "button", onclick: () => finish() }, t("nx_tour_skip"));
  const card = h("div", { class: "tour-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "tour-title", "aria-describedby": "tour-text" },
    count, title, text, h("div", { class: "modal-actions" }, skip, back, next));
  const layer = h("div", { id: "tour", class: "tour" }, spot, card);

  function place() {
    const step = steps[index];
    const target = step.target ? $(step.target) : null;
    const rect = target && target.getBoundingClientRect();
    const visible = rect && rect.width > 0 && rect.height > 0;
    layer.classList.toggle("centered", !visible);
    if (!visible) { card.style.left = card.style.top = ""; return; }
    const pad = 8;
    Object.assign(spot.style, { left: `${rect.left - pad}px`, top: `${rect.top - pad}px`, width: `${rect.width + pad * 2}px`, height: `${rect.height + pad * 2}px` });
    const cw = card.offsetWidth, ch = card.offsetHeight, vw = innerWidth, vh = innerHeight, gap = 18;
    let left = rect.right + gap, top = rect.top;                              // right of the target
    if (left + cw > vw - 12) { left = rect.left; top = rect.bottom + gap; }   // else below
    if (top + ch > vh - 12) top = rect.top - ch - gap;                        // else above
    card.style.left = `${Math.max(12, Math.min(left, vw - cw - 12))}px`;
    card.style.top = `${Math.max(12, Math.min(top, vh - ch - 12))}px`;
  }

  function go(to) {
    if (to < 0) return;
    if (to >= steps.length) { finish(); return; }
    index = to;
    const step = steps[index];
    if (step.view && S.view !== step.view) setView(step.view);
    count.textContent = `${index + 1} / ${steps.length}`;
    title.textContent = t(`nx_tour_${step.key}_t`);
    text.textContent = t(`nx_tour_${step.key}_d`);
    back.hidden = index === 0;
    skip.hidden = index === steps.length - 1;
    next.textContent = index === steps.length - 1 ? t("nx_tour_done") : t("nx_tour_next");
    requestAnimationFrame(place);
    next.focus();
  }

  function onKey(e) {
    if (e.key === "Escape") finish();
    else if (e.key === "ArrowRight") go(index + 1);
    else if (e.key === "ArrowLeft") go(index - 1);
  }

  function finish() {
    removeEventListener("resize", place);
    removeEventListener("keydown", onKey, true);
    layer.remove();
    markTourDone();
    $("#link").focus();
  }

  document.body.append(layer);
  addEventListener("resize", place);
  addEventListener("keydown", onKey, true);
  go(0);
}

/* ------------------------------------------------------------------ */
/* Wiring                                                              */
/* ------------------------------------------------------------------ */
function wire() {
  $$(".tile").forEach((tile) => tile.addEventListener("click", () => setView(tile.dataset.view)));
  $$(".lang-toggle").forEach((btn) => btn.addEventListener("click", nextLang));
  $("#home-btn").addEventListener("click", () => { show("intro"); });
  $("#linkbar").addEventListener("submit", (e) => { e.preventDefault(); submitLink(); });
  $("#clear-finished").addEventListener("click", () => {
    if (S.desktop) api("clear_finished");
  });
  $("#archive-search").addEventListener("input", () => renderArchive());

  // Drag a link from the browser onto the app window.
  const portal = $("#portal");
  const app = $("#app");
  app.addEventListener("dragover", (e) => { e.preventDefault(); portal.classList.add("drag"); });
  app.addEventListener("dragleave", (e) => { if (e.target === app || !app.contains(e.relatedTarget)) portal.classList.remove("drag"); });
  app.addEventListener("drop", (e) => {
    e.preventDefault();
    portal.classList.remove("drag");
    const text = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
    if (!text) return;
    setView("pull");
    $("#link").value = text.trim();
    submitLink();
  });
  // Pasting several lines into the link box keeps them (batch download).
  $("#link").addEventListener("paste", (e) => {
    const text = (e.clipboardData || window.clipboardData).getData("text");
    if (findUrls(text).length > 1) {
      e.preventDefault();
      $("#link").value = findUrls(text).join(" ");
      submitLink();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hideToast();
  });
}

function waitForBridge(ms) {
  return new Promise((resolve) => {
    if (window.pywebview && window.pywebview.api) return resolve(true);
    const done = () => resolve(!!(window.pywebview && window.pywebview.api));
    window.addEventListener("pywebviewready", done, { once: true });
    setTimeout(done, ms);
  });
}

async function start() {
  wire();
  buildIntro();
  try { S.en = await loadDict("en"); } catch (e) { console.error(e); }
  // The desktop app marks its user agent; a normal browser never waits.
  S.desktop = await waitForBridge(navigator.userAgent.includes("NYXPULLDesktop") ? 15000 : 0);

  if (S.desktop) {
    S.boot = await api("get_state");
    S.settings = S.boot.settings;
    (S.boot.tasks || []).forEach((task) => S.tasks.set(task.id, task));
    S.sponsor = SPONSOR_MODES.includes(S.settings.sponsorblock) ? S.settings.sponsorblock : "off";
    S.metadata = !!S.settings.embed_metadata;
    S.subtitles = !!S.settings.download_subtitles;
    await setLang(S.settings.language, false);
    setKind(AUDIO_FORMATS.includes(S.settings.default_format) ? "audio" : "video");
    runBoot(() => { showApp(); startupChecks(); if (!tourDone()) startTour(); });
    return;
  }

  // Web: language from the last visit, else from the browser.
  let lang = null;
  try { lang = localStorage.getItem("nyx-lang"); } catch (_) { /* private mode */ }
  if (!LANGS.includes(lang)) lang = (navigator.languages || [navigator.language || "en"]).map((l) => l.slice(0, 2).toLowerCase()).find((l) => LANGS.includes(l)) || "en";
  S.settings = { default_format: "MP4", default_quality_key: "quality_best", default_audio_quality_key: "audio_best" };
  await setLang(lang, false);
  setKind("video");
  playIntroEntrance();
  show("intro");
}

/* Web first open: letters of the wordmark rise in, the screen switches on,
   then the rest fades in. The class is removed afterwards so the hover tilt
   of the screen works again. */
function playIntroEntrance() {
  const mark = $("#intro .wordmark");
  const text = mark.firstChild;
  if (text && text.nodeType === Node.TEXT_NODE && text.textContent.trim()) {
    const letters = [...text.textContent.trim()].map((ch, i) => {
      const span = h("span", { class: "ch" }, ch);
      span.style.setProperty("--i", i);
      return span;
    });
    text.replaceWith(...letters);
  }
  const intro = $("#intro");
  intro.classList.add("enter");
  setTimeout(() => intro.classList.remove("enter"), 3200);
}

start();
