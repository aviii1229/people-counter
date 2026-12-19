// People Counter dashboard. Polls /api/status every second and talks to the
// local backend. The browser stores only one flag: that the privacy note was closed.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("settings-form");
const SECRETS = ["sms_gateway_password", "sms_gateway_api_key", "dashboard_password"];
let cameraState = "stopped";
let lastCount = null;
let settingsLoaded = false;

// ---------- helpers ----------
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const resp = await fetch(path, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data.ok === false) throw new Error(data.error || `Request failed (${resp.status})`);
  return data;
}

let toastTimer;
function toast(text, isError = false) {
  const t = $("toast");
  t.textContent = text;
  t.className = "toast" + (isError ? " err" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError ? 7000 : 3500);
}

function chip(el, text, cls) {
  el.textContent = text;
  el.className = "chip" + (cls ? " " + cls : "");
}

const signed = (n) => (n > 0 ? "+" + n : String(n));

function minutesUntil(nowHHMMSS, targetHHMM) {
  const [h, m, s] = nowHHMMSS.split(":").map(Number);
  const [th, tm] = targetHHMM.split(":").map(Number);
  let diff = (th * 60 + tm) - (h * 60 + m + s / 60);
  if (diff <= 0) diff += 24 * 60;
  return Math.ceil(diff);
}

