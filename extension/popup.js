/* NYXPULL popup: send or download the current page, pick format and quality,
 * see videos found on the page and follow downloads live. */
"use strict";

const $ = (sel) => document.querySelector(sel);
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  el.append(...kids.filter((k) => k !== null && k !== undefined));
  return el;
};

let prefs = { ...DEFAULTS };
let tab = null;
let online = false;
let pollTimer = null;

function qualityLabel(key) {
  if (key.endsWith("_best")) return msg("ext_q_best");
  const n = key.split("_")[1];
  return key.startsWith("audio_") ? `${n} kbps` : `${n}p`;
}

function fillSelect(select, values, current, label = (v) => v) {
  select.replaceChildren(...values.map((v) => h("option", { value: v }, label(v))));
  select.value = values.includes(current) ? current : values[0];
}

function renderOptions() {
  const kind = prefs.kind;
  document.querySelectorAll(".seg button").forEach((b) => b.classList.toggle("on", b.dataset.kind === kind));
  fillSelect($("#format"), FORMATS[kind], kind === "video" ? prefs.videoFormat : prefs.audioFormat);
  fillSelect($("#quality"), QUALITIES[kind], kind === "video" ? prefs.videoQuality : prefs.audioQuality, qualityLabel);
}

function currentChoice() {
  return { format: $("#format").value, quality: $("#quality").value };
}

function note(text, bad = false) {
  const el = $("#note");
  el.textContent = text;
  el.classList.toggle("bad", bad);
  el.hidden = !text;
}

function setOnline(value) {
  online = value;
  const pill = $("#conn");
  pill.dataset.state = value ? "on" : "off";
  $("#conn-text").textContent = msg(value ? "ext_connected" : "ext_offline");
  $("#offline").hidden = value;
  document.querySelectorAll(".needs-app, .list .needs-app").forEach((b) => { b.disabled = !value; });
}

async function send(url, mode, title) {
  if (!isWebUrl(url)) { note(msg("ext_not_page"), true); return; }
  try {
    const choice = currentChoice();
    if (mode === "download") {
      if (!(await startDownload(url, choice.format, choice.quality, title))) throw new Error("refused");
    } else {
      const res = await nyxFetch("/pull", { url, mode: "open" });
      if (!res.ok) throw new Error("refused");
    }
    note(msg(mode === "download" ? "ext_queued" : "ext_sent"));
    refresh();
  } catch (error) {
    setOnline(false);
    note(msg("ext_not_running"), true);
  }
}

/* ---------- Videos on this page ---------- */

