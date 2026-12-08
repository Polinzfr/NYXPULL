/* Shared by background.js and popup.js: talks to the NYXPULL desktop app.
 * The app listens on 127.0.0.1:47251 only (desktop/link_server.py).
 * Nothing is sent anywhere else. */
"use strict";

const NYX_BASE = "http://127.0.0.1:47251";
const ext = typeof browser !== "undefined" ? browser : chrome;
// Texts come from _locales. The user may pick a language in the panel;
// otherwise the browser's language is used (ext.i18n).
const LANGUAGES = { en: "English", tr: "Türkçe", de: "Deutsch", es: "Español" };
let chosenMessages = null;
const msg = (key, subs) => (chosenMessages && chosenMessages[key] && chosenMessages[key].message) || ext.i18n.getMessage(key, subs) || key;

async function loadLanguage() {
  const { lang } = await ext.storage.local.get("lang");
  chosenMessages = null;
  if (!LANGUAGES[lang]) return "";
  try {
    const response = await fetch(ext.runtime.getURL(`_locales/${lang}/messages.json`));
    chosenMessages = await response.json();
  } catch (error) {
    chosenMessages = null;
  }
  return lang;
}

const FORMATS = { video: ["MP4", "MKV", "WEBM"], audio: ["MP3", "M4A", "WAV", "FLAC", "OPUS"] };
const QUALITIES = {
  video: ["quality_best", "quality_2160", "quality_1440", "quality_1080", "quality_720", "quality_480", "quality_360"],
  audio: ["audio_best", "audio_320", "audio_256", "audio_192", "audio_128"],
};
const DEFAULTS = { kind: "video", videoFormat: "MP4", audioFormat: "MP3", videoQuality: "quality_best", audioQuality: "audio_best" };

async function nyxFetch(path, body) {
  const options = { headers: { "X-NYXPULL": "1" } };
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(NYX_BASE + path, options);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

async function loadPrefs() {
  const stored = await ext.storage.local.get("prefs");
  return { ...DEFAULTS, ...(stored.prefs || {}) };
}

function savePrefs(prefs) {
  return ext.storage.local.set({ prefs });
}

function isWebUrl(url) {
  return /^https?:\/\//i.test(url || "");
}

/* Downloads started from the extension are "watched" until they finish,
 * so the user gets told when the file is ready (background.js). */
const watchStore = ext.storage.session || ext.storage.local;

async function getWatched() {
  const stored = await watchStore.get("watched");
  return stored.watched || [];
}

function setWatched(list) {
  return watchStore.set({ watched: list });
}

// Asks the app to download url now; resolves true when the app accepted it.
async function startDownload(url, format, quality, title) {
  const ref = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now()) + Math.random();
  const res = await nyxFetch("/pull", { url, mode: "download", format, quality, ref });
  if (!res.ok) return false;
  const list = await getWatched();
  list.push({ ref, title: title || url, since: Date.now() });
  await setWatched(list);
  try { await ext.runtime.sendMessage({ type: "watch" }); } catch (e) { /* background wakes on its own too */ }
  return true;
}
