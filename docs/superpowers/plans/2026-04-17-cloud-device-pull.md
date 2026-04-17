# Cloud Device Pull Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the reconnect button pull new `dj` (wifi light bulb) devices from Tuya Cloud and auto-provision them, with live scan-step reporting in the UI.

**Architecture:** Expand `BulbController.cloud_sync()` into `cloud_pull()` that also adds new devices. Update `_reload()` to show IP-less devices as offline. Update `_rediscover()` to scan for IP-less devices. Add `scan_step` tracking through the backend and expose it via `/api/status`. Frontend renders live step text in the scan banner.

**Tech Stack:** Python 3, tinytuya (Cloud + BulbDevice + deviceScan), FastAPI, vanilla JS/HTML/CSS

---

## File structure

| File | Change |
|---|---|
| `bulbs.py` | Rename `cloud_sync` → `cloud_pull` (expand), update `_reload`, `_rediscover`, `reconnect`, `device_statuses`, add `scan_step` |
| `main.py` | Add `scan_step` to `/api/status` response |
| `static/index.html` | Wrap scan banner text in `<span id="scanStepText">` |
| `static/app.js` | Read `scan_step` from poll response, update banner text, handle failed state |
| `static/style.css` | Add `.scan-failed` style for red error text in banner |

No new files. No test files (this project has no test suite).

---

### Task 1: Add `scan_step` attribute and update `__init__`

**Files:**
- Modify: `bulbs.py:22-27` (the `__init__` method)

- [ ] **Step 1: Add `scan_step` field to `BulbController.__init__`**

Current code (lines 22–27):

```python
    def __init__(self):
        self.devices: list = []
        self._meta: list[dict] = []
        self.scanning: bool = False
        self._reload()
```

Change to:

```python
    def __init__(self):
        self.devices: list = []
        self._meta: list[dict] = []
        self.scanning: bool = False
        self.scan_step: str | None = None
        self._reload()
```

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: add scan_step attribute to BulbController"
```

---

### Task 2: Rename `cloud_sync` → `cloud_pull` and add new-device provisioning

**Files:**
- Modify: `bulbs.py:125-150` (the `cloud_sync` method)

- [ ] **Step 1: Replace `cloud_sync` with `cloud_pull`**

Current code (lines 125–150):

```python
    def cloud_sync(self):
        """Fetch fresh local keys from Tuya Cloud and update devices.json."""
        if not TUYA_CONF.exists() or not DEVICES_FILE.exists():
            return

        with open(TUYA_CONF) as f:
            conf = json.load(f)

        cloud = tinytuya.Cloud(
            apiRegion=conf["apiRegion"],
            apiKey=conf["apiKey"],
            apiSecret=conf["apiSecret"],
        )
        cloud_devices = cloud.getdevices()
        if not isinstance(cloud_devices, list):
            print(f"Cloud sync failed: {cloud_devices}", file=sys.stderr)
            return

        cloud_by_id = {d["id"]: d for d in cloud_devices}

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        changed = False
        for d in data:
            cloud_dev = cloud_by_id.get(d["id"])
            if not cloud_dev:
                continue
            new_key = cloud_dev.get("key")
            if new_key and new_key != d.get("key"):
                d["key"] = new_key
                changed = True

        if changed:
            with open(DEVICES_FILE, "w") as f:
                json.dump(data, f, indent=4)
