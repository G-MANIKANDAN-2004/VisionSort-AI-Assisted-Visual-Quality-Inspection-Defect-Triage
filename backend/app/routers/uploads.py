from datetime import datetime, timezone
import gc
from pathlib import Path
import re
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..auth import current_user
from ..config import ALLOWED_TYPES, ANALYSIS_MAX_SIDE, MAX_UPLOAD_MB, STORAGE_DIR
from ..database import get_db
from ..models import UploadedImage, User
from ..schemas import UploadedImageOut
from ..services import preprocess
from ..services.category_classifier import classify

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

EXT_BY_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _to_out(row: UploadedImage, quality: dict | None = None) -> UploadedImageOut:
    return UploadedImageOut(
        id=row.id,
        inspection_id=row.inspection_id,
        view_name=row.view_name,
        original_filename=row.original_filename,
        content_type=row.content_type,
        file_size=row.file_size,
        image_url=f"/api/uploads/{row.id}/image",
        main_object=row.main_object,
        product_category=row.product_category,
        product_name=row.product_name,
        material=row.material,
        description=row.description,
        analysis_status=row.analysis_status,
        quality=quality,
        created_at=row.created_at,
    )


@router.post("", response_model=UploadedImageOut, status_code=201)
@router.post("/", response_model=UploadedImageOut, status_code=201, include_in_schema=False)
async def upload_image(
    file: UploadFile = File(...),
    view_name: str = Form("front"),
    run_analysis: bool = Form(True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    ext = EXT_BY_TYPE.get(file.content_type or "")
    if not ext or file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Only JPEG, PNG or WebP images are accepted")
    data = await file.read()
    file_size = len(data)
    if not file_size:
        raise HTTPException(422, "Uploaded file is empty")
    if file_size > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Image larger than {MAX_UPLOAD_MB} MB")

    clean_view = re.sub(r"[^a-zA-Z0-9_-]", "", (view_name or "front").strip().lower())[:60] or "front"
    image_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    rel_path = Path("uploads") / f"{now.year:04d}" / f"{now.month:02d}" / f"{image_id}{ext}"
    abs_path = STORAGE_DIR / rel_path

    raw_decoded = None
    decoded = None
    try:
        raw_decoded = await run_in_threadpool(preprocess.load_image, data)
        quality = await run_in_threadpool(preprocess.quality_report, raw_decoded)
        if run_analysis:
            decoded = await run_in_threadpool(preprocess.downscale_for_analysis, raw_decoded, ANALYSIS_MAX_SIDE)
    except preprocess.ImageError as exc:
        raise HTTPException(422, str(exc))
    finally:
        if raw_decoded is not None:
            raw_decoded.close()

    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(data)
    del data

    row = UploadedImage(
        id=image_id,
        user_id=user.id,
        view_name=clean_view,
        original_filename=(file.filename or f"{clean_view}{ext}")[:255],
        stored_filename=f"{image_id}{ext}",
        image_path=rel_path.as_posix(),
        content_type=file.content_type or "image/jpeg",
        file_size=file_size,
        analysis_status="PENDING",
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if run_analysis and decoded is not None:
        try:
            cls = await run_in_threadpool(classify, decoded)
            row.main_object = str(cls.get("product_type") or cls.get("product_name") or "")[:255]
            row.product_category = str(cls.get("category") or "UNKNOWN")[:255]
            row.product_name = str(cls.get("product_name") or "")[:255]
            row.material = str(cls.get("material") or "")[:255]
            row.description = str(cls.get("characteristics") or cls.get("message") or "")
            row.analysis_status = "COMPLETED" if cls.get("status") == "classified" else "PENDING_MODEL"
            db.commit()
            db.refresh(row)
        except Exception:
            row.analysis_status = "FAILED"
            db.commit()
            db.refresh(row)
        finally:
            decoded.close()
            gc.collect()
    elif decoded is not None:
        decoded.close()
    gc.collect()

    return _to_out(row, quality=quality)


@router.get("", response_model=list[UploadedImageOut])
@router.get("/", response_model=list[UploadedImageOut], include_in_schema=False)
def list_uploaded_images(
    pending_only: bool = False,
    limit: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    q = db.query(UploadedImage).filter(UploadedImage.user_id == user.id)
    if pending_only:
        q = q.filter(UploadedImage.inspection_id.is_(None))
    rows = q.order_by(UploadedImage.created_at.asc()).limit(min(limit, 200)).all()
    return [_to_out(row) for row in rows]


@router.get("/{image_id}/image")
def get_uploaded_image(image_id: str, db: Session = Depends(get_db)):
    row = db.query(UploadedImage).filter(UploadedImage.id == image_id).first()
    if not row:
        raise HTTPException(404, "Uploaded image not found")
    base = STORAGE_DIR.resolve()
    target = (STORAGE_DIR / row.image_path).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404, "Stored image file not found")
    return FileResponse(target, media_type=row.content_type or "image/jpeg")


@router.delete("/{image_id}", status_code=204)
def delete_uploaded_image(image_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(UploadedImage).filter(UploadedImage.id == image_id, UploadedImage.user_id == user.id).first()
    if not row:
        raise HTTPException(404, "Uploaded image not found")
    base = STORAGE_DIR.resolve()
    target = (STORAGE_DIR / row.image_path).resolve()
    db.delete(row)
    db.commit()
    if base in target.parents and target.is_file():
        target.unlink(missing_ok=True)