// Runs inside the page (injected with scripting.executeScript).
function scanPage() {
  const found = [];
  const seen = new Set();
  const add = (url, label) => {
    if (!/^https?:\/\//i.test(url || "") || seen.has(url)) return;
    seen.add(url);
    found.push({ url, label });
  };
  const fileName = (url) => decodeURIComponent(new URL(url).pathname.split("/").pop() || url);
  for (const media of document.querySelectorAll("video, audio")) {
    for (const src of [media.currentSrc, media.src, ...[...media.querySelectorAll("source")].map((s) => s.src)]) {
      if (/^https?:/i.test(src || "")) add(src, fileName(src));
    }
  }
  const embeds = [
    [/youtube(?:-nocookie)?\.com\/embed\/([\w-]{11})/, (id) => `https://www.youtube.com/watch?v=${id}`, "YouTube"],
    [/player\.vimeo\.com\/video\/(\d+)/, (id) => `https://vimeo.com/${id}`, "Vimeo"],
    [/dailymotion\.com\/(?:embed\/)?video\/([a-z0-9]+)/i, (id) => `https://www.dailymotion.com/video/${id}`, "Dailymotion"],
    [/geo\.dailymotion\.com\/player.*[?&]video=([a-z0-9]+)/i, (id) => `https://www.dailymotion.com/video/${id}`, "Dailymotion"],
  ];
  for (const frame of document.querySelectorAll("iframe[src]")) {
    for (const [re, make, name] of embeds) {
      const m = frame.src.match(re);
      if (m) add(make(m[1]), `${name} · ${frame.title || m[1]}`);
    }
  }
  const mediaExt = /\.(mp4|m4v|webm|mov|mkv|m3u8|mp3|m4a|aac|ogg|opus|wav|flac)(\?|#|$)/i;
  for (const a of document.querySelectorAll("a[href]")) {
    if (mediaExt.test(a.href)) add(a.href, (a.textContent || "").trim().slice(0, 80) || fileName(a.href));
  }
  return found.slice(0, 30);
}

async function renderFound() {
  const list = $("#found");
  const empty = $("#found-empty");
  let items = [];
  try {
    const [result] = await ext.scripting.executeScript({ target: { tabId: tab.id }, func: scanPage });
    items = (result && result.result) || [];
    empty.textContent = msg("ext_found_none");
  } catch (error) {
    empty.textContent = msg("ext_scan_blocked");
  }
  $("#found-count").textContent = items.length ? `(${items.length})` : "";
  empty.hidden = items.length > 0;
  list.replaceChildren(...items.map((item) => h("li", {},
    h("div", { class: "t ellipsis", title: item.url }, item.label),
    h("div", { class: "s ellipsis" }, new URL(item.url).hostname),
    h("div", { class: "btns" },
      h("button", { type: "button", class: "needs-app", title: msg("ext_download"), onclick: () => send(item.url, "download", item.label) }, "↓"),
      h("button", { type: "button", class: "needs-app", title: msg("ext_open_app"), onclick: () => send(item.url, "open") }, "↗")),
  )));
  setOnline(online);
}

/* ---------- Downloads ---------- */

function taskLine(task) {
  const status = msg(`ext_st_${task.status}`);
  if (task.status === "running") {
    return [`${Math.round(task.percent)}%`, task.speed, task.eta].filter(Boolean).join(" · ");
  }
  return [status, task.platform, task.format].filter(Boolean).join(" · ");
}

function taskButtons(task) {
  const act = (action, label, text) => h("button", {
    type: "button", class: "needs-app", title: msg(label),
    onclick: async () => { try { await nyxFetch("/action", { action, id: task.id }); refresh(); } catch (e) { setOnline(false); } },
  }, text);
  if (task.status === "completed" && task.file) return [act("open_file", "ext_open_file", "▶"), act("show_file", "ext_show_file", "📁")];
  if (["pending", "running", "paused"].includes(task.status)) return [act("cancel", "ext_cancel", "✕")];
  return [];
}

// Tells the user, while the panel is open, when a download it saw running finishes.
const lastStatus = new Map();
function announceFinished(tasks) {
  for (const task of tasks) {
    const before = lastStatus.get(task.id);
    if (before && before !== task.status && ["pending", "running", "paused"].includes(before)) {
      if (task.status === "completed") note(`${msg("ext_done_title")}: ${task.title}`);
      else if (task.status === "failed") note(`${msg("ext_failed_title")}: ${task.title}`, true);
    }
    lastStatus.set(task.id, task.status);
  }
}

function renderTasks(tasks) {
  announceFinished(tasks);
  const list = $("#tasks");
  $("#tasks-empty").hidden = tasks.length > 0;
  list.replaceChildren(...tasks.slice().reverse().map((task) => h("li", { class: `st-${task.status}` },
    h("div", { class: "t ellipsis", title: task.title }, task.title),
    h("div", { class: "s ellipsis" }, taskLine(task)),
    h("div", { class: "btns" }, ...taskButtons(task)),
    task.status === "running" ? h("div", { class: "bar" }, h("i", { style: `width:${Math.max(2, task.percent)}%` })) : null,
  )));
  setOnline(online);
}

async function refresh() {
  try {
    const res = await nyxFetch("/status");
    if (!online) setOnline(true);
    renderTasks(res.tasks || []);
  } catch (error) {
    if (online || $("#conn").dataset.state === "wait") setOnline(false);
    renderTasks([]);
  }
}

/* ---------- Tour (first open; "?" to replay) ---------- */

const TOUR = [
  { key: "welcome" },
  { key: "status", target: "#conn" },
  { key: "choice", target: "#choice" },
  { key: "actions", target: "#main-actions" },
  { key: "found", target: "#found-card" },
  { key: "tasks", target: "#tasks-card" },
  { key: "menu" },
];

function startTour() {
  if ($("#tour")) return;
  let index = 0;
  const spot = h("div", { class: "tour-spot" });
  const count = h("span", { class: "muted small grow" });
  const title = h("h3", {});
  const text = h("p", {});
  const back = h("button", { type: "button", class: "ghost", onclick: () => go(index - 1) }, msg("ext_tour_back"));
  const next = h("button", { type: "button", class: "primary", onclick: () => go(index + 1) });
  const skip = h("button", { type: "button", class: "ghost", onclick: () => finish() }, msg("ext_tour_skip"));
  const card = h("div", { class: "tour-card", role: "dialog", "aria-modal": "true" }, title, text, h("div", { class: "row" }, count, skip, back, next));
  const layer = h("div", { id: "tour", class: "tour" }, spot, card);

  function go(to) {
    if (to < 0) return;
    if (to >= TOUR.length) { finish(); return; }
    index = to;
    const step = TOUR[index];
    title.textContent = msg(`ext_tour_${step.key}_t`);
    text.textContent = msg(`ext_tour_${step.key}_d`);
    count.textContent = `${index + 1} / ${TOUR.length}`;
    back.hidden = index === 0;
    skip.hidden = index === TOUR.length - 1;
    next.textContent = msg(index === TOUR.length - 1 ? "ext_tour_done" : "ext_tour_next");
    const target = step.target && $(step.target);
    layer.classList.toggle("centered", !target);
    if (target) {
      target.scrollIntoView({ block: "nearest" });
      const r = target.getBoundingClientRect();
      Object.assign(spot.style, { left: `${r.left - 4}px`, top: `${r.top - 4}px`, width: `${r.width + 8}px`, height: `${r.height + 8}px` });
      requestAnimationFrame(() => {
        const below = r.bottom + 10;
        card.style.top = below + card.offsetHeight < innerHeight - 6 ? `${below}px` : `${Math.max(6, r.top - card.offsetHeight - 10)}px`;
      });
    } else {
      card.style.top = "";
    }
    next.focus();
  }

  function finish() {
    layer.remove();
    ext.storage.local.set({ tourDone: true });
  }

  document.body.append(layer);
  layer.addEventListener("keydown", (e) => { if (e.key === "Escape") finish(); });
  go(0);
}

/* ---------- Start ---------- */

async function init() {
  const lang = await loadLanguage();
  document.documentElement.lang = lang || ext.i18n.getUILanguage().slice(0, 2);
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = msg(el.dataset.i18n); });
  const langSelect = $("#lang");
  langSelect.replaceChildren(h("option", { value: "" }, msg("ext_lang_auto")),
    ...Object.entries(LANGUAGES).map(([code, name]) => h("option", { value: code }, name)));
  langSelect.value = lang;
  langSelect.addEventListener("change", async () => {
    await ext.storage.local.set({ lang: langSelect.value });
    try { await ext.runtime.sendMessage({ type: "lang" }); } catch (e) { /* background updates on its next start */ }
    location.reload();
  });
  $("#conn-text").textContent = "…";
  prefs = await loadPrefs();
  renderOptions();

  [tab] = await ext.tabs.query({ active: true, currentWindow: true });
  const url = (tab && tab.url) || "";
  $("#page-title").textContent = (tab && tab.title) || url;
  $("#page-host").textContent = isWebUrl(url) ? new URL(url).hostname : msg("ext_not_page");
  if (tab && tab.favIconUrl && /^(https?|data):/.test(tab.favIconUrl)) $("#fav").src = tab.favIconUrl;
  else $("#fav").hidden = true;

  document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    prefs.kind = b.dataset.kind;
    savePrefs(prefs);
    renderOptions();
  }));
  $("#format").addEventListener("change", (e) => {
    prefs[prefs.kind === "video" ? "videoFormat" : "audioFormat"] = e.target.value;
    savePrefs(prefs);
  });
  $("#quality").addEventListener("change", (e) => {
    prefs[prefs.kind === "video" ? "videoQuality" : "audioQuality"] = e.target.value;
    savePrefs(prefs);
  });
  $("#dl").addEventListener("click", () => send(url, "download", tab && tab.title));
  $("#open").addEventListener("click", () => send(url, "open"));
  $("#folder").addEventListener("click", () => nyxFetch("/action", { action: "folder" }).catch(() => setOnline(false)));
  $("#show").addEventListener("click", () => nyxFetch("/action", { action: "show" }).catch(() => setOnline(false)));
  $("#retry").addEventListener("click", refresh);
  $("#help").title = msg("ext_tour_replay");
  $("#help").addEventListener("click", startTour);

  await refresh();
  pollTimer = setInterval(refresh, 1000);
  if (tab && isWebUrl(url)) await renderFound();
  else { $("#found-empty").textContent = msg("ext_scan_blocked"); $("#found-empty").hidden = false; }
  const { tourDone } = await ext.storage.local.get("tourDone");
  if (!tourDone) startTour();
}

init();
