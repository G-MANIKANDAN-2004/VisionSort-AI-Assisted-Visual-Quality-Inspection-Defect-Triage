import re
import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session
from ..auth import current_user, require_roles
from ..database import get_db
from ..models import Inspection, Product, ReferenceImage, UploadedImage, User
from ..config import ALLOWED_TYPES, MAX_UPLOAD_MB, STORAGE_DIR
from ..services import preprocess
from ..services.image_matching import image_hash
from ..services.reference_taxonomy import TAXONOMY
from ..schemas import BulkDeleteIn, ProductIn, ProductOut

router = APIRouter(prefix="/api/products", tags=["products"])


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", (value or "").strip().lower()).strip("-") or "uncategorized"


@router.get("/catalog")
def product_catalog(db: Session = Depends(get_db), _: User = Depends(current_user)):
    products = db.query(Product).order_by(Product.category, Product.subcategory, Product.name).all()
    categories = {}
    for product in products:
        category = categories.setdefault(product.category, {})
        subcategory = category.setdefault(product.subcategory or "Unspecified", [])
        subcategory.append({"id": product.id, "product_code": product.product_code, "name": product.name, "product_type": product.product_type,
                           "manufacturer": product.manufacturer, "model_number": product.model_number,
                           "material": product.material, "parent_product_id": product.parent_product_id,
                           "reference_count": len(product.reference_images)})
    return [{"category": name, "subcategories": [{"name": sub, "products": items} for sub, items in subs.items()]}
            for name, subs in categories.items()]


@router.get("/taxonomy")
def reference_taxonomy(_: User = Depends(current_user)):
    return TAXONOMY


