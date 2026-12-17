"""In-process event hub for local/demo monitoring stations."""
import asyncio
from collections import defaultdict

STATIONS = {"STATION-01": {"id": "STATION-01", "name": "VisionSort Demo Station", "mode": "browser-camera-simulator",
                            "status": "online", "cameras": ["front", "back", "side", "top"], "state": "idle",
                            "last_event": "Station ready", "last_inspection": None}}
CLIENTS: dict[str, set] = defaultdict(set)


async def publish(station_id: str, event: dict):
    station = STATIONS.setdefault(station_id, {"id": station_id, "name": station_id, "mode": "simulated", "status": "online", "cameras": [], "state": "idle"})
    station["state"] = event.get("state", station.get("state", "idle"))
    station["last_event"] = event.get("message", event.get("event", "Station update"))
    if event.get("inspection_id"):
        station["last_inspection"] = event["inspection_id"]
    message = {"station_id": station_id, **event}
    stale = []
    for socket in list(CLIENTS[station_id]):
        try:
            await asyncio.wait_for(socket.send_json(message), timeout=2.0)
        except Exception:
            stale.append(socket)
    for socket in stale:
        CLIENTS[station_id].discard(socket)


def station_snapshot():
    return list(STATIONS.values())
