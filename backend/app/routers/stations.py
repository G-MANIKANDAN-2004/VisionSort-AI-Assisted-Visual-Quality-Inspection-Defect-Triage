from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ..auth import current_user
from ..config import SECRET_KEY
from ..database import SessionLocal, get_db
from ..models import Inspection, User
from ..services.station_hub import CLIENTS, STATIONS, publish, station_snapshot
from .inspections import create_inspection

router = APIRouter(prefix="/api/stations", tags=["industrial monitoring"])
monitoring_router = APIRouter(tags=["industrial monitoring"])


@router.get("")
def list_stations(db: Session = Depends(get_db), _: User = Depends(current_user)):
    items = station_snapshot()
    today = datetime.now(timezone.utc).date()
    total = db.query(Inspection).filter(Inspection.created_at >= datetime.combine(today, time.min)).count()
    return [{**item, "inspected_today": total, "camera_count": len(item.get("cameras", []))} for item in items]


@router.get("/{station_id}/status")
def station_status(station_id: str, _: User = Depends(current_user)):
    station = STATIONS.get(station_id)
    if not station:
        raise HTTPException(404, "Station not found")
    return {**station, "camera_count": len(station.get("cameras", [])), "implementation": "simulated station; no PLC or industrial camera connected"}


@router.post("/{station_id}/events")
async def station_event(station_id: str, body: dict, _: User = Depends(current_user)):
    if station_id not in STATIONS:
        raise HTTPException(404, "Station not found")
    allowed = {"camera_connected", "view_captured", "sensor_trigger", "scan_cancelled"}
    if body.get("event") not in allowed:
        raise HTTPException(422, "Unsupported station event")
    state = "capturing" if body["event"] in {"view_captured", "sensor_trigger"} else "idle"
    await publish(station_id, {"event": body["event"], "state": state,
                               "view": str(body.get("view", ""))[:60],
                               "message": str(body.get("message", body["event"]))[:160]})
    return STATIONS[station_id]


@router.post("/{station_id}/trigger")
async def trigger_station(station_id: str, files: list[UploadFile] = File(...), image_views: str = Form(...),
                          db: Session = Depends(get_db), user: User = Depends(current_user)):
    station = STATIONS.get(station_id)
    if not station:
        raise HTTPException(404, "Station not found")
    if not files:
        raise HTTPException(422, "Capture at least one camera view first")
    await publish(station_id, {"event": "scan_started", "state": "capturing", "message": f"Received {len(files)} captured view(s)"})
    try:
        result = await create_inspection(
            product_id=None,
            front_image=None,
            back_image=None,
            side_image=None,
            side_images=None,
            file=None,
            files=files,
            image_views=image_views,
            uploaded_image_ids=None,
            category_hint=None,
            auto_classify=True,
            source_mode="automated",
            station_id=station_id,
            db=db,
            user=user,
        )
        await publish(station_id, {"event": "inspection_completed", "state": "idle", "message": f"Inspection {result.id} complete",
                                   "inspection_id": result.id, "product_category": result.detected_category,
                                   "product_type": result.product_type, "captured_views": [item.view_name for item in result.images],
                                   "defects_detected": sum(len(item.predictions) for item in result.images),
                                   "overall_status": result.verdict, "simulated_model": result.simulated})
        return result
    except HTTPException as exc:
        await publish(station_id, {"event": "inspection_blocked", "state": "needs_attention", "message": str(exc.detail)})
        raise
    except Exception:
        await publish(station_id, {"event": "inspection_error", "state": "error", "message": "Inspection processing failed"})
        raise


@monitoring_router.websocket("/ws/monitoring/{station_id}")
async def monitoring_socket(websocket: WebSocket, station_id: str):
    token = websocket.query_params.get("token", "")
    db = SessionLocal()
    try:
        import jwt
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user = db.get(User, int(data["sub"]))
        if not user or not user.active:
            raise ValueError("inactive account")
    except Exception:
        db.close()
        await websocket.close(code=4401)
        return
    db.close()
    await websocket.accept()
    CLIENTS[station_id].add(websocket)
    await websocket.send_json({"event": "connected", "station": STATIONS.get(station_id)})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        CLIENTS[station_id].discard(websocket)
