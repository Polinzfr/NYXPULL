/* NYXPULL Lab (web version only): convert and trim the user's own file
 * entirely inside the browser with Mediabunny (web/vendor, MPL-2.0).
 * The file never leaves the computer; nothing is uploaded.
 *
 * Loaded on demand by app.js (setView("lab")). Uses app.js globals t() and h().
 */
import {
  ALL_FORMATS, BlobSource, BufferTarget, Conversion, Input, Output,
  Mp3OutputFormat, Mp4OutputFormat, WavOutputFormat, WebMOutputFormat, canEncodeAudio,
} from "mediabunny";

const FORMATS = {
  MP4: { make: () => new Mp4OutputFormat(), ext: "mp4", mime: "video/mp4", video: true },
  WEBM: { make: () => new WebMOutputFormat(), ext: "webm", mime: "video/webm", video: true },
  MP3: { make: () => new Mp3OutputFormat(), ext: "mp3", mime: "audio/mpeg", video: false },
  WAV: { make: () => new WavOutputFormat(), ext: "wav", mime: "audio/wav", video: false },
};

const q = (sel) => document.querySelector(sel);
const t = (...args) => window.t(...args);
const h = (...args) => window.h(...args);

const state = { file: null, format: "MP4", conversion: null, outUrl: null };

/** "1:30" / "90" / "1:02:03" -> seconds; "" -> null; invalid -> NaN. */
function parseTime(text) {
  const value = (text || "").trim();
  if (!value) return null;
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(value)) return NaN;
  return value.split(":").reduce((acc, part) => acc * 60 + parseFloat(part), 0);
}

function setStatus(text, isError) {
  const el = q("#lab-status");
  el.textContent = text || "";
  el.classList.toggle("err", !!isError);
}

function renderFormats() {
  q("#lab-formats").replaceChildren(...Object.keys(FORMATS).map((name) => h("button", {
    class: "chip", type: "button", "aria-pressed": String(name === state.format),
    onclick: () => { state.format = name; renderFormats(); },
  }, name)));
}

function pickFile(file) {
  if (!file) return;
  state.file = file;
  q("#lab-name").textContent = `${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
  q("#lab-go").disabled = false;
  setStatus("");
}

async function ensureMp3Encoder() {
  if (await canEncodeAudio("mp3")) return;
  const { registerMp3Encoder } = await import("@mediabunny/mp3-encoder");
  registerMp3Encoder();
}

async function run() {
  if (state.conversion) { // second press = cancel
    await state.conversion.cancel();
    return;
  }
  const start = parseTime(q("#lab-start").value);
  const end = parseTime(q("#lab-end").value);
  if (Number.isNaN(start) || Number.isNaN(end) || (start !== null && end !== null && end <= start)) {
    setStatus(t("nx_lab_bad_time"), true);
    return;
  }
  const spec = FORMATS[state.format];
  const go = q("#lab-go");
  const bar = q(".lab-bar");
  bar.hidden = false;
  bar.classList.remove("done");
  bar.firstElementChild.style.width = "0%";
  q("#lab-out").replaceChildren();
  setStatus(t("nx_lab_working"));
  go.textContent = t("nx_lab_cancel");

  try {
    if (state.format === "MP3") await ensureMp3Encoder();
    const input = new Input({ formats: ALL_FORMATS, source: new BlobSource(state.file) });
    const output = new Output({ format: spec.make(), target: new BufferTarget() });
    const trim = {};
    if (start !== null) trim.start = start;
    if (end !== null) trim.end = end;
    const conversion = await Conversion.init({
      input, output, showWarnings: false,
      trim: Object.keys(trim).length ? trim : undefined,
      video: spec.video ? undefined : { discard: true },
    });
    if (!conversion.isValid) {
      console.warn("Lab: conversion not possible", conversion.discardedTracks);
      setStatus(t("nx_lab_unsupported"), true);
      bar.hidden = true;
      return;
    }
    state.conversion = conversion;
    conversion.onProgress = (progress) => { bar.firstElementChild.style.width = `${Math.round(progress * 100)}%`; };
    await conversion.execute();

    const blob = new Blob([output.target.buffer], { type: spec.mime });
    if (state.outUrl) URL.revokeObjectURL(state.outUrl);
    state.outUrl = URL.createObjectURL(blob);
    const base = state.file.name.replace(/\.[^.]+$/, "") || "nyxpull";
    const name = `${base}${Object.keys(trim).length ? "_trim" : ""}.${spec.ext}`;
    bar.classList.add("done");
    bar.firstElementChild.style.width = "100%";
    setStatus(t("nx_lab_done", { size: (blob.size / 1048576).toFixed(1) }));
    q("#lab-out").replaceChildren(h("div", { class: "result" },
      spec.video ? h("video", { src: state.outUrl, controls: true }) : h("audio", { src: state.outUrl, controls: true }),
      h("div", { class: "card" }, h("div", { class: "info" }, h("div", { class: "ttl" }, name)),
        h("a", { class: "go", href: state.outUrl, download: name, style: { display: "inline-flex", alignItems: "center", textDecoration: "none" } }, t("nx_web_direct_btn")))));
  } catch (error) {
    if (error && error.name === "ConversionCanceledError") {
      setStatus(t("nx_lab_cancelled"));
    } else {
      console.error("Lab: conversion failed", error);
      setStatus(t("nx_lab_failed"), true);
    }
    bar.hidden = true;
  } finally {
    state.conversion = null;
    go.textContent = t("nx_lab_go");
  }
}

export function mount() {
  if (mount.done) return;
  mount.done = true;
  renderFormats();
  const drop = q("#lab-drop");
  const fileInput = q("#lab-file");
  fileInput.addEventListener("change", () => pickFile(fileInput.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("drag"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    drop.classList.remove("drag");
    pickFile(e.dataTransfer.files[0]);
  });
  q("#lab-go").addEventListener("click", run);
}
