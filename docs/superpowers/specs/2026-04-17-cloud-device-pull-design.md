# Reconnect: Pull New Devices from Tuya Cloud

## Problem

When a new bulb is paired via the Smart Life app, it doesn't appear in the lights
app until the user manually runs `tinytuya wizard` and edits `devices.json`. The
Tuya Cloud API already knows about every paired device — we should pull them
automatically on reconnect.

## Summary

Expand the reconnect flow so it:

1. Fetches all `dj` (wifi light bulb) devices from Tuya Cloud
2. Auto-provisions any new devices not yet in `devices.json` (with DP mapping
   from `cloud.getdps()`)
3. Finds their local IP via the existing network scan
4. Shows real-time progress in the UI so the user can see where a failure occurs

---

## Project context

### File structure

```
lights/
  bulbs.py          — BulbController class: device loading, discovery, control
  main.py           — FastAPI app: REST endpoints, serves static/
  presets.py         — PresetStore class: preset CRUD
  devices.json       — Device configs (source of truth for local device list)
  presets.json       — Named lighting presets
  tinytuya.json      — Tuya Cloud credentials (apiKey, apiSecret, apiRegion)
  static/
    index.html       — Single-page frontend
    app.js           — Frontend logic
    style.css        — Styles
  Dockerfile
  docker-compose.yml — Runs app on host network, port 8080
```

### devices.json schema

A list of device objects. Two key inconsistencies to watch for:

- **version key**: some entries use `"ver"`, others use `"version"`. The code
  handles both: `d.get("ver", d.get("version", "3.3"))`.
- **ip field**: present and non-empty for reachable devices, `""` for offline
  devices that haven't been found yet.

Complete entry example (desk lamp):

```json
{
  "name": "desk lamp",
  "id": "ebfa9f6b98b55aa79bljes",
  "ip": "192.168.1.52",
  "ver": "3.4",
  "key": "Jwwmg+=b>IWa+jop",
  "mac": "fc:67:1f:48:2f:de",
  "uuid": "2047294e03349957",
  "sn": "2208720101297",
  "category": "dj",
  "product_name": "",
  "product_id": "uti4hce7pdmac86c",
  "biz_type": 18,
  "model": "SMW0501",
  "sub": false,
  "icon": "https://images.tuyaus.com/smart/icon/...",
  "mapping": {
    "20": { "code": "switch_led", "type": "Boolean", "values": {} },
    "21": { "code": "work_mode", "type": "Enum", "values": { "range": ["white","colour","scene","music"] } },
    "22": { "code": "bright_value_v2", "type": "Integer", "values": { "min": 10, "max": 1000, "scale": 0, "step": 1 } },
    ...
  }
}
```

The `mapping` dict maps DP ID (as string) → `{code, type, values}`. This is
used by tinytuya to know which DPs to read/write for each function.

### tinytuya.json schema

```json
{
  "apiKey": "...",
  "apiSecret": "...",
  "apiRegion": "us",
  "apiDeviceID": "comma-separated device IDs (legacy, not used by our code)"
}
```

### BulbController (bulbs.py) — current public interface

| Method | What it does |
|---|---|
| `cloud_sync()` | Reads tinytuya.json, creates `tinytuya.Cloud`, calls `cloud.getdevices()`, updates `key` for existing devices in devices.json |
| `_rediscover()` | 3-stage network scan: quick-probe known IPs → UDP broadcast (`tinytuya.deviceScan()`) → TCP port-scan fallback. Updates `ip` in devices.json if changed. |
| `_reload()` | Reads devices.json, creates `tinytuya.BulbDevice` per device with an IP. Skips devices with no IP. Populates `self.devices` and `self._meta`. |
| `reconnect()` | Called from `/api/reconnect` in a background thread. Calls `cloud_sync()` → `_rediscover()` → `_reload()`. Sets `self.scanning = True` before, `False` after. |
| `device_statuses()` | Returns list of `{name, ip, id, online}` for all loaded devices. |
| `set_brightness(pct)`, `turn_on()`, `turn_off()`, `apply_preset(preset)` | Control all loaded devices in parallel. |

Key attributes:
- `self.devices` — list of `tinytuya.BulbDevice` objects (only for devices with IPs)
- `self._meta` — list of `{name, ip, id}` dicts (parallel to `self.devices`)
- `self.scanning` — bool, true while a reconnect scan is running

### tinytuya Cloud API — verified response shapes

