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

### 3. Run

```bash
touch presets.json
docker compose up -d
```

Open `http://<your-desktop-ip>:8080` from any device on the same network.

To find your desktop's local IP:

```bash
ip route | grep default
```

## Auto-start on boot

```bash
sudo systemctl enable docker
```

The container uses `restart: unless-stopped`, so it comes back up automatically after reboot.

## Notes

- Both bulbs are always controlled simultaneously
- Presets are stored in `presets.json` (not committed)
- If a bulb is factory reset, re-run `python -m tinytuya wizard` to get the new device key and update `devices.json`
- Tested on CachyOS / Arch Linux with Starlink — UDP device discovery doesn't work through Starlink's router, so IPs must be set manually in `devices.json`
