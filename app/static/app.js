// People Counter dashboard: polls /api/status every second and talks to the
// local backend. Nothing is stored in the browser.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("settings-form");
let cameraState = "stopped";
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

function selectedSource() {
  return document.querySelector('input[name="source"]:checked').value;
}

// ---------- live status ----------
function directionLabels(dir) {
  const inWord = dir === "left" ? "left" : "right";
  const outWord = dir === "left" ? "right" : "left";
  $("label-in").textContent = `IN (walking ${inWord})`;
  $("label-out").textContent = `OUT (walking ${outWord})`;
}

function renderStatus(s) {
  $("count-in").textContent = s.in;
  $("count-out").textContent = s.out;
  $("count-inside").textContent = s.inside;
  const unequal = s.inside !== 0;
  $("inside-box").classList.toggle("unequal", unequal);
  $("inside-state").textContent = unequal
    ? (s.inside > 0 ? "IN and OUT are NOT equal" : "More OUT than IN")
    : "IN and OUT are equal";
  directionLabels(s.in_direction);
  $("clock").textContent = s.time;

  // camera
  const cam = s.camera;
  const camText = { running: `Camera: on (${cam.fps} fps)`, starting: "Camera: connecting", error: "Camera: problem", stopped: "Camera: off" };
  chip($("chip-camera"), camText[cam.state] || cam.state, { running: "ok", starting: "warn", error: "err" }[cam.state]);
  $("camera-message").textContent = cam.message;
  if (cam.state !== cameraState) {
    cameraState = cam.state;
    setVideo(cam.state === "running");
  }

  // model
  const m = s.model;
  if (m === "ready") chip($("chip-model"), "AI: ready", "ok");
  else if (m.startsWith("error")) chip($("chip-model"), "AI: error", "err");
  else chip($("chip-model"), m === "loading" ? "AI: loading" : "AI: not loaded", "warn");

  // alert
  const a = s.alert;
  if (!a.enabled) chip($("chip-alert"), "Alerts: turned off", "");
  else if (a.active) chip($("chip-alert"), `Alert period: ON until ${a.end}`, unequal ? "warn" : "ok");
  else chip($("chip-alert"), `Alert period: starts ${a.start}`, "");
  $("alert-summary").textContent = !a.enabled
    ? "SMS alerts are turned off in Settings."
    : a.receiver
      ? `Between ${a.start} and ${a.end}, an SMS goes to ${a.receiver} if IN ≠ OUT.`
      : "No receiver phone number yet. Enter it in Settings > Alert and press Save.";

  const log = $("sms-log");
  log.innerHTML = "";
  if (!s.sms_log.length) {
    log.innerHTML = '<li class="muted">No SMS sent yet.</li>';
  }
  for (const e of s.sms_log) {
    const li = document.createElement("li");
    li.className = e.ok ? "ok" : "fail";
    const kind = { unequal: "Alert", all_clear: "All clear", test: "Test" }[e.kind] || e.kind;
    li.textContent = `${e.time}  ${kind}: ${e.ok ? "sent" : "FAILED"} - ${e.info}`;
    log.appendChild(li);
  }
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
    renderStatus(await api("/api/status"));
  } catch (e) {
    chip($("chip-camera"), "Dashboard: disconnected", "err");
  }
  setTimeout(poll, 1000);
}

// ---------- settings ----------
function fillSettings(s) {
  for (const el of form.elements) {
    if (!el.name || !(el.name in s)) continue;
    if (el.type === "checkbox") el.checked = !!s[el.name];
    else el.value = s[el.name] ?? "";
  }
  for (const key of ["sms_gateway_password", "sms_gateway_api_key", "dashboard_password"]) {
    const el = form.elements[key];
    el.value = "";
    el.placeholder = s[key + "_set"] ? "(saved - type to change)" : "(not set)";
  }
  $("line-pos-out").textContent = Math.round(form.elements.line_position.value * 100) + "%";

  document.querySelector(`input[name="source"][value="${s.camera_source_default || "webcam"}"]`).checked = true;
  $("phone-url").value = s.phone_stream_url || "";
  $("phone-url").hidden = selectedSource() !== "phone";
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
  $("save-status").textContent = "Saving...";
  try {
    const res = await api("/api/settings", data);
    fillSettings(res.settings);
    $("save-status").textContent = "";
    toast("Settings saved and applied.");
  } catch (e) {
    $("save-status").textContent = "";
    toast(e.message, true);
  }
});

form.elements.line_position.addEventListener("input", (ev) => {
  $("line-pos-out").textContent = Math.round(ev.target.value * 100) + "%";
});

// ---------- buttons ----------
document.querySelectorAll('input[name="source"]').forEach((r) =>
  r.addEventListener("change", () => ($("phone-url").hidden = selectedSource() !== "phone")));

$("btn-start").addEventListener("click", async () => {
  const body = { source: selectedSource(), phone_stream_url: $("phone-url").value };
  try {
    await api("/api/camera/start", body);
    toast("Starting camera... (the first start loads the AI model, this can take a minute)");
  } catch (e) {
    toast(e.message, true);
  }
});

$("btn-stop").addEventListener("click", () => api("/api/camera/stop").catch((e) => toast(e.message, true)));

$("btn-reset").addEventListener("click", async () => {
  if (!confirm("Reset IN and OUT to zero?")) return;
  await api("/api/counts/reset", {}).catch((e) => toast(e.message, true));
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
  // stream dropped: try again in 2 s if the camera is still running
  if (cameraState === "running") setTimeout(() => setVideo(true), 2000);
});

loadSettings();
poll();