@router.get("/{pid}/reference-images")
def list_reference_images(pid: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    if not db.get(Product, pid): raise HTTPException(404, "Product not found")
    rows = db.query(ReferenceImage).filter_by(product_id=pid).order_by(ReferenceImage.id).all()
    return [{"id": row.id, "product_id": row.product_id, "view_name": row.view_name,
             "image_scope": row.image_scope, "component_name": row.component_name, "visual_hash_ready": bool(row.visual_hash),
             "verified": bool(getattr(row, "verified", True)),
             "auto_generated": bool(getattr(row, "auto_generated", False)),
             "status": "Approved" if getattr(row, "verified", True) else "Pending Verification",
             "image_url": f"/files/{row.image_path}"} for row in rows]


@router.patch("/{pid}/reference-images/{ref_id}/verify")
def verify_reference_image(pid: int, ref_id: int, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor"))):
    row = db.query(ReferenceImage).filter_by(id=ref_id, product_id=pid).first()
    if not row:
        raise HTTPException(404, "Reference image not found")
    row.verified = True
    db.commit()
    db.refresh(row)
    return {"id": row.id, "product_id": pid, "verified": True, "status": "Approved"}


@router.post("/{pid}/reference-images", status_code=201)
async def add_reference_image(pid: int, file: UploadFile = File(...), view_name: str = Form("front"),
                              image_scope: str = Form("external"), component_name: str = Form(""),
                              db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor"))):
    product = db.get(Product, pid)
    if not product: raise HTTPException(404, "Product not found")
    if file.content_type not in ALLOWED_TYPES: raise HTTPException(415, "Only JPEG, PNG or WebP images are accepted")
    data = await file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024: raise HTTPException(413, f"Image larger than {MAX_UPLOAD_MB} MB")
    try: image = preprocess.load_image(data)
    except preprocess.ImageError as exc: raise HTTPException(422, str(exc))
    view = re.sub(r"[^a-zA-Z0-9_-]", "", view_name.strip().lower())[:60]
    if not view: raise HTTPException(422, "Provide a view name such as front, back, or side")
    image_scope = image_scope.strip().lower()
    if image_scope not in {"external", "internal"}: raise HTTPException(422, "image_scope must be external or internal")
    component_name = component_name.strip()[:120]
    if image_scope == "internal" and not component_name:
        raise HTTPException(422, "Name the internal component, such as motherboard, RAM, or battery")
    folder = Path("references") / _slug(product.category) / _slug(product.subcategory) / str(pid) / image_scope
    if component_name: folder /= _slug(component_name)
    suffix = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[file.content_type]
    relative = folder / f"{uuid.uuid4().hex}.{suffix}"
    (STORAGE_DIR / folder).mkdir(parents=True, exist_ok=True)
    # Keep the approved source file byte-for-byte; only the comparison hash is derived.
    (STORAGE_DIR / relative).write_bytes(data)
    row = ReferenceImage(product_id=pid, view_name=view, image_scope=image_scope,
                         component_name=component_name, image_path=relative.as_posix(), visual_hash=image_hash(image))
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "product_id": pid, "view_name": view, "image_scope": image_scope,
            "component_name": component_name, "image_url": f"/files/{row.image_path}"}


def _validate_parent(db: Session, parent_id: int | None, product_id: int | None = None):
    if parent_id is None:
        return
    if parent_id == product_id:
        raise HTTPException(422, "A product cannot be its own parent")
    parent = db.get(Product, parent_id)
    if not parent:
        raise HTTPException(422, "Parent product not found")
    visited = {product_id} if product_id is not None else set()
    while parent:
        if parent.id in visited:
            raise HTTPException(422, "Product component hierarchy cannot contain a cycle")
        visited.add(parent.id)
        parent = db.get(Product, parent.parent_product_id) if parent.parent_product_id else None


@router.get("", response_model=list[ProductOut])
def list_products(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return db.query(Product).order_by(Product.name).all()


@router.post("", response_model=ProductOut, status_code=201)
def create_product(body: ProductIn, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor"))):
    if db.query(Product).filter(Product.name == body.name).first():
        raise HTTPException(409, "Product name already exists")
    data = body.model_dump()
    data["product_code"] = body.product_code.strip().upper() if body.product_code and body.product_code.strip() else None
    if data["product_code"] and db.query(Product).filter(Product.product_code == data["product_code"]).first():
        raise HTTPException(409, "Product code already exists")
    _validate_parent(db, body.parent_product_id)
    p = Product(**data); db.add(p); db.commit(); db.refresh(p)
    return p


@router.put("/{pid}", response_model=ProductOut)
def update_product(pid: int, body: ProductIn, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor"))):
    p = db.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found")
    _validate_parent(db, body.parent_product_id, pid)
    data = body.model_dump()
    data["product_code"] = body.product_code.strip().upper() if body.product_code and body.product_code.strip() else None
    if data["product_code"] and db.query(Product).filter(Product.product_code == data["product_code"], Product.id != pid).first():
        raise HTTPException(409, "Product code already exists")
    for k, v in data.items():
        setattr(p, k, v)
    db.commit(); db.refresh(p)
    return p


def _delete_stored_files(paths: list[str]):
    base = STORAGE_DIR.resolve()
    folders = set()
    for rel in paths:
        if not rel or rel == "pending.jpg":
            continue
        target = (STORAGE_DIR / rel).resolve()
        if base in target.parents and target.is_file():
            target.unlink(missing_ok=True)
            folders.add(target.parent)
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        cur = folder
        while cur != base and base in cur.parents:
            try:
                cur.rmdir()
            except OSError:
                break
            cur = cur.parent


@router.delete("/{pid}/reference-images/{ref_id}", status_code=204)
def delete_reference_image(pid: int, ref_id: int, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor"))):
    row = db.query(ReferenceImage).filter_by(id=ref_id, product_id=pid).first()
    if not row:
        raise HTTPException(404, "Reference image not found")
    path = row.image_path
    db.delete(row)
    db.commit()
    _delete_stored_files([path])


def _collect_and_delete_product(p: Product, db: Session) -> list[str]:
    files_to_remove = [ref.image_path for ref in getattr(p, "reference_images", []) or []]
    db.query(Product).filter(Product.parent_product_id == p.id).update({"parent_product_id": None})
    inspections = db.query(Inspection).filter(Inspection.product_id == p.id).all()
    for insp in inspections:
        files_to_remove.extend([insp.image_path, insp.annotated_path])
        for img in getattr(insp, "images", []) or []:
            files_to_remove.extend([img.image_path, img.annotated_path])
        linked_uploads = db.query(UploadedImage).filter(UploadedImage.inspection_id == insp.id).all()
        for up in linked_uploads:
            files_to_remove.append(up.image_path)
            db.delete(up)
        db.delete(insp)
    db.flush()
    db.delete(p)
    return files_to_remove


@router.delete("/{pid}", status_code=204)
def delete_product(pid: int, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor", "inspector"))):
    p = db.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found")
    files_to_remove = _collect_and_delete_product(p, db)
    db.commit()
    _delete_stored_files(files_to_remove)


@router.post("/bulk-delete")
def bulk_delete_products(body: BulkDeleteIn, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor", "inspector"))):
    unique_ids = list(dict.fromkeys(body.ids))
    files_to_remove: list[str] = []
    deleted_ids: list[int] = []
    for pid in unique_ids:
        p = db.get(Product, pid)
        if not p:
            continue
        files_to_remove.extend(_collect_and_delete_product(p, db))
        deleted_ids.append(pid)
    db.commit()
    if files_to_remove:
        _delete_stored_files(files_to_remove)
    return {"deleted": len(deleted_ids), "deleted_ids": deleted_ids}