function humanMinutes(min) {
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h} h ${m} min` : `${m} min`;
}

// ---------- the count ----------
function renderCount(s) {
  const c = s.count;
  const card = $("count-card");
  const value = $("count-value");
  value.textContent = signed(c);
  card.classList.toggle("zero", c === 0);
  card.classList.toggle("positive", c > 0);
  card.classList.toggle("negative", c < 0);
  $("count-state").textContent =
    c > 0 ? `${c} more went in than came out` :
    c < 0 ? `${-c} more came out than went in` :
    "Balanced: as many came out as went in";

  if (lastCount !== null && c !== lastCount) {
    value.classList.add("bump");
    setTimeout(() => value.classList.remove("bump"), 220);
  }
  lastCount = c;

  const n = s.in_view;
  $("in-view").textContent = n === 0 ? "Nobody in view"
    : `${n} ${n === 1 ? "person" : "people"} in view: counted when they leave`;

  const lc = s.last_change;
  $("last-change").textContent = lc ? `Last change ${signed(lc.delta)} at ${lc.time}` : "No movement yet";

  const left = s.in_direction === "left";
  $("legend-plus").textContent = left ? "Right → left" : "Left → right";
  $("legend-minus").textContent = left ? "Left → right" : "Right → left";
}

// ---------- alert ----------
function renderAlert(s) {
  const a = s.alert;
  const box = $("alert-status");
  box.classList.toggle("on", a.enabled && a.active && s.count > 0);
  box.classList.toggle("calm", a.enabled && a.active && s.count <= 0);
  if (!a.enabled) {
    $("alert-big").textContent = "Alerts are off";
    $("alert-sub").textContent = "Turn them on in Settings > Alert.";
    chip($("chip-alert"), "Alerts: off", "");
  } else if (a.active) {
    $("alert-big").textContent = `Watching now, until ${a.end}`;
    $("alert-sub").textContent = s.count > 0 ? "Count is positive: SMS is sent." : "Count is not positive: no SMS.";
    chip($("chip-alert"), `Alert period ON until ${a.end}`, s.count > 0 ? "warn" : "ok");
  } else {
    const wait = humanMinutes(minutesUntil(s.time, a.start));
    $("alert-big").textContent = `Starts at ${a.start}`;
    $("alert-sub").textContent = `In ${wait}. Until then it only counts.`;
    chip($("chip-alert"), `Alerts from ${a.start}`, "");
  }

  const again = a.repeat === "once" ? "One SMS per period." : "Another SMS if the count rises.";
  $("alert-rule").textContent = a.receiver
    ? `Between ${a.start} and ${a.end}, if the count is above 0, an SMS goes to ${a.receiver}. ${again}`
    : "No receiver phone number yet. Enter it in Settings > Alert and press Save.";

  const log = $("sms-log");
  log.innerHTML = "";
  for (const e of s.sms_log) {
    const li = document.createElement("li");
    li.className = e.ok ? "ok" : "fail";
    const kind = e.kind === "test" ? "Test SMS" : "Alert SMS";
    li.textContent = `${e.time}  ${kind} ${e.ok ? "sent" : "FAILED"}: ${e.info}`;
    log.appendChild(li);
  }
}

// ---------- camera / model ----------
function renderCamera(s) {
  const cam = s.camera;
  const text = { running: `Camera: on (${cam.fps} fps)`, starting: "Camera: connecting", error: "Camera: problem", stopped: "Camera: off" };
  chip($("chip-camera"), text[cam.state] || cam.state, { running: "ok", starting: "warn", error: "err" }[cam.state]);
  $("camera-message").textContent = cam.message;
  if (cam.state !== cameraState) {
    cameraState = cam.state;
    setVideo(cam.state === "running");
  }

  const m = s.model;
  if (m === "ready") chip($("chip-model"), "AI: ready", "ok");
  else if (m.startsWith("error")) chip($("chip-model"), "AI: error", "err");
  else chip($("chip-model"), m === "loading" ? "AI: loading" : "AI: not loaded", "warn");
}

function setVideo(on) {
  const img = $("video");
  if (on) {
    img.src = "/video?t=" + Date.now();
    img.hidden = false;
    $("video-placeholder").hidden = true;
  } else {
    img.removeAttribute("src");
    img.hidden = true;
    $("video-placeholder").hidden = false;
    $("video-placeholder").textContent = cameraState === "starting" ? "Connecting to camera..." : "Camera is off";
  }
}

async function poll() {
  try {
    const s = await api("/api/status");
    $("clock").textContent = s.time;
    renderCount(s);
    renderAlert(s);
    renderCamera(s);
  } catch (e) {
    chip($("chip-camera"), "Dashboard: disconnected", "err");
  }
  setTimeout(poll, 1000);
}

// ---------- settings ----------
function showPercent(name, outId) {
  $(outId).textContent = Math.round(form.elements[name].value * 100) + "%";
}

function fillSettings(s) {
  for (const el of form.elements) {
    if (!el.name || !(el.name in s)) continue;
    if (el.type === "checkbox") el.checked = !!s[el.name];
    else el.value = s[el.name] ?? "";
  }
  for (const key of SECRETS) {
    form.elements[key].value = "";
    form.elements[key].placeholder = s[key + "_set"] ? "(saved - type to change)" : "(not set)";
  }
  showPercent("line_position", "line-pos-out");
  showPercent("line_margin", "margin-out");

  const src = s.camera_source_default || "webcam";
  document.querySelector(`input[name="source"][value="${src}"]`).checked = true;
  $("phone-url").value = s.phone_stream_url || "";
  $("phone-url").hidden = src !== "phone";
  settingsLoaded = true;
}

async function loadSettings() {
  try {
    fillSettings(await api("/api/settings"));
  } catch (e) {
    toast("Could not load settings: " + e.message, true);
  }
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!settingsLoaded) return;
  const data = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    data[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  data.line_position = parseFloat(data.line_position);
  data.line_margin = parseFloat(data.line_margin);
  $("save-status").textContent = "Saving...";
  try {
    const res = await api("/api/settings", data);
    fillSettings(res.settings);
    toast("Settings saved and applied.");
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("save-status").textContent = "";
  }
});

form.elements.line_position.addEventListener("input", () => showPercent("line_position", "line-pos-out"));
form.elements.line_margin.addEventListener("input", () => showPercent("line_margin", "margin-out"));

// ---------- buttons ----------
const selectedSource = () => document.querySelector('input[name="source"]:checked').value;
document.querySelectorAll('input[name="source"]').forEach((r) =>
  r.addEventListener("change", () => ($("phone-url").hidden = selectedSource() !== "phone")));

$("btn-start").addEventListener("click", async () => {
  try {
    await api("/api/camera/start", { source: selectedSource(), phone_stream_url: $("phone-url").value });
    toast("Starting camera... (the first start loads the AI model and can take a minute)");
  } catch (e) {
    toast(e.message, true);
  }
});

$("btn-stop").addEventListener("click", () => api("/api/camera/stop", {}).catch((e) => toast(e.message, true)));

$("btn-reset").addEventListener("click", async () => {
  if (!confirm("Reset the count to 0?")) return;
  await api("/api/count/reset", {}).catch((e) => toast(e.message, true));
});

$("btn-test-sms").addEventListener("click", async (ev) => {
  ev.target.disabled = true;
  try {
    const res = await api("/api/sms/test", {});
    toast("Test SMS sent. " + res.info);
  } catch (e) {
    toast("Test SMS failed: " + e.message, true);
  } finally {
    ev.target.disabled = false;
  }
});

$("video").addEventListener("error", () => {
  if (cameraState === "running") setTimeout(() => setVideo(true), 2000);
});

// ---------- privacy note ----------
const PRIVACY_KEY = "people-counter-privacy-ok";
const privacyCard = $("privacy-card");
const remembered = () => { try { return localStorage.getItem(PRIVACY_KEY) === "1"; } catch { return false; } };
if (!remembered()) privacyCard.hidden = false;
$("privacy-accept").addEventListener("click", () => {
  try { localStorage.setItem(PRIVACY_KEY, "1"); } catch { /* private mode: just close it */ }
  privacyCard.hidden = true;
});
$("privacy-more").addEventListener("click", () => {
  const access = $("access-details");   // dashboard password: who may open this page
  access.open = true;
  access.scrollIntoView({ behavior: "smooth", block: "center" });
  setTimeout(() => form.elements.dashboard_password.focus({ preventScroll: true }), 400);
});

loadSettings();
poll();
