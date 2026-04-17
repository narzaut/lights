let editingName = null;
let currentMode = "color";
let isOn = false;
let activePresetName = null;
let brightnessTimer = null;

// ── Boot ──────────────────────────────────────────────────────────────────────

async function boot() {
  const { devices } = await api("GET", "/api/status");
  if (devices === 0) document.getElementById("noDevices").style.display = "block";
  await Promise.all([loadPresets(), checkDevices()]);
}

// ── Device status ─────────────────────────────────────────────────────────────

function renderDeviceStatus(pills) {
  document.getElementById("deviceStatus").innerHTML = pills.map(p => `
    <div class="device-pill ${p.cls}">
      <span class="device-dot"></span>
      <span>${esc(p.name)}</span>
      ${p.ip && p.ip !== "Auto" ? `<span class="device-ip">${esc(p.ip)}</span>` : ""}
    </div>`).join("");
}

async function checkDevices() {
  const { devices } = await api("GET", "/api/status");
  if (devices === 0) return;

  // Show "checking" placeholders until we get real data
  // We don't know names yet, so show generic pills
  // (They'll be replaced immediately when the real response arrives)
  const statuses = await api("GET", "/api/devices");
  renderDeviceStatus(statuses.map(s => ({
    name: s.name,
    ip:   s.ip,
    cls:  s.online ? "online" : "offline",
  })));
}

// ── Presets ───────────────────────────────────────────────────────────────────

async function loadPresets() {
  const presets = await api("GET", "/api/presets");
  renderPresets(presets);
}

function renderPresets(presets) {
  const el = document.getElementById("presets");
  if (!presets.length) {
    el.innerHTML = '<p class="empty-state">No presets yet — create one below.</p>';
    return;
  }
  el.innerHTML = presets.map(p => {
    const bg  = p.mode === "color" ? p.color : tempToHex(p.color_temp ?? 50);
    const fg  = isLight(bg) ? "#000" : "#fff";
    const meta = p.mode === "color"
      ? `${p.brightness}%`
      : `${p.brightness}% · ${tempLabel(p.color_temp)}`;
    const active = p.name === activePresetName ? " active" : "";
    return `
      <div class="preset-card${active}" style="background:${bg};color:${fg}" data-name="${esc(p.name)}" onclick="applyPreset('${esc(p.name)}')">
        <span class="preset-edit" onclick="event.stopPropagation();openModal('${esc(p.name)}')">&#9998;</span>
        <div>
          <div class="preset-name">${esc(p.name)}</div>
          <div class="preset-meta">${meta}</div>
        </div>
      </div>`;
  }).join("");
}

function tempLabel(pct) {
  return pct < 30 ? "warm" : pct > 70 ? "cool" : "neutral";
}

// ── Apply / power ─────────────────────────────────────────────────────────────

async function applyPreset(name) {
  const card = Array.from(document.querySelectorAll(".preset-card")).find(c => c.dataset.name === name);
  if (card) {
    card.classList.add("applying");
    setTimeout(() => card.classList.remove("applying"), 500);
  }

  await api("POST", `/api/presets/${encodeURIComponent(name)}/apply`);

  activePresetName = name;
  isOn = true;
  updatePowerBtn();
  const presets = await api("GET", "/api/presets");
  const p = presets.find(x => x.name === name);
  if (p) {
    const slider = document.getElementById("brightnessSlider");
    slider.value = p.brightness;
    document.getElementById("brightnessVal").textContent = p.brightness + "%";
  }
  document.querySelectorAll(".preset-card").forEach(c => {
    c.classList.toggle("active", c.dataset.name === name);
  });
}

async function reconnect() {
  const btn = document.getElementById("reconnectBtn");
  if (btn.classList.contains("spinning")) return;
  btn.classList.add("spinning");
  btn.classList.remove("done");

  document.querySelectorAll(".device-pill").forEach(el => {
    el.className = "device-pill checking";
  });
  const stepEl = document.getElementById("scanStepText");
  stepEl.textContent = "Starting scan\u2026";
  stepEl.classList.remove("scan-failed");
  document.getElementById("scanBanner").style.display = "block";

  await api("POST", "/api/reconnect");

  try {
    // Poll until background scan finishes (scanning flag clears)
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 1500));
      const { scanning, devices, scan_step } = await api("GET", "/api/status");
      if (scan_step) {
        stepEl.textContent = scan_step;
        if (scan_step.startsWith("Failed:")) stepEl.classList.add("scan-failed");
      }
      if (!scanning) {
        document.getElementById("noDevices").style.display = devices === 0 ? "block" : "none";
        break;
      }
    }
  } finally {
    document.getElementById("scanBanner").style.display = "none";
    stepEl.textContent = "Scanning network for bulbs\u2026";
    stepEl.classList.remove("scan-failed");
    btn.classList.remove("spinning");
    btn.classList.add("done");
    setTimeout(() => btn.classList.remove("done"), 1500);
  }

  await checkDevices();
}

