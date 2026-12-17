"""Index real images placed in backend/Reference_Images.

Run from the project root after creating product records with matching product_code values:
    python -m backend.import_reference_images
"""
import re
import sys
from pathlib import Path

# Apply the application's idempotent table/column migrations before querying it.
from backend.app.main import app as _application
from backend.app.config import ALLOWED_TYPES, MAX_UPLOAD_MB, REFERENCE_LIBRARY_DIR, STORAGE_DIR
from backend.app.database import SessionLocal
from backend.app.models import Product, ReferenceImage
from backend.app.services.image_matching import image_hash
from backend.app.services.preprocess import ImageError, load_image


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", value.strip().lower()).strip("-") or "uncategorized"


def source_records(product_dir: Path):
    for scope_dir in product_dir.iterdir():
        if not scope_dir.is_dir() or scope_dir.name.lower() not in {"external", "internal"}:
            continue
        scope = scope_dir.name.lower()
        for image_path in scope_dir.rglob("*"):
            if not image_path.is_file() or image_path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            relative = image_path.relative_to(scope_dir)
            component = relative.parts[0] if scope == "internal" and len(relative.parts) > 1 else ""
            if scope == "internal" and not component:
                print(f"SKIP {image_path}: internal images must be inside a component folder")
                continue
            view = re.sub(r"[^a-zA-Z0-9_-]", "", image_path.stem.strip().lower())[:60]
            if view:
                yield image_path, scope, component[:120], view


def import_library() -> int:
    session = SessionLocal()
    registered = updated = skipped = 0
    try:
        if not REFERENCE_LIBRARY_DIR.exists():
            print(f"Reference folder not found: {REFERENCE_LIBRARY_DIR}")
            return 1
        for category_dir in REFERENCE_LIBRARY_DIR.iterdir():
            if not category_dir.is_dir():
                continue
            for subcategory_dir in category_dir.iterdir():
                if not subcategory_dir.is_dir():
                    continue
                for product_dir in subcategory_dir.iterdir():
                    if not product_dir.is_dir():
                        continue
                    code = product_dir.name.strip().upper()
                    product = session.query(Product).filter(Product.product_code == code).first()
                    if not product:
                        found_images = any(path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES for path in product_dir.rglob("*"))
                        if found_images:
                            print(f"SKIP {product_dir}: register a product with product_code={code} first")
                            skipped += 1
                        continue
                    for source, scope, component, view in source_records(product_dir):
                        data = source.read_bytes()
                        if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
                            print(f"SKIP {source}: exceeds {MAX_UPLOAD_MB} MB")
                            skipped += 1
                            continue
                        mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}[source.suffix.lower()]
                        if mime not in ALLOWED_TYPES:
                            skipped += 1
                            continue
                        try:
                            decoded = load_image(data)
                        except ImageError as exc:
                            print(f"SKIP {source}: {exc}")
                            skipped += 1
                            continue
                        relative = Path("references") / "imported" / slug(product.category) / slug(product.subcategory) / slug(code) / scope
                        if component:
                            relative /= slug(component)
                        relative /= f"{source_name(source)}{source.suffix.lower()}"
                        target = STORAGE_DIR / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(data)
                        row = session.query(ReferenceImage).filter_by(product_id=product.id, image_path=relative.as_posix()).first()
                        if row:
                            row.view_name, row.image_scope, row.component_name = view, scope, component
                            row.visual_hash = image_hash(decoded)
                            updated += 1
                        else:
                            session.add(ReferenceImage(product_id=product.id, view_name=view, image_scope=scope,
                                                       component_name=component, image_path=relative.as_posix(),
                                                       visual_hash=image_hash(decoded)))
                            registered += 1
        session.commit()
        print(f"Reference import complete: {registered} registered, {updated} updated, {skipped} skipped.")
        return 0 if not skipped else 2
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def source_name(path: Path) -> str:
    # Keep the source basename, sanitized, so repeated imports update the same row.
    stem = re.sub(r"[^a-zA-Z0-9_-]", "-", path.stem).strip("-") or "reference"
    return stem


if __name__ == "__main__":
    sys.exit(import_library())
