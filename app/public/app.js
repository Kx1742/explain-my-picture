"use strict";

// ---------------------------------------------------------------------------
// Text in three languages. Malay and Chinese wording should be checked by a
// native speaker before real users see it.
// ---------------------------------------------------------------------------
const T = {
  en: {
    title: "Explain my picture",
    lead: "Take a photo or choose a picture. I will tell you what it says.",
    camera: "Take photo", camera_hint: "Letter, bill, medicine",
    album: "Choose picture", album_hint: "Screenshot or photo on your phone",
    privacy: "Do not upload ID cards or bank statements. Pictures are not saved.",
    reading: "Reading your picture…",
    careful: "Be careful",
    h_what: "What this is", h_meaning: "What it means", h_action: "What to do",
    play: "Listen again", stop: "Stop",
    again: "Another picture", try_again: "Try again",
    foot: "This tool can make mistakes. For money, health or anything urgent, ask your family.",
    no_voice: "This phone has no English voice. Please read the text.",
    err_network: "I could not connect. Please check your internet and try again.",
    err_busy: "Too many pictures right now. Please wait a few minutes and try again.",
    err_image: "I could not open this picture. Please try another one.",
    err_server: "Something went wrong on my side. Please try again.",
    unreadable: "The picture is not clear.",
  },
  ms: {
    title: "Terangkan gambar saya",
    lead: "Ambil gambar atau pilih gambar. Saya akan beritahu apa isinya.",
    camera: "Ambil gambar", camera_hint: "Surat, bil, ubat",
    album: "Pilih gambar", album_hint: "Tangkapan skrin atau foto dalam telefon",
    privacy: "Jangan muat naik kad pengenalan atau penyata bank. Gambar tidak disimpan.",
    reading: "Sedang membaca gambar…",
    careful: "Hati-hati",
    h_what: "Apa ini", h_meaning: "Maksudnya", h_action: "Apa perlu buat",
    play: "Dengar semula", stop: "Berhenti",
    again: "Gambar lain", try_again: "Cuba lagi",
    foot: "Alat ini boleh tersilap. Untuk wang, kesihatan atau hal kecemasan, tanya keluarga.",
    no_voice: "Telefon ini tiada suara Bahasa Melayu. Sila baca teks.",
    err_network: "Tidak dapat disambung. Sila semak internet dan cuba lagi.",
    err_busy: "Terlalu banyak gambar sekarang. Sila tunggu beberapa minit dan cuba lagi.",
    err_image: "Gambar ini tidak dapat dibuka. Sila cuba gambar lain.",
    err_server: "Ada masalah di pihak kami. Sila cuba lagi.",
    unreadable: "Gambar tidak jelas.",
  },
  zh: {
    title: "帮我看图",
    lead: "拍一张照片，或选择一张图片。我会告诉你上面写了什么。",
    camera: "拍照", camera_hint: "信件、账单、药物",
    album: "选择图片", album_hint: "手机里的截图或照片",
    privacy: "请不要上传身份证或银行账单。图片不会被保存。",
    reading: "正在读取图片…",
    careful: "请小心",
    h_what: "这是什么", h_meaning: "意思是", h_action: "该怎么做",
    play: "再听一次", stop: "停止",
    again: "换一张图片", try_again: "再试一次",
    foot: "本工具可能出错。涉及钱、健康或紧急的事，请问家人。",
    no_voice: "这部手机没有中文语音，请看文字。",
    err_network: "无法连接。请检查网络后再试。",
    err_busy: "现在使用的人太多。请等几分钟再试。",
    err_image: "无法打开这张图片。请换一张试试。",
    err_server: "我们这边出了问题。请再试一次。",
    unreadable: "图片不清楚。",
  },
};
const SPEECH_LANG = { en: "en", ms: "ms", zh: "zh" };
const HTML_LANG = { en: "en", ms: "ms", zh: "zh-CN" };

const $ = (id) => document.getElementById(id);
const screens = ["home", "busy", "result", "error"];
let lang = localStorage.getItem("lang") || guessLang();
let lastResult = null;
let speaking = false;

function guessLang() {
  const l = (navigator.language || "en").toLowerCase();
  if (l.startsWith("ms") || l.startsWith("id")) return "ms";
  if (l.startsWith("zh")) return "zh";
  return "en";
}

function t(key) { return (T[lang] && T[lang][key]) || T.en[key] || ""; }

function applyLang() {
  document.documentElement.lang = HTML_LANG[lang];
  document.title = t("title");
  document.querySelectorAll("[data-t]").forEach((el) => { el.textContent = t(el.dataset.t); });
  document.querySelectorAll(".langs button").forEach((b) => {
    b.setAttribute("aria-current", b.dataset.lang === lang ? "true" : "false");
  });
  if (lastResult && !$("result").hidden) renderResult(lastResult, false);
}

function show(name) {
  screens.forEach((s) => { $(s).hidden = s !== name; });
  document.body.dataset.screen = name;
  window.scrollTo(0, 0);
}

// ---------------------------------------------------------------------------
// Speech
// ---------------------------------------------------------------------------
const synth = window.speechSynthesis;

function pickVoice() {
  if (!synth) return null;
  const want = SPEECH_LANG[lang];
  const voices = synth.getVoices();
  return voices.find((v) => v.lang.toLowerCase().startsWith(want) && v.localService)
      || voices.find((v) => v.lang.toLowerCase().startsWith(want))
      || null;
}

