import concurrent.futures
import ipaddress
import json
import os
import socket
import sys
import threading
from pathlib import Path

import tinytuya

DEVICES_FILE = Path(__file__).parent / "devices.json"
TUYA_CONF = Path(__file__).parent / "tinytuya.json"


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


class BulbController:
    def __init__(self):
        self.devices: list = []
        self._meta: list[dict] = []
        self.scanning: bool = False
        self._reload()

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

    def _run_on_all(self, fn):
        def run(device):
            try:
                fn(device)
            except Exception:
                pass

        threads = [threading.Thread(target=run, args=(d,)) for d in self.devices]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=6)

    # ── Discovery ──────────────────────────────────────────────────────────────

    def _local_prefix(self) -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
            return ".".join(ip.split(".")[:3])
        except Exception:
            return "192.168.1"

    def _scan_port_6668(self, prefix: str) -> list[str]:
        def check(ip):
            try:
                with socket.socket() as s:
                    s.settimeout(0.5)
                    s.connect((ip, 6668))
                return ip
            except Exception:
                return None
        ips = [f"{prefix}.{i}" for i in range(1, 255)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=100) as ex:
            return [r for r in ex.map(check, ips) if r]

    def _probe_ip(self, ip: str, dev_data: dict) -> float | None:
        versions = []
        try:
            versions.append(float(str(dev_data.get("ver") or dev_data.get("version"))))
        except (TypeError, ValueError):
            pass
        versions.extend(v for v in (3.5, 3.4, 3.3, 3.1) if v not in versions)

        for version in versions:
            try:
                test = tinytuya.BulbDevice(
                    dev_id=dev_data["id"],
                    address=ip,
                    local_key=dev_data["key"],
                    version=version,
                )
                test.set_socketTimeout(3)
                test.set_socketRetryLimit(1)
                result = test.status()
                if isinstance(result, dict) and "Error" not in result:
                    return version
            except Exception:
                pass
        return None

    def _rediscover(self):
        """Scan the network for devices and update IPs in devices.json if changed."""
        if not DEVICES_FILE.exists():
            return

        with open(DEVICES_FILE) as f:
            data = json.load(f)

        updated: dict[str, tuple[str, float]] = {}  # device_id -> working ip/version
        updated_lock = threading.Lock()

        # 0. Quick-probe current IPs — skip heavy scan for reachable devices
        def quick_probe(d):
            version = self._probe_ip(d.get("ip", ""), d)
            if version is not None:
                with updated_lock:
                    updated[d["id"]] = (d["ip"], version)

        threads = [threading.Thread(target=quick_probe, args=(d,)) for d in data if d.get("ip")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        already_found = set(updated)
        needs_scan = [d for d in data if d["id"] not in already_found]

        # 1. UDP broadcast scan — tinytuya listens for device heartbeats
        scan_ids = {d["id"] for d in needs_scan}
        if scan_ids:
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
                        dev = next(d for d in needs_scan if d["id"] == dev_id)
                        version = self._probe_ip(info["ip"], dev)
                        if version is not None:
                            with updated_lock:
                                updated[dev_id] = (info["ip"], version)
            except Exception:
                pass

        # 2. TCP fallback: port-scan subnet then probe with credentials
        with updated_lock:
            missing = {d["id"]: d for d in needs_scan if d["id"] not in updated}
        if missing:
            prefixes = []
            for dev in data:
                try:
                    ip = ipaddress.ip_address(dev.get("ip", ""))
                    if ip.version == 4:
                        prefix = ".".join(str(ip).split(".")[:3])
                        if prefix not in prefixes:
                            prefixes.append(prefix)
                except ValueError:
                    pass
            local_prefix = self._local_prefix()
            if local_prefix not in prefixes:
                prefixes.append(local_prefix)

            candidates = []
            for prefix in prefixes:
                for ip in self._scan_port_6668(prefix):
                    if ip not in candidates:
                        candidates.append(ip)

            jobs = [(ip, dev) for ip in candidates for dev in missing.values()]

            def probe(args):
                ip, dev = args
                version = self._probe_ip(ip, dev)
                return (dev["id"], ip, version) if version is not None else None

            with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
                for result in ex.map(probe, jobs):
                    if result:
                        dev_id, ip, version = result
                        with updated_lock:
                            if dev_id not in updated:
                                updated[dev_id] = (ip, version)

        # Write back only if something actually changed — atomic replace to avoid corruption
        changed = False
        for d in data:
            found = updated.get(d["id"])
            if not found:
                continue
            new_ip, working_version = found
            if new_ip != d.get("ip"):
                d["ip"] = new_ip
                changed = True
            version_key = "ver" if "ver" in d else "version"
            new_version = str(working_version)
            if d.get(version_key) != new_version:
                d[version_key] = new_version
                changed = True

        if changed:
            with open(DEVICES_FILE, "w") as f:
                json.dump(data, f, indent=4)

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

    def reconnect(self):
        try:
            self.cloud_sync()
            self._rediscover()
            self._reload()
        finally:
            self.scanning = False

    # ── Status ─────────────────────────────────────────────────────────────────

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

    # ── Control ────────────────────────────────────────────────────────────────

    def set_brightness(self, pct: int):
        self._run_on_all(lambda d: d.set_brightness_percentage(pct))

    def turn_on(self):
        self._run_on_all(lambda d: d.turn_on())

    def turn_off(self):
        self._run_on_all(lambda d: d.turn_off())

    def apply_preset(self, preset: dict):
        def _apply(d):
            d.set_socketPersistent(True)
            try:
                if preset["mode"] == "color":
                    r, g, b = hex_to_rgb(preset["color"])
                    d.set_mode("colour")
                    d.set_colour(r, g, b)
                    d.set_brightness_percentage(preset["brightness"])
                else:
                    d.set_mode("white")
                    d.set_brightness_percentage(preset["brightness"])
                    d.set_colourtemp_percentage(preset["color_temp"])
            finally:
                d.set_socketPersistent(False)
                d.close()

        self._run_on_all(_apply)
