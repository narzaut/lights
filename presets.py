import json
from pathlib import Path

PRESETS_FILE = Path(__file__).parent / "presets.json"


class PresetStore:
    def _load(self) -> dict:
        if not PRESETS_FILE.exists():
            return {}
        text = PRESETS_FILE.read_text().strip()
        if not text:
            return {}
        return json.loads(text)

    def _write(self, data: dict):
        with open(PRESETS_FILE, "w") as f:
            json.dump(data, f, indent=2)

    def list(self) -> list:
        return list(self._load().values())

    def get(self, name: str) -> dict | None:
        return self._load().get(name)

    def save(self, preset: dict):
        data = self._load()
        data[preset["name"]] = preset
        self._write(data)

    def update(self, old_name: str, preset: dict):
        data = self._load()
        if old_name in data and old_name != preset["name"]:
            del data[old_name]
        data[preset["name"]] = preset
        self._write(data)

    def delete(self, name: str):
        data = self._load()
        data.pop(name, None)
        self._write(data)