// iOS only allows speech that starts inside a tap. Speaking an empty
// utterance during the tap unlocks it for the answer that arrives later.
function unlockSpeech() {
  if (!synth) return;
  try { const u = new SpeechSynthesisUtterance(" "); u.volume = 0; synth.speak(u); } catch (e) { /* ignore */ }
}

function setPlayButton(isSpeaking) {
  speaking = isSpeaking;
  $("play-label").textContent = isSpeaking ? t("stop") : t("play");
  $("play-icon").innerHTML = `<use href="#${isSpeaking ? "i-stop" : "i-speaker"}"/>`;
}

// Browsers load the voice list late; wait for it (max 1.5 s) before choosing.
function voicesReady() {
  return new Promise((resolve) => {
    if (!synth) return resolve([]);
    if (synth.getVoices().length) return resolve(synth.getVoices());
    const timer = setTimeout(() => resolve(synth.getVoices()), 1500);
    synth.addEventListener("voiceschanged", () => { clearTimeout(timer); resolve(synth.getVoices()); }, { once: true });
  });
}

const BCP47 = { en: "en-US", ms: "ms-MY", zh: "zh-CN" };

// Returns true if a voice for the chosen language exists on this device.
// Without one it still tries (some phones speak by language tag alone).
async function speak(parts) {
  if (!synth) return false;
  await voicesReady();
  synth.cancel();
  const voice = pickVoice();
  // One utterance per part: long single utterances get cut off on some Android phones.
  const list = parts.filter(Boolean);
  list.forEach((text, i) => {
    const u = new SpeechSynthesisUtterance(text);
    if (voice) u.voice = voice;
    u.lang = voice ? voice.lang : BCP47[lang];
    u.rate = 0.9;
    if (i === 0) u.onstart = () => setPlayButton(true);
    if (i === list.length - 1) { u.onend = () => setPlayButton(false); u.onerror = () => setPlayButton(false); }
    synth.speak(u);
  });
  return !!voice;
}

function stopSpeech() { if (synth) synth.cancel(); setPlayButton(false); }

function speechParts(r) {
  return [r.warning ? `${t("careful")}. ${r.warning_text}` : "", r.what, r.meaning, r.action];
}

// ---------------------------------------------------------------------------
// Image handling: resize and re-encode in the browser. Drawing to a canvas
// drops EXIF data, including GPS location.
// ---------------------------------------------------------------------------
async function prepareImage(file) {
  const MAX = 1280;
  let bmp;
  try {
    bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch (e) {
    bmp = await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = reject;
      img.src = URL.createObjectURL(file);
    });
  }
  const w = bmp.width, h = bmp.height;
  const scale = Math.min(1, MAX / Math.max(w, h));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
  const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
  return { dataUrl, base64: dataUrl.split(",")[1] };
}

// ---------------------------------------------------------------------------
// Flow
// ---------------------------------------------------------------------------
async function handleFile(file) {
  if (!file) return;
  let img;
  try {
    img = await prepareImage(file);
  } catch (e) {
    return showError("err_image");
  }
  $("preview").src = img.dataUrl;
  $("thumb").src = img.dataUrl;
  show("busy");

  let res, data;
  try {
    res = await fetch("/api/explain", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image: img.base64, lang }),
    });
    data = await res.json();
  } catch (e) {
    return showError("err_network");
  }
  if (!res.ok) {
    const code = data && data.error;
    return showError(code === "rate_limited" || code === "daily_cap" ? "err_busy"
                   : code === "bad_request" || code === "too_large" ? "err_image" : "err_server");
  }
  lastResult = data;
  renderResult(data, true);
}

function renderResult(r, autoSpeak) {
  $("warn").hidden = !r.warning;
  $("warn-text").textContent = r.warning_text || "";
  $("r-what").textContent = r.readable === false && !r.what ? t("unreadable") : r.what;
  $("r-meaning").textContent = r.meaning;
  $("r-action").textContent = r.action;
  show("result");
  setPlayButton(false);
  $("no-voice").hidden = true;
  if (autoSpeak) {
    speak(speechParts(r)).then((hasVoice) => {
      $("no-voice").textContent = t("no_voice");
      $("no-voice").hidden = hasVoice || !synth;
    });
  }
}

function showError(key) {
  stopSpeech();
  $("error-text").textContent = t(key);
  show("error");
  speak([t(key)]);
}

function goHome() {
  stopSpeech();
  $("in-camera").value = "";
  $("in-album").value = "";
  show("home");
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------
$("btn-camera").addEventListener("click", () => { unlockSpeech(); $("in-camera").click(); });
$("btn-album").addEventListener("click", () => { unlockSpeech(); $("in-album").click(); });
$("in-camera").addEventListener("change", (e) => handleFile(e.target.files[0]));
$("in-album").addEventListener("change", (e) => handleFile(e.target.files[0]));
$("btn-play").addEventListener("click", () => {
  if (speaking) return stopSpeech();
  if (lastResult) speak(speechParts(lastResult));
});
$("btn-again").addEventListener("click", goHome);
$("btn-retry").addEventListener("click", goHome);
document.querySelectorAll(".langs button").forEach((b) => b.addEventListener("click", () => {
  lang = b.dataset.lang;
  localStorage.setItem("lang", lang);
  stopSpeech();
  applyLang();
}));
if (synth) synth.onvoiceschanged = () => {}; // some browsers load voices lazily

applyLang();
show("home");
