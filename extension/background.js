/* NYXPULL browser extension, background part: right-click menus and the
 * keyboard shortcut. The toolbar button opens popup.html.
 *
 * Chrome runs this as a service worker (common.js is loaded with
 * importScripts); Firefox loads common.js first from manifest.json. */
"use strict";

if (typeof importScripts === "function" && typeof nyxFetch === "undefined") importScripts("common.js");

function flash(tabId, ok, title) {
  const target = tabId ? { tabId } : {};
  ext.action.setBadgeBackgroundColor({ ...target, color: ok ? "#3DDC97" : "#FF5C7A" });
  ext.action.setBadgeText({ ...target, text: ok ? "✓" : "!" });
  ext.action.setTitle({ ...target, title });
  setTimeout(() => {
    ext.action.setBadgeText({ ...target, text: "" });
    ext.action.setTitle({ ...target, title: msg("ext_action") });
  }, 4000);
}

// mode: "open" shows the link in the app; "video" / "audio" download it
// right away with the format and quality chosen last in the popup.
async function sendToApp(url, tabId, mode = "open") {
  if (!isWebUrl(url)) {
    flash(tabId, false, msg("ext_not_page"));
    return;
  }
  try {
    if (mode === "open") {
      const res = await nyxFetch("/pull", { url, mode: "open" });
      if (!res.ok) throw new Error("refused");
    } else {
      const prefs = await loadPrefs();
      const audio = mode === "audio";
      const ok = await startDownload(url, audio ? prefs.audioFormat : prefs.videoFormat,
        audio ? prefs.audioQuality : prefs.videoQuality);
      if (!ok) throw new Error("refused");
      pollWatched();
    }
    flash(tabId, true, msg(mode === "open" ? "ext_sent" : "ext_queued"));
  } catch (error) {
    // App closed, or "Accept pages from the browser extension" is off.
    flash(tabId, false, msg("ext_not_running"));
  }
}

async function buildMenus() {
  await loadLanguage();
  ext.action.setTitle({ title: msg("ext_action") });
  ext.contextMenus.removeAll(() => {
    const all = ["page", "link", "video", "audio"];
    ext.contextMenus.create({ id: "nyx-root", title: "NYXPULL", contexts: all });
    ext.contextMenus.create({ id: "nyx-open", parentId: "nyx-root", title: msg("ext_menu_open"), contexts: all });
    ext.contextMenus.create({ id: "nyx-video", parentId: "nyx-root", title: msg("ext_menu_dl_video"), contexts: all });
    ext.contextMenus.create({ id: "nyx-audio", parentId: "nyx-root", title: msg("ext_menu_dl_audio"), contexts: all });
  });
}

ext.runtime.onInstalled.addListener(buildMenus);
ext.runtime.onStartup.addListener(buildMenus);
// Texts for notifications and badges follow the chosen language too.
loadLanguage();

ext.contextMenus.onClicked.addListener((info, tab) => {
  const tabId = tab ? tab.id : undefined;
  // A <video> with a blob: source has no real address; use the page instead.
  const url = info.linkUrl || (isWebUrl(info.srcUrl) ? info.srcUrl : "") || info.pageUrl || (tab && tab.url);
  const mode = { "nyx-video": "video", "nyx-audio": "audio" }[info.menuItemId] || "open";
  sendToApp(url, tabId, mode);
});

ext.commands.onCommand.addListener(async (command) => {
  if (command !== "send-page") return;
  const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
  if (tab) sendToApp(tab.url, tab.id, "open");
});

/* ---------- Telling the user when a download is done ---------- */

const GIVE_UP_MS = 10 * 60 * 1000; // stop waiting for a request the app never picked up
let polling = false;

function notify(id, title, message) {
  if (!ext.notifications) return;
  ext.notifications.create(id, { type: "basic", iconUrl: "icons/icon128.png", title, message });
}

async function pollWatched() {
  if (polling) return;
  polling = true;
  try {
    for (;;) {
      // The storage call also keeps the background alive between checks.
      let list = await getWatched();
      if (!list.length) break;
      let status = null;
      try { status = await nyxFetch("/status"); } catch (e) { /* app closed for now */ }
      if (status) {
        const tasks = new Map((status.tasks || []).map((t) => [t.id, t]));
        const refs = status.refs || {};
        const keep = [];
        for (const item of list) {
          const target = refs[item.ref];
          const task = target && tasks.get(target);
          if (target === "opened") {
            notify(item.ref, msg("ext_opened_title"), msg("ext_opened_text"));
          } else if (task && task.status === "completed") {
            notify(`done:${task.id}`, msg("ext_done_title"), task.title);
          } else if (task && (task.status === "failed" || task.status === "cancelled")) {
            notify(`fail:${task.id}`, msg(task.status === "failed" ? "ext_failed_title" : "ext_st_cancelled"), task.title);
          } else if (Date.now() - item.since < GIVE_UP_MS) {
            keep.push(item);
          }
        }
        list = keep;
        await setWatched(list);
      }
      ext.action.setBadgeBackgroundColor({ color: "#9D6BFF" });
      ext.action.setBadgeText({ text: list.length ? String(list.length) : "" });
      if (!list.length) break;
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  } finally {
    polling = false;
  }
}

ext.runtime.onMessage.addListener((message) => {
  if (message && message.type === "watch") pollWatched();
  if (message && message.type === "lang") buildMenus();
});

if (ext.notifications) {
  ext.notifications.onClicked.addListener((id) => {
    const [kind, taskId] = id.split(":");
    if (kind === "done") nyxFetch("/action", { action: "show_file", id: taskId }).catch(() => {});
    else nyxFetch("/action", { action: "show" }).catch(() => {});
    ext.notifications.clear(id);
  });
}

// The background may have been stopped while downloads were running.
pollWatched();
