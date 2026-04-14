import json
import threading
from pathlib import Path

import tinytuya

DEVICES_FILE = Path(__file__).parent / "devices.json"


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


class BulbController:
    def __init__(self):
        self.devices = self._load_devices()

    def _load_devices(self) -> list:
        if not DEVICES_FILE.exists():
            return []
        with open(DEVICES_FILE) as f:
            data = json.load(f)

        devices = []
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
            except Exception:
                pass
        return devices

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
