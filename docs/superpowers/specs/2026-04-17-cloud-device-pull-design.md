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

## Cloud API capabilities

Verified against the running instance:

| Data needed | Source | API call |
|---|---|---|
| Device list (id, key, name, category, model) | Cloud | `cloud.getdevices()` |
| DP mapping (dp_id → code, type, values) | Cloud | `cloud.getdps(device_id)` |
| Local key (for existing devices) | Cloud | `cloud.getdevices()` → `.key` |

The cloud provides everything the wizard provides, except the local IP (which
must be discovered on-network).

## Changes

### 1. `cloud_sync()` → `cloud_pull()` (bulbs.py)

Rename and expand. New behavior:

- Call `cloud.getdevices()`, filter for `category == "dj"`
- **Existing devices** (matched by `id`): update `key` if changed (current behavior)
- **New devices** (id not in devices.json):
  - Call `cloud.getdps(device_id)` to build the `mapping` dict
  - Write a new entry to devices.json with: `id`, `key`, `name`, `category`,
    `model`, `product_name`, `product_id`, `icon`, `sub`, `mapping`, `ip: ""`,
    `version: ""`
- Return a count of new devices added (for logging)

### 2. `_reload()` (bulbs.py)

Currently skips devices without an IP entirely. Change to:

- Still skip creating a `BulbDevice` object for devices with no IP (can't
  connect without one)
- But add them to `_meta` as `{"name": ..., "ip": "", "id": ..., "online": False}`
  so they appear in the UI as offline

### 3. `_rediscover()` (bulbs.py)

Currently only scans for devices that already have an IP. Change to:

- Include devices with `ip: ""` in the scan targets
- Quick-probe step skips them (no IP to probe), but the UDP and TCP scan
  stages will try to find them
- When an IP is found for a previously-IP-less device, write it to
  devices.json along with the `version` (from the scan result)

### 4. `reconnect()` (bulbs.py)

Update the flow and add step tracking:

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

Add `scan_step: str | None` field to `BulbController.__init__`.

### 5. `/api/status` endpoint (main.py)

Add `scan_step` to the response:

```python
{"devices": N, "scanning": bool, "scan_step": "Probing known IPs" | None}
```

### 6. Frontend scan banner (app.js + index.html)

Replace the static "Scanning network for bulbs…" text with the live step
string from `/api/status`. During the polling loop, update the banner text on
each poll. If `scan_step` starts with `"Failed:"`, show it in a distinct style
(e.g. red text) so the user knows something went wrong.

The banner HTML changes to:

```html
<div id="scanBanner" class="banner" style="display:none">
  <span id="scanStepText">Scanning network for bulbs…</span>
</div>
```

The polling loop in `reconnect()` updates `#scanStepText.textContent` from
`scan_step` on each poll.

### 7. `_rediscover()` step reporting

Split `_rediscover()` into named phases that set `self.scan_step`:

1. `"Probing known IPs"` — quick-probe current IPs
2. `"Scanning network (UDP)"` — tinytuya UDP broadcast
3. `"Scanning network (TCP)"` — TCP port-scan fallback

These map directly to the existing three-stage scan logic — just add
`self.scan_step = ...` between stages.

## What stays the same

- The `dj` category filter — only wifi light bulbs, no plugs/switches/sensors
- The three-stage network scan (quick probe → UDP → TCP)
- The reconnect button UX (spinning icon → polling → done checkmark)
- `devices.json` as the source of truth for device config
- `tinytuya.json` for cloud credentials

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