**`cloud.getdevices()`** returns a list:

```json
[
  {
    "id": "ebfa9f6b98b55aa79bljes",
    "name": "desk lamp",
    "key": "Jwwmg+=b>IWa+jop",
    "category": "dj",
    "product_name": "Lampara RGB+CW WIFI-Bluetooth",
    "model": "SMW0501",
    "sub": false,
    "icon": "https://images.tuyaus.com/smart/icon/...",
    "product_id": "uti4hce7pdmac86c"
  },
  ...
]
```

Note: no `ip`, no `mapping`, no `mac`/`uuid`/`sn`/`biz_type` from the cloud.

**`cloud.getdps(device_id)`** returns:

```json
{
  "result": {
    "category": "dj",
    "functions": [
      {
        "code": "switch_led",
        "dp_id": 20,
        "type": "Boolean",
        "values": "{}"
      },
      {
        "code": "work_mode",
        "dp_id": 21,
        "type": "Enum",
        "values": "{\"range\":[\"white\",\"colour\",\"scene\",\"music\"]}"
      },
      ...
    ]
  }
}
```

Each function has `dp_id` (integer), `code`, `type`, and `values` (JSON string
that needs parsing). To build the `mapping` dict for devices.json, transform
each function into:

```python
mapping[str(fn["dp_id"])] = {
    "code": fn["code"],
    "type": fn["type"],
    "values": json.loads(fn["values"]) if fn["values"] not in ("{}", "") else {}
}
```

Some `values` strings are complex JSON (e.g. colour_data_v2 has nested h/s/v
ranges). The existing devices.json entries also include a `raw_values` field
for Json-type DPs — this is optional and not needed for control, so skip it.

**`tinytuya.deviceScan(byID=True)`** returns a dict of `{device_id: info}`:

```json
{
  "ebfa9f6b98b55aa79bljes": {
    "ip": "192.168.1.52",
    "version": "3.4",
    "id": "ebfa9f6b98b55aa79bljes",
    ...
  }
}
```

The `version` field is available from the scan result and should be written to
devices.json when a new IP is found.

### Frontend reconnect flow (app.js)

The JS `reconnect()` function:

1. Shows the scan banner and sets pills to "checking" state
2. POSTs to `/api/reconnect`
3. Polls `GET /api/status` every 1.5s until `scanning === false` (60s timeout)
4. Hides the scan banner, refreshes device statuses

Currently the scan banner text is hardcoded: `"Scanning network for bulbs…"`.

---

## Cloud API capabilities

| Data needed | Source | API call |
|---|---|---|
| Device list (id, key, name, category, model) | Cloud | `cloud.getdevices()` |
| DP mapping (dp_id → code, type, values) | Cloud | `cloud.getdps(device_id)` |
| Local key (for existing devices) | Cloud | `cloud.getdevices()` → `.key` |

The cloud provides everything the wizard provides, except the local IP (which
must be discovered on-network).

---

## Changes

### 1. `cloud_sync()` → `cloud_pull()` (bulbs.py)

Rename and expand. New behavior:

- Call `cloud.getdevices()`, filter for `category == "dj"`
- **Existing devices** (matched by `id`): update `key` if changed (current behavior)
- **New devices** (id not in devices.json):
  - Call `cloud.getdps(device_id)` to build the `mapping` dict (transform
    `dp_id` → string key, parse `values` JSON string — see "tinytuya Cloud API"
    section above for exact response shape and transformation)
  - Write a new entry to devices.json with: `id`, `key`, `name`, `category`,
    `model`, `product_name`, `product_id`, `icon`, `sub`, `mapping`, `ip: ""`,
    `version: ""`
  - Fields not available from cloud (`mac`, `uuid`, `sn`, `biz_type`) are
    simply omitted — the app only needs `id`, `key`, `ip`, `version`, and
    `mapping` to function
- Return a count of new devices added (used by `reconnect()` to decide whether
  to re-run `_reload()` before scanning)

The cloud instantiation pattern is already in `cloud_sync()`:

```python
cloud = tinytuya.Cloud(
    apiRegion=conf["apiRegion"],
    apiKey=conf["apiKey"],
    apiSecret=conf["apiSecret"],
)
```

Use the same pattern. Access `cloud_devices` as `cloud.getdevices()`.

### 2. `_reload()` (bulbs.py)

Currently skips devices without an IP entirely. Change to:

- Still skip creating a `BulbDevice` object for devices with no IP (can't
  connect without one)
