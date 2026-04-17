import threading

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bulbs import BulbController
from presets import PresetStore

app = FastAPI()
bulbs = BulbController()
store = PresetStore()


class PresetData(BaseModel):
    name: str
    mode: str = "color"       # "color" | "white"
    color: str = "#ffffff"    # hex, used in color mode
    color_temp: int = 50      # 0–100 (warm→cool), used in white mode
    brightness: int = 100     # 0–100


@app.get("/api/status")
def status():
    return {"devices": len(bulbs.devices), "scanning": bulbs.scanning, "scan_step": bulbs.scan_step}


@app.get("/api/devices")
def device_statuses():
    return bulbs.device_statuses()


@app.post("/api/reconnect")
def reconnect():
    if bulbs.scanning:
        return {"ok": False, "reason": "already scanning"}
    bulbs.scanning = True  # set synchronously so first poll sees it
    threading.Thread(target=bulbs.reconnect, daemon=True).start()
    return {"ok": True}


@app.post("/api/brightness")
def set_brightness(data: dict):
    pct = int(data.get("brightness", 100))
    pct = max(1, min(100, pct))
    bulbs.set_brightness(pct)
    return {"ok": True}


@app.post("/api/on")
def turn_on():
    bulbs.turn_on()
    return {"ok": True}


@app.post("/api/off")
def turn_off():
    bulbs.turn_off()
    return {"ok": True}


@app.get("/api/presets")
def list_presets():
    return store.list()


@app.post("/api/presets")
def create_preset(data: PresetData):
    store.save(data.model_dump())
    return {"ok": True}


@app.put("/api/presets/{name}")
def update_preset(name: str, data: PresetData):
    store.update(name, data.model_dump())
    return {"ok": True}


@app.delete("/api/presets/{name}")
def delete_preset(name: str):
    store.delete(name)
    return {"ok": True}


@app.post("/api/presets/{name}/apply")
def apply_preset(name: str):
    preset = store.get(name)
    if not preset:
        raise HTTPException(404, "Preset not found")
    bulbs.apply_preset(preset)
    return {"ok": True}


# Serve frontend — must be last
app.mount("/", StaticFiles(directory="static", html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