function onBrightnessSlide(val) {
  document.getElementById("brightnessVal").textContent = val + "%";
  clearTimeout(brightnessTimer);
  brightnessTimer = setTimeout(() => api("POST", "/api/brightness", { brightness: parseInt(val) }), 200);
}

async function togglePower() {
  isOn = !isOn;
  await api("POST", isOn ? "/api/on" : "/api/off");
  updatePowerBtn();
  if (!isOn) {
    activePresetName = null;
    document.querySelectorAll(".preset-card").forEach(c => c.classList.remove("active"));
  }
}

function updatePowerBtn() {
  document.getElementById("powerBtn").classList.toggle("on", isOn);
}

// ── Modal ─────────────────────────────────────────────────────────────────────

async function openModal(name) {
  editingName = name;
  const isEdit = name !== null;

  document.getElementById("modalTitle").textContent = isEdit ? "Edit Preset" : "New Preset";
  document.getElementById("btnDelete").style.display = isEdit ? "inline-block" : "none";

  if (isEdit) {
    const presets = await api("GET", "/api/presets");
    const p = presets.find(x => x.name === name);
    if (!p) return;
    document.getElementById("presetName").value    = p.name;
    document.getElementById("brightness").value    = p.brightness;
    document.getElementById("brightnessLabel").textContent = p.brightness;
    document.getElementById("colorPicker").value   = p.color ?? "#ffffff";
    document.getElementById("colorTemp").value     = p.color_temp ?? 50;
    setMode(p.mode ?? "color");
  } else {
    document.getElementById("presetName").value    = "";
    document.getElementById("brightness").value    = 100;
    document.getElementById("brightnessLabel").textContent = 100;
    document.getElementById("colorPicker").value   = "#ff6600";
    document.getElementById("colorTemp").value     = 50;
    setMode("color");
  }

  const overlay = document.getElementById("overlay");
  overlay.style.display = "flex";
  requestAnimationFrame(() => overlay.classList.add("open"));
  setTimeout(() => document.getElementById("presetName").focus(), 420);
}

function closeModal() {
  const overlay = document.getElementById("overlay");
  overlay.classList.remove("open");
  setTimeout(() => { overlay.style.display = "none"; }, 420);
  editingName = null;
}

function onOverlayClick(e) {
  if (e.target === document.getElementById("overlay")) closeModal();
}

function setMode(mode) {
  currentMode = mode;
  document.getElementById("btnModeColor").classList.toggle("active", mode === "color");
  document.getElementById("btnModeWhite").classList.toggle("active", mode === "white");
  document.getElementById("colorSection").style.display = mode === "color" ? "block" : "none";
  document.getElementById("whiteSection").style.display = mode === "white" ? "block" : "none";
}

async function savePreset() {
  const name = document.getElementById("presetName").value.trim();
  if (!name) { document.getElementById("presetName").focus(); return; }

  const payload = {
    name,
    mode:        currentMode,
    color:       document.getElementById("colorPicker").value,
    color_temp:  parseInt(document.getElementById("colorTemp").value, 10),
    brightness:  parseInt(document.getElementById("brightness").value, 10),
  };

  if (editingName) {
    await api("PUT", `/api/presets/${encodeURIComponent(editingName)}`, payload);
  } else {
    await api("POST", "/api/presets", payload);
  }

  closeModal();
  await loadPresets();
}

async function deletePreset() {
  if (!editingName) return;
  if (editingName === activePresetName) activePresetName = null;
  await api("DELETE", `/api/presets/${encodeURIComponent(editingName)}`);
  closeModal();
  await loadPresets();
}

// ── Helpers ───────────────────────────────────────────────────────────────────

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  return (await fetch(path, opts)).json();
}

function tempToHex(pct) {
  const warm  = [255, 170, 68];
  const white = [255, 255, 255];
  const cool  = [170, 200, 255];
  const [a, b, t] = pct <= 50
    ? [warm,  white, pct / 50]
    : [white, cool,  (pct - 50) / 50];
  return `#${[0,1,2].map(i => Math.round(a[i] + (b[i]-a[i])*t).toString(16).padStart(2,"0")).join("")}`;
}

function isLight(color) {
  const [r, g, b] = color.startsWith("#")
    ? [1,3,5].map(i => parseInt(color.slice(i, i+2), 16))
    : color.match(/\d+/g).map(Number);
  return (r*299 + g*587 + b*114) / 1000 > 160;
}

function esc(s) {
  return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

boot();