```

Replace with:

```python
    def _build_mapping(self, cloud: tinytuya.Cloud, device_id: str) -> dict | None:
        """Fetch DP mapping from Tuya Cloud for a device. Returns None on failure."""
        try:
            result = cloud.getdps(device_id)
            if not isinstance(result, dict) or "result" not in result:
                return None
            functions = result["result"].get("functions")
            if not isinstance(functions, list):
                return None
            mapping = {}
            for fn in functions:
                dp_id = fn.get("dp_id")
                if dp_id is None:
                    continue
                values_str = fn.get("values", "{}")
                try:
                    values = json.loads(values_str) if values_str not in ("{}", "") else {}
                except json.JSONDecodeError:
                    values = {}
                mapping[str(dp_id)] = {
                    "code": fn["code"],
                    "type": fn["type"],
                    "values": values,
                }
            return mapping if mapping else None
        except Exception as e:
            print(f"Failed to fetch mapping for {device_id}: {e}", file=sys.stderr)
            return None

    def cloud_pull(self) -> int:
        """Pull dj devices from Tuya Cloud. Update keys for existing devices,
        add new devices with mapping. Returns count of new devices added."""
        if not TUYA_CONF.exists() or not DEVICES_FILE.exists():
            return 0

        with open(TUYA_CONF) as f:
            conf = json.load(f)

        cloud = tinytuya.Cloud(
            apiRegion=conf["apiRegion"],
            apiKey=conf["apiKey"],
            apiSecret=conf["apiSecret"],
        )
        cloud_devices = cloud.getdevices()
        if not isinstance(cloud_devices, list):
            print(f"Cloud pull failed: {cloud_devices}", file=sys.stderr)
            return 0

        # Only interested in wifi light bulbs
        dj_devices = [d for d in cloud_devices if d.get("category") == "dj"]
        cloud_by_id = {d["id"]: d for d in dj_devices}

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        local_ids = {d["id"] for d in data}
        changed = False
        new_count = 0

        # Update keys for existing devices
        for d in data:
            cloud_dev = cloud_by_id.get(d["id"])
            if not cloud_dev:
                continue
            new_key = cloud_dev.get("key")
            if new_key and new_key != d.get("key"):
                d["key"] = new_key
                changed = True

        # Add new dj devices not yet in devices.json
        for cloud_dev in dj_devices:
            dev_id = cloud_dev["id"]
            if dev_id in local_ids:
                continue
            mapping = self._build_mapping(cloud, dev_id)
            if not mapping:
                print(f"Skipping new device {dev_id}: no mapping", file=sys.stderr)
                continue
            entry = {
                "name": cloud_dev.get("name", dev_id),
                "id": dev_id,
                "key": cloud_dev.get("key", ""),
                "category": cloud_dev.get("category", "dj"),
                "product_name": cloud_dev.get("product_name", ""),
                "product_id": cloud_dev.get("product_id", ""),
                "model": cloud_dev.get("model", ""),
                "sub": cloud_dev.get("sub", False),
                "icon": cloud_dev.get("icon", ""),
                "mapping": mapping,
                "ip": "",
                "version": "",
            }
            data.append(entry)
            local_ids.add(dev_id)
            changed = True
            new_count += 1
            print(f"Added new device: {entry['name']} ({dev_id})", file=sys.stderr)

        if changed:
            with open(DEVICES_FILE, "w") as f:
                json.dump(data, f, indent=4)

        return new_count
```

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: rename cloud_sync to cloud_pull, auto-provision new dj devices"
```

---

### Task 3: Update `_reload` to show IP-less devices as offline

**Files:**
- Modify: `bulbs.py:29-53` (the `_reload` method)

- [ ] **Step 1: Update `_reload` to include IP-less devices in `_meta`**

Current code (lines 29–53):

```python
    def _reload(self):
        if not DEVICES_FILE.exists():
            self.devices = []
            self._meta = []
            return

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        devices, meta = [], []
        for d in data:
            ip = d.get("ip")
            if not ip:
                continue
            try:
                version = float(str(d.get("ver", d.get("version", "3.3"))))
                bulb = tinytuya.BulbDevice(
                    dev_id=d["id"],
                    address=ip,
                    local_key=d["key"],
                    version=version,
                )
                bulb.set_socketTimeout(4)
                devices.append(bulb)
                meta.append({
                    "name": d.get("name", d["id"]),
                    "ip":   d.get("ip", "Auto"),
                    "id":   d["id"],
                })
            except Exception as e:
                print(f"Skipping device {d.get('id', '?')}: {e}", file=sys.stderr)

        self.devices = devices
        self._meta = meta
```

Replace with:

```python
    def _reload(self):
        if not DEVICES_FILE.exists():
            self.devices = []
            self._meta = []
            return

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        devices, meta = [], []
        for d in data:
            ip = d.get("ip")
            if not ip:
                # No IP — can't create a BulbDevice, but show it as offline in meta
                meta.append({
                    "name": d.get("name", d["id"]),
                    "ip":   "",
                    "id":   d["id"],
                })
                continue
            try:
                version = float(str(d.get("ver", d.get("version", "3.3"))))
                bulb = tinytuya.BulbDevice(
                    dev_id=d["id"],
                    address=ip,
                    local_key=d["key"],
                    version=version,
                )
                bulb.set_socketTimeout(4)
                devices.append(bulb)
                meta.append({
                    "name": d.get("name", d["id"]),
                    "ip":   d.get("ip", "Auto"),
                    "id":   d["id"],
                })
            except Exception as e:
                print(f"Skipping device {d.get('id', '?')}: {e}", file=sys.stderr)

        self.devices = devices
        self._meta = meta
```

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: show IP-less devices as offline in _meta"
```

---

### Task 4: Update `device_statuses` to include IP-less devices

**Files:**
- Modify: `bulbs.py:165-182` (the `device_statuses` method)

- [ ] **Step 1: Rewrite `device_statuses` to handle IP-less devices**

Current code (lines 165–182):

```python
    def device_statuses(self) -> list[dict]:
        results = [False] * len(self.devices)

        def check(i, device):
            try:
                s = device.status()
                results[i] = isinstance(s, dict) and "Error" not in s
            except Exception:
                results[i] = False

        threads = [threading.Thread(target=check, args=(i, d)) for i, d in enumerate(self.devices)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=6)

        return [
            {**self._meta[i], "online": results[i]}
            for i in range(len(self.devices))
        ]