- But add them to `_meta` as `{"name": ..., "ip": "", "id": ..., "online": False}`
  so they appear in the UI as offline

Note: `_meta` currently only has `{name, ip, id}`. The `online` field is NOT
in `_meta` — it's computed by `device_statuses()` which checks each
`BulbDevice` in `self.devices`. For IP-less devices (which aren't in
`self.devices`), `device_statuses()` must be updated to also include entries
from `_meta` that have no corresponding `BulbDevice`, marked as `online: False`.

### 3. `_rediscover()` (bulbs.py)

Currently only scans for devices that already have an IP. Change to:

- Include devices with `ip: ""` in the `scan_ids` set and the `missing` dict
- Quick-probe step skips them (no IP to probe), but the UDP and TCP scan
  stages will try to find them by their device ID or by probing with credentials
- When an IP is found for a previously-IP-less device:
  - Write the IP to devices.json
  - Write the `version` field (available from `tinytuya.deviceScan()` result as
    `info["version"]`) — use `"version"` key consistently (not `"ver"`)

### 4. `reconnect()` (bulbs.py)

Replace current implementation with:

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
        self.scan_step = "Failed: " + self.scan_step
    finally:
        self.scanning = False
```

Add `self.scan_step: str | None = None` to `BulbController.__init__`.

### 5. `/api/status` endpoint (main.py)

Add `scan_step` to the response:

```python
@app.get("/api/status")
def status():
    return {"devices": len(bulbs.devices), "scanning": bulbs.scanning, "scan_step": bulbs.scan_step}
```

Note: `len(bulbs.devices)` currently only counts devices with IPs. This is
fine — the frontend uses it to decide whether to show the "no devices" banner.
IP-less devices show as offline pills, not as "no devices at all".

### 6. Frontend scan banner (app.js + index.html)

**index.html** — change the scan banner to include a live-updating text span:

```html
<div id="scanBanner" class="banner" style="display:none">
  <span id="scanStepText">Scanning network for bulbs…</span>
</div>
```

**app.js** — in the `reconnect()` polling loop, update `#scanStepText` from the
`scan_step` field of `/api/status`. Current polling code:

```javascript
const { scanning, devices } = await api("GET", "/api/status");
```

Change to:

```javascript
const { scanning, devices, scan_step } = await api("GET", "/api/status");
if (scan_step) document.getElementById("scanStepText").textContent = scan_step;
```

If `scan_step` starts with `"Failed:"`, add a CSS class `scan-failed` to
`#scanStepText` for red styling (add the class in style.css).

On reconnect start (before POST), reset the text:
`document.getElementById("scanStepText").textContent = "Starting scan…";`

On reconnect end (after polling), reset to default:
`document.getElementById("scanStepText").textContent = "Scanning network for bulbs…";`

### 7. `_rediscover()` step reporting (bulbs.py)

Insert `self.scan_step = ...` between the existing stages inside `_rediscover()`:

1. Before the quick-probe threads start: `self.scan_step = "Probing known IPs"`
   (already set by `reconnect()`, but set it here too for clarity)
2. Before `tinytuya.deviceScan()`: `self.scan_step = "Scanning network (UDP)"`
3. Before the TCP port-scan: `self.scan_step = "Scanning network (TCP)"`

These map 1:1 to the existing three-stage logic — no structural changes, just
add the assignment between stages.

---

## What stays the same

- The `dj` category filter — only wifi light bulbs, no plugs/switches/sensors
- The three-stage network scan (quick probe → UDP → TCP)
- The reconnect button UX (spinning icon → polling → done checkmark)
- `devices.json` as the source of truth for device config
- `tinytuya.json` for cloud credentials
- The `ver`/`version` dual-key handling in `_reload()`

## Error handling

- If `cloud.getdevices()` fails, `scan_step` shows `"Failed: Pulling devices
  from cloud"` and reconnect stops (no point scanning for IPs of devices we
  can't authenticate with)
- If `cloud.getdps()` fails for a specific new device, log a warning and skip
  that device — don't block the rest
- If the network scan fails to find an IP for a new device, it just stays
  offline in the UI (no IP = can't control, but at least visible)

## Not in scope

- Auto-detecting device version — the scan result provides this when an IP is
  found; devices start with `version: ""` and get it populated on first
  successful scan
- Pulling non-`dj` device types
- Periodic background sync — only on user-initiated reconnect
