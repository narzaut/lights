# lights

Local web UI for controlling Tuya smart bulbs over LAN. Runs as a server on your desktop, accessible from any device on the same network.

## Stack

- **Backend** — Python + FastAPI, [tinytuya](https://github.com/jasonacox/tinytuya) for local device control
- **Frontend** — Vanilla HTML/CSS/JS, no framework
- **Infra** — Docker, host networking

## Setup

### 1. Connect bulbs to WiFi

Bulbs must be on your WiFi network (not just Bluetooth). If they're Bluetooth-only, factory reset them and re-add through the SmartLife app — enter your WiFi password when prompted.

### 2. Get device keys

Create a free developer account at [iot.tuya.com](https://iot.tuya.com), make a Cloud project, and link your SmartLife account under **Devices → Link app account**.

Then run the wizard to fetch device credentials:

```bash
pip install tinytuya
python -m tinytuya wizard
```

This generates `devices.json` with the local keys needed to control the bulbs. Keep this file private — do not commit it.

### 3. Add device IPs

The wizard generates `devices.json` but it may not include IP addresses. You need to add them. Run a scan:

```bash
python -m tinytuya scan
```

For each device found, add `"ip"` and `"ver"` fields to the corresponding entry in `devices.json`:

```json
{
    "name": "desk lamp",
    "id": "...",
    "ip": "192.168.1.52",
    "ver": "3.4",
    "key": "..."
}
```

Devices without an `ip` field are skipped.

### 4. Run

```bash
docker compose up -d
```

Open `http://<your-desktop-ip>:8080` from any device on the same network.

## CLI

A `lights` script is included for controlling bulbs from the terminal:

```bash
./lights              # interactive preset picker (requires fzf)
./lights <name>       # apply a preset by name
./lights on           # turn all bulbs on
./lights off          # turn all bulbs off
./lights ls           # list all presets
```

To make it available globally:

```bash
ln -s ~/Documents/mine/lights/lights ~/.local/bin/lights
```

## Auto-start on boot

```bash
sudo systemctl enable docker
```

The container uses `restart: unless-stopped`, so it comes back up automatically after reboot.

## Troubleshooting

### tinytuya scan finds 0 devices

Your firewall is probably blocking UDP discovery. tinytuya uses UDP ports 6666, 6667, and 7000. If you're running UFW:

```bash
sudo ufw allow in proto udp from 192.168.1.0/24 to any port 6666,6667,7000
```

### "No bulbs found" in the UI

The devices in `devices.json` don't have `ip` fields, or the IPs are wrong. Run `python -m tinytuya scan` to find current IPs and update `devices.json`. Then restart the container:

```bash
docker restart lights-lights-1
```

### App takes forever to start

Same cause — missing `ip` fields. Without IPs, tinytuya tries a network scan per device on startup (~10s each). Add IPs to fix it.

### Bulbs don't respond to commands

- Make sure bulbs are powered on and connected to WiFi
- Bulbs on 2.4GHz and your machine on 5GHz is fine — they're on the same subnet
- If a bulb was factory reset, re-run `python -m tinytuya wizard` to get the new device key and update `devices.json`
- DHCP may have reassigned the bulb's IP — re-scan and update `devices.json`

## Notes

- All bulbs are controlled simultaneously
- Presets are stored in `presets.json` (not committed)
- `devices.json` contains secret local keys — do not commit it