```

Replace with:

```python
    def device_statuses(self) -> list[dict]:
        results = [False] * len(self.devices)

        def check(i, device):
            try:
                s = device.status()
                results[i] = isinstance(s, dict) and "Error" not in s
            except Exception:
                results[i] = False

        threads = [threading.Thread(target=check, args=(i, d)) for i, d in enumerate(self.devices)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=6)

        statuses = []
        device_idx = 0
        for meta in self._meta:
            if meta.get("ip") == "":
                # IP-less device — always offline
                statuses.append({**meta, "online": False})
            else:
                # Device with IP — use the check result
                statuses.append({**meta, "online": results[device_idx]})
                device_idx += 1
        return statuses
```

Key insight: `self._meta` now has entries for both IP and IP-less devices, but `self.devices` only has BulbDevice objects for IP devices. The IP-less entries come first in meta (they hit the `if not ip` branch before any BulbDevice is created). But actually the order depends on devices.json ordering. The safe approach: walk `_meta` in order, and only consume from `results[]` when the entry has a non-empty IP (meaning it has a corresponding BulbDevice).

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: device_statuses includes IP-less devices as offline"
```

---

### Task 5: Update `_rediscover` to scan for IP-less devices and report steps

**Files:**
- Modify: `bulbs.py:82-122` (the `_rediscover` method)

- [ ] **Step 1: Update `_rediscover` to handle IP-less devices and set `scan_step`**

Current code (lines 82–122):

```python
    def _rediscover(self):
        """Scan the network for devices and update IPs in devices.json if changed."""
        if not DEVICES_FILE.exists():
            return

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        updated: dict[str, str] = {}  # device_id -> confirmed new ip
        updated_lock = threading.Lock()

        # 0. Quick-probe current IPs — skip heavy scan for reachable devices
        def quick_probe(d):
            if self._probe_ip(d.get("ip", ""), d):
                with updated_lock:
                    updated[d["id"]] = d["ip"]

        threads = [threading.Thread(target=quick_probe, args=(d,)) for d in data if d.get("ip")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

        already_found = set(updated)
        needs_scan = [d for d in data if d["id"] not in already_found]
        if not needs_scan:
            return  # all devices reachable, nothing to do

        # 1. UDP broadcast scan — tinytuya listens for device heartbeats
        scan_ids = {d["id"] for d in needs_scan}
        try:
            found = tinytuya.deviceScan(
                verbose=False,
                maxretry=3,
                color=False,
                poll=False,
                byID=True,
            )
            for dev_id, info in found.items():
                if dev_id in scan_ids and info.get("ip"):
                    with updated_lock:
                        updated[dev_id] = info["ip"]
        except Exception:
            pass

        # 2. TCP fallback: port-scan subnet then probe with credentials
        with updated_lock:
            missing = {d["id"]: d for d in needs_scan if d["id"] not in updated}
        if missing:
            prefix = self._local_prefix()
            candidates = self._scan_port_6668(prefix)

            jobs = [(ip, dev) for ip in candidates for dev in missing.values()]

            def probe(args):
                ip, dev = args
                return (dev["id"], ip) if self._probe_ip(ip, dev) else None

            with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
                for result in ex.map(probe, jobs):
                    if result:
                        dev_id, ip = result
                        with updated_lock:
                            if dev_id not in updated:
                                updated[dev_id] = ip

        # Write back only if something actually changed — atomic replace to avoid corruption
        changed = False
        for d in data:
            new_ip = updated.get(d["id"])
            if new_ip and new_ip != d.get("ip"):
                d["ip"] = new_ip
                changed = True

        if changed:
            with open(DEVICES_FILE, "w") as f:
                json.dump(data, f, indent=4)
```

Replace with:

```python
    def _rediscover(self):
        """Scan the network for devices and update IPs in devices.json if changed."""
        if not DEVICES_FILE.exists():
            return

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        updated: dict[str, dict] = {}  # device_id -> {"ip": str, "version": str}
        updated_lock = threading.Lock()

        # 0. Quick-probe current IPs — skip heavy scan for reachable devices
        self.scan_step = "Probing known IPs"
        def quick_probe(d):
            if self._probe_ip(d.get("ip", ""), d):
                with updated_lock:
                    updated[d["id"]] = {"ip": d["ip"], "version": d.get("ver", d.get("version", ""))}

        threads = [threading.Thread(target=quick_probe, args=(d,)) for d in data if d.get("ip")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)

        already_found = set(updated)
        needs_scan = [d for d in data if d["id"] not in already_found]
        if not needs_scan:
            return  # all devices reachable, nothing to do

        # 1. UDP broadcast scan — tinytuya listens for device heartbeats
        self.scan_step = "Scanning network (UDP)"
        scan_ids = {d["id"] for d in needs_scan}
        try:
            found = tinytuya.deviceScan(
                verbose=False,
                maxretry=3,
                color=False,
                poll=False,
                byID=True,
            )
            for dev_id, info in found.items():
                if dev_id in scan_ids and info.get("ip"):
                    with updated_lock:
                        updated[dev_id] = {"ip": info["ip"], "version": info.get("version", "")}
        except Exception:
            pass

        # 2. TCP fallback: port-scan subnet then probe with credentials
        with updated_lock:
            missing = {d["id"]: d for d in needs_scan if d["id"] not in updated}
        if missing:
            self.scan_step = "Scanning network (TCP)"
            prefix = self._local_prefix()
            candidates = self._scan_port_6668(prefix)

            jobs = [(ip, dev) for ip in candidates for dev in missing.values()]

            def probe(args):
                ip, dev = args
                return (dev["id"], ip) if self._probe_ip(ip, dev) else None

            with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
                for result in ex.map(probe, jobs):
                    if result:
                        dev_id, ip = result
                        with updated_lock:
                            if dev_id not in updated:
                                updated[dev_id] = {"ip": ip, "version": ""}

        # Write back only if something actually changed — atomic replace to avoid corruption
        changed = False
        for d in data:
            info = updated.get(d["id"])
            if not info:
                continue
            new_ip = info["ip"]
            if new_ip and new_ip != d.get("ip"):
                d["ip"] = new_ip
                changed = True
            new_ver = info.get("version", "")
            if new_ver and not d.get("ver") and not d.get("version"):
                d["version"] = new_ver
                changed = True
            # Also update version if it was empty and we now have one
            if new_ver and d.get("version") == "":
                d["version"] = new_ver
                changed = True

        if changed:
            with open(DEVICES_FILE, "w") as f:
                json.dump(data, f, indent=4)
```

Changes from the original:
- `updated` dict now holds `{"ip": ..., "version": ...}` instead of just a string
- Added `self.scan_step` assignments between stages
- Quick-probe only runs for devices with an IP (unchanged) — IP-less devices fall through to UDP/TCP stages
- UDP scan result now captures `info.get("version", "")`
- Write-back now also writes `version` for devices that had an empty version
- TCP probe result stores `version: ""` (version unknown from TCP probe alone)

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: _rediscover scans IP-less devices, reports scan_step, captures version"
```

---

### Task 6: Update `reconnect` to use `cloud_pull` and `scan_step`

**Files:**
- Modify: `bulbs.py:152-158` (the `reconnect` method)

- [ ] **Step 1: Replace `reconnect` method**

Current code (lines 152–158):

```python
    def reconnect(self):
        try:
            self.cloud_sync()
            self._rediscover()
            self._reload()
        finally:
            self.scanning = False
```

Replace with:

```python
    def reconnect(self):
        try:
            self.scan_step = "Pulling devices from cloud"
            new_count = self.cloud_pull()
            if new_count:
                self._reload()  # load new devices into _meta so they appear offline

            self.scan_step = "Probing known IPs"
            self._rediscover()
            self._reload()
            self.scan_step = None
        except Exception:
            self.scan_step = "Failed: " + (self.scan_step or "unknown step")
        finally:
            self.scanning = False
```

- [ ] **Step 2: Commit**

```bash
git add bulbs.py && git commit -m "feat: reconnect uses cloud_pull and scan_step tracking"
```

---

### Task 7: Add `scan_step` to `/api/status` endpoint

**Files:**
- Modify: `main.py:27-29` (the `status` endpoint)

- [ ] **Step 1: Add `scan_step` to the status response**

Current code (lines 27–29):

```python
@app.get("/api/status")
def status():
    return {"devices": len(bulbs.devices), "scanning": bulbs.scanning}
```

Replace with:

```python
@app.get("/api/status")
def status():
    return {"devices": len(bulbs.devices), "scanning": bulbs.scanning, "scan_step": bulbs.scan_step}
```

- [ ] **Step 2: Commit**

```bash
git add main.py && git commit -m "feat: expose scan_step in /api/status"
```

---

### Task 8: Update frontend scan banner HTML

**Files:**
- Modify: `static/index.html:35-37` (the scan banner div)

- [ ] **Step 1: Wrap banner text in a span for live updates**

Current code (lines 35–37):

```html
    <div id="scanBanner" class="banner" style="display:none">
      Scanning network for bulbs&hellip;
    </div>
```

Replace with:

```html
    <div id="scanBanner" class="banner" style="display:none">
      <span id="scanStepText">Scanning network for bulbs&hellip;</span>
    </div>
```

- [ ] **Step 2: Commit**

```bash
git add static/index.html && git commit -m "feat: wrap scan banner text in span for live updates"
```

---

### Task 9: Update frontend JS to read and render `scan_step`

**Files:**
- Modify: `static/app.js:100-122` (the `reconnect` function)

- [ ] **Step 1: Update the `reconnect` function to show live scan steps**

Current code (lines 100–122):

```javascript
async function reconnect() {
  const btn = document.getElementById("reconnectBtn");
  if (btn.classList.contains("spinning")) return;
  btn.classList.add("spinning");
  btn.classList.remove("done");

  document.querySelectorAll(".device-pill").forEach(el => {
    el.className = "device-pill checking";
  });
  document.getElementById("scanBanner").style.display = "block";

  await api("POST", "/api/reconnect");

  try {
    // Poll until background scan finishes (scanning flag clears)
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 1500));
      const { scanning, devices } = await api("GET", "/api/status");
      if (!scanning) {
        document.getElementById("noDevices").style.display = devices === 0 ? "block" : "none";
        break;
      }
    }
  } finally {
    document.getElementById("scanBanner").style.display = "none";
    btn.classList.remove("spinning");
    btn.classList.add("done");
    setTimeout(() => btn.classList.remove("done"), 1500);
  }

  await checkDevices();
}
```

Replace with:

```javascript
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
```

- [ ] **Step 2: Commit**

```bash
git add static/app.js && git commit -m "feat: frontend renders live scan_step in banner"
```

---

### Task 10: Add `.scan-failed` CSS style

**Files:**
- Modify: `static/style.css` (after the `.banner code` block, around line 126)

- [ ] **Step 1: Add `.scan-failed` style for error text in scan banner**

Insert after the `.banner code` block (around line 130):

```css
.scan-failed {
  color: #e05252;
}
```

This goes inside the `/* ── Banner ── */` section, after the existing `.banner code` rule.

- [ ] **Step 2: Commit**

```bash
git add static/style.css && git commit -m "feat: add scan-failed CSS for error state"
```

---

### Task 11: Rebuild and test

- [ ] **Step 1: Rebuild the Docker container**

```bash
docker compose up -d --build
```

- [ ] **Step 2: Hit `/api/status` and verify `scan_step` is in the response**

```bash
curl -s http://localhost:8080/api/status | python3 -m json.tool
```

Expected output should include `"scan_step": null` alongside `devices` and `scanning`.

- [ ] **Step 3: Hit reconnect and watch the scan_step change**

```bash
# Start reconnect
curl -s -X POST http://localhost:8080/api/reconnect | python3 -m json.tool

# Poll status a few times while it runs
sleep 2 && curl -s http://localhost:8080/api/status | python3 -m json.tool
sleep 3 && curl -s http://localhost:8080/api/status | python3 -m json.tool
sleep 5 && curl -s http://localhost:8080/api/status | python3 -m json.tool
```

Expected: `scan_step` should progress through the stages, then become `null` when done.

- [ ] **Step 4: Verify new cloud devices appear**

Check that all 3 devices (including the previously-IP-less Smart Bulb) appear in `/api/devices`:

```bash
curl -s http://localhost:8080/api/devices | python3 -m json.tool
```

Expected: 3 device entries. The Smart Bulb should appear as `online: false` (no IP yet). The two known lamps should be `online: true`.

- [ ] **Step 5: Verify the frontend**

Open `http://localhost:8080` in a browser. Click the reconnect button. The scan banner should show live progress text that changes through the stages. All 3 devices should appear as pills (2 online, 1 offline).

- [ ] **Step 6: Commit any fixes if needed**
