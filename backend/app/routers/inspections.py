import gc
import json
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, joinedload

from ..auth import current_user, require_roles
from ..config import (
    ALLOWED_TYPES,
    ANALYSIS_MAX_SIDE,
    CONTAINER_MEMORY_MB,
    ENABLE_LOCAL_CLIP,
    ENABLE_TORCHVISION_FALLBACK,
    GEMINI_API_KEY,
    LOW_MEMORY_MODE,
    MAX_UPLOAD_MB,
    MODELS_DIR,
    STORAGE_DIR,
)
from ..database import get_db, is_sqlite
from ..models import Inspection, InspectionImage, InspectionRun, Prediction, Product, ReferenceImage, Review, UploadedImage, User
from ..schemas import BulkDeleteIn, InspectionOut, ReviewIn
from ..services import annotate, category_classifier, detector, preprocess, triage
from ..services.category_config import public_config
from ..services.category_config import for_category
from ..services.category_classifier import classify, classify_multi_view
from ..services.station_hub import publish
from ..services.image_matching import image_hash, match_views as match_reference_images

router = APIRouter(prefix="/api/inspections", tags=["inspections"])


def _remove_storage_paths(paths: list[str]):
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


def _prediction_dict(d):
    return {"label": d.label, "confidence": d.confidence, "x": d.x, "y": d.y, "w": d.w, "h": d.h}


def to_out(i: Inspection) -> InspectionOut:
    images = []
    for image in getattr(i, "images", []) or []:
        try:
            predictions = json.loads(image.predictions_json or "[]")
        except (TypeError, json.JSONDecodeError):
            predictions = []
        images.append({
            "view_name": image.view_name, "verdict": image.verdict,
            "model_version": image.model_version, "simulated": image.simulated,
            "image_url": f"/files/{image.image_path}",
            "annotated_url": f"/files/{image.annotated_path}" if image.annotated_path else "",
            "predictions": predictions,
            "detection_status": "unavailable" if image.simulated else "completed",
            "detection_error": getattr(image, "detection_error", "") or "",
        })
    run = getattr(i, "run", None)
    try:
        classifications = json.loads(run.classifications_json or "[]") if run else []
    except (TypeError, json.JSONDecodeError):
        classifications = []
    try:
        matching = json.loads(run.matching_json or "{}") if run else {}
    except (TypeError, json.JSONDecodeError):
        matching = {}
    latest_review = max(i.reviews, key=lambda r: r.created_at) if getattr(i, "reviews", None) else None
    effective_verdict = latest_review.final_verdict if latest_review else i.verdict
    effective_condition = "DEFECTIVE" if effective_verdict == "FAIL" else "GOOD" if effective_verdict == "PASS" else "UNCERTAIN"
    proc = matching.get("processing", {}) if isinstance(matching, dict) else {}
    id_info = proc.get("product_identification", {}) if isinstance(proc, dict) else {}
    return InspectionOut(
        id=i.id, product_id=i.product_id, verdict=i.verdict, model_version=i.model_version,
        simulated=i.simulated, image_url=f"/files/{i.image_path}",
        annotated_url=f"/files/{i.annotated_path}" if i.annotated_path else "",
        created_at=i.created_at, predictions=i.predictions, reviews=i.reviews, images=images,
        detected_category=run.detected_category if run else (i.product.category if i.product else "UNKNOWN"),
        category_confidence=run.category_confidence if run else None,
        product_name=(getattr(run, "product_name", "") or (i.product.name if i.product else "")),
        product_type=run.product_type if run else (i.product.product_type if i.product else ""),
        material=(getattr(run, "material", "") or (i.product.material if i.product else "")),
        characteristics=getattr(run, "characteristics", "") or "",
        shape_structure=id_info.get("shape_structure", ""),
        usage=id_info.get("usage", ""),
        suitability=proc.get("suitability", "") or triage.suitability(effective_verdict, getattr(run, "product_name", "") or "", i.predictions, i.simulated),
        view_consistency=id_info.get("view_consistency", ""),
        condition=effective_condition if latest_review else (getattr(run, "condition", "") or effective_condition),
        source_mode=run.source_mode if run else "manual",
        station_id=run.station_id if run else "", classifications=classifications, matching=matching,
    )


@router.get("/categories/config")
def categories_config(_: User = Depends(current_user)):
    """Supported category views and whether real category weights are installed."""
    return public_config()


@router.get("/ai-status")
def ai_status(_: User = Depends(current_user)):
    """Safe non-secret runtime readiness summary for Render/Docker diagnostics."""
    gemini_key, gemini_model = category_classifier._effective_gemini_config()
    return {
        "gemini_configured": bool(gemini_key),
        "gemini_model": gemini_model,
        "gemini_last_error": category_classifier._last_gemini_error,
        "low_memory_mode": LOW_MEMORY_MODE,
        "container_memory_mb": CONTAINER_MEMORY_MB,
        "openclip_enabled": ENABLE_LOCAL_CLIP,
        "torchvision_enabled": ENABLE_TORCHVISION_FALLBACK,
        "yolo_classifier_present": category_classifier.CLASSIFIER_PATH.is_file(),
        "models_dir": str(MODELS_DIR),
        "storage_dir": str(STORAGE_DIR),
        "database_backend": "sqlite" if is_sqlite else "postgresql",
        "database_persistent": not is_sqlite,
    }


@router.post("/classify")
async def classify_image(file: UploadFile = File(...), _: User = Depends(current_user)):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Only JPEG, PNG or WebP images are accepted")
    data = await file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Image larger than {MAX_UPLOAD_MB} MB")
    try:
        image = preprocess.load_image(data)
    except preprocess.ImageError as exc:
        raise HTTPException(422, str(exc))
    return await run_in_threadpool(classify, image)


@router.post("/analyze-views")
async def analyze_views(
    uploaded_image_ids: str | None = Form(None),
    files: list[UploadFile] | None = File(None),
    image_views: str | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Analyze all uploaded angles together to identify product name, category, material, and characteristics."""
    loaded_views: list[tuple[str, object]] = []
    linked_rows: list[UploadedImage] = []
    if uploaded_image_ids:
        try:
            id_map = json.loads(uploaded_image_ids)
        except (TypeError, json.JSONDecodeError):
            raise HTTPException(422, "Invalid uploaded_image_ids data")
        if not isinstance(id_map, dict):
            raise HTTPException(422, "uploaded_image_ids must be an object")
        base = STORAGE_DIR.resolve()
        for view_key, image_id in id_map.items():
            row = db.query(UploadedImage).filter(UploadedImage.id == str(image_id), UploadedImage.user_id == user.id).first()
            if not row:
                continue
            target = (STORAGE_DIR / row.image_path).resolve()
            if base in target.parents and target.is_file():
                raw_img = None
                try:
                    raw_img = await run_in_threadpool(preprocess.load_image, target.read_bytes())
                    img = await run_in_threadpool(preprocess.downscale_for_analysis, raw_img, ANALYSIS_MAX_SIDE)
                    loaded_views.append((str(view_key), img))
                    linked_rows.append(row)
                except preprocess.ImageError:
                    continue
                finally:
                    if raw_img is not None:
                        raw_img.close()
    if files:
        try:
            names = json.loads(image_views) if image_views else []
        except (TypeError, json.JSONDecodeError):
            names = []
        for idx, upload in enumerate(files):
            if upload.content_type not in ALLOWED_TYPES:
                continue
            data = await upload.read()
            if not data or len(data) > MAX_UPLOAD_MB * 1024 * 1024:
                continue
            raw_img = None
            try:
                raw_img = await run_in_threadpool(preprocess.load_image, data)
                img = await run_in_threadpool(preprocess.downscale_for_analysis, raw_img, ANALYSIS_MAX_SIDE)
                view_name = str(names[idx]) if idx < len(names) else f"view-{idx + 1}"
                loaded_views.append((view_name, img))
            except preprocess.ImageError:
                continue
            finally:
                if raw_img is not None:
                    raw_img.close()
                del data

    if not loaded_views:
        raise HTTPException(422, "No valid uploaded images to analyze")

    try:
        result = await run_in_threadpool(classify_multi_view, loaded_views)
    finally:
        for _, view_img in loaded_views:
            if hasattr(view_img, "close"):
                view_img.close()
        loaded_views.clear()
        gc.collect()
    for row in linked_rows:
        row.main_object = str(result.get("product_type") or result.get("product_name") or "")[:255]
        row.product_category = str(result.get("category") or "UNKNOWN")[:255]
        row.product_name = str(result.get("product_name") or "")[:255]
        row.material = str(result.get("material") or "")[:255]
        row.description = str(result.get("characteristics") or result.get("details") or result.get("message") or "")
        row.analysis_status = "COMPLETED" if result.get("status") == "classified" else "PENDING_MODEL"
    if linked_rows:
        db.commit()
    return result


@router.post("", response_model=InspectionOut, status_code=201)
@router.post("/multi-angle", response_model=InspectionOut, status_code=201)
async def create_inspection(
    product_id: int | None = Form(None),
    front_image: UploadFile | None = File(None),
    back_image: UploadFile | None = File(None),
    side_image: UploadFile | None = File(None),
    side_images: list[UploadFile] | None = File(None),
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    image_views: str | None = Form(None),
    uploaded_image_ids: str | None = Form(None),
    category_hint: str | None = Form(None),
    auto_classify: bool = Form(False),
    source_mode: str = Form("manual"),
    station_id: str | None = Form(None),
    db: Session = Depends(get_db), user: User = Depends(current_user),
):
    product = db.get(Product, product_id) if product_id else None
    if product_id and not product:
        raise HTTPException(404, "Product profile not found")
    if source_mode not in {"manual", "automated"}:
        raise HTTPException(422, "source_mode must be manual or automated")
    named_views = [(name, upload) for name, upload in (("front", front_image), ("back", back_image)) if upload is not None]
    supplied_sides = ([side_image] if side_image is not None else []) + list(side_images or [])
    named_views.extend(("side" if index == 0 else f"side-{index + 1}", upload) for index, upload in enumerate(supplied_sides))
    if named_views and (files or file is not None):
        raise HTTPException(422, "Use either named Front/Back/Side uploads or scanner view files, not both.")
    uploads = [upload for _, upload in named_views] if named_views else list(files or [])
    if file is not None:
        uploads.insert(0, file)
    try:
        stored_id_map = json.loads(uploaded_image_ids) if uploaded_image_ids else {}
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(422, "Invalid uploaded_image_ids data")
    if stored_id_map and not isinstance(stored_id_map, dict):
        raise HTTPException(422, "uploaded_image_ids must be a view-to-id mapping")

    stored_sources = []
    if not uploads and stored_id_map:
        for view_key, image_id in stored_id_map.items():
            row = db.query(UploadedImage).filter(UploadedImage.id == str(image_id), UploadedImage.user_id == user.id).first()
            if not row:
                raise HTTPException(404, f"Uploaded image for {view_key} was not found in backend storage")
            stored_sources.append((view_key, row))
        views = [re.sub(r"[^a-zA-Z0-9_-]", "", str(v).strip().lower())[:60] for v, _ in stored_sources]
        legacy_single_upload = False
    else:
        if not uploads:
            raise HTTPException(422, "Upload at least one product view")
        if len(uploads) > 50:
            raise HTTPException(422, "An inspection can contain at most 50 views")
        legacy_single_upload = file is not None and not named_views and not files
        try:
            requested_views = json.loads(image_views) if image_views else []
        except (TypeError, json.JSONDecodeError):
            raise HTTPException(422, "Invalid image_views data")
        if requested_views and (not isinstance(requested_views, list) or len(requested_views) != len(uploads)):
            raise HTTPException(422, "Each uploaded image must have one matching view name")
        if named_views:
            views = requested_views or [name for name, _ in named_views]
        else:
            views = requested_views or ["front"] + [f"view-{n}" for n in range(2, len(uploads) + 1)]
        views = [re.sub(r"[^a-zA-Z0-9_-]", "", str(view).strip().lower())[:60] for view in views]

    if source_mode == "manual" and not legacy_single_upload and not {"front", "back"}.issubset(set(views)):
        raise HTTPException(422, "Front and Back images are required. Side is optional.")
    if source_mode == "manual" and not legacy_single_upload and any(view not in {"front", "back", "side"} and not re.fullmatch(r"side-\d+", view) for view in views):
        raise HTTPException(422, "Manual inspections support Front, Back, and multiple optional Side views.")
    if any(not view for view in views) or len(set(views)) != len(views):
        raise HTTPException(422, "View names must be non-empty and unique")

    processed = []
    classifications = []
    if stored_sources:
        for (_, row), view in zip(stored_sources, views):
            abs_path = (STORAGE_DIR / row.image_path).resolve()
            if STORAGE_DIR.resolve() not in abs_path.parents or not abs_path.is_file():
                raise HTTPException(404, f"Stored image file missing for {view}")
            raw_img = None
            try:
                raw_img = await run_in_threadpool(preprocess.load_image, abs_path.read_bytes())
                image = await run_in_threadpool(preprocess.downscale_for_analysis, raw_img, ANALYSIS_MAX_SIDE)
            except preprocess.ImageError as exc:
                raise HTTPException(422, f"{row.original_filename or view}: {exc}")
            finally:
                if raw_img is not None:
                    raw_img.close()
            processed.append({"view": view, "image": image, "classification": None})
    else:
        for upload, view in zip(uploads, views):
            if upload.content_type not in ALLOWED_TYPES:
                raise HTTPException(415, f"{upload.filename or view}: only JPEG, PNG or WebP images are accepted")
            data = await upload.read()
            if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
                raise HTTPException(413, f"{upload.filename or view}: image larger than {MAX_UPLOAD_MB} MB")
            raw_img = None
            try:
                raw_img = await run_in_threadpool(preprocess.load_image, data)
                image = await run_in_threadpool(preprocess.downscale_for_analysis, raw_img, ANALYSIS_MAX_SIDE)
            except preprocess.ImageError as exc:
                raise HTTPException(422, f"{upload.filename or view}: {exc}")
            finally:
                if raw_img is not None:
                    raw_img.close()
                del data
            processed.append({"view": view, "image": image, "classification": None})

    def _snapshot_products(items: list[Product]) -> list[SimpleNamespace]:
        snapshots = []
        for p in items:
            refs = [
                SimpleNamespace(
                    view_name=r.view_name,
                    image_scope=r.image_scope,
                    component_name=r.component_name,
                    image_path=r.image_path,
                    visual_hash=r.visual_hash,
                    verified=bool(getattr(r, "verified", True)),
                    auto_generated=bool(getattr(r, "auto_generated", False)),
                )
                for r in (getattr(p, "reference_images", []) or [])
            ]
            snapshots.append(SimpleNamespace(
                id=p.id,
                product_code=p.product_code,
                name=p.name,
                category=p.category,
                reference_images=refs,
            ))
        return snapshots

    all_products = db.query(Product).options(joinedload(Product.reference_images)).all()
    matching = await run_in_threadpool(match_reference_images, [(item["view"], item["image"]) for item in processed], _snapshot_products(all_products), STORAGE_DIR)
    matched_from_ref = False
    best_ref = matching.get("best_match")
    if not product and best_ref and (matching.get("verified_match") or float(best_ref.get("similarity") or 0) >= 0.92):
        product = db.get(Product, best_ref["product_id"])
        matched_from_ref = bool(product)
    category_confidence = None
    detected_category = product.category if product else "UNKNOWN"
    product_type = (product.product_type or product.name) if product else ""
    identification_status = "reference_match" if product and matching.get("best_match") else "manual_profile" if product else "unidentified"

    def _default_defect_labels(category_name: str) -> tuple[str, str]:
        cat_key = for_category(category_name)["key"]
        if cat_key == "electronics":
            return "Missing part,Solder bridge,Copper defect,Scratch", "Missing part"
        if cat_key == "textiles":
            return "Tear,Stain,Colour variation,Weaving defect", "Tear"
        if cat_key == "agriculture":
            return "Wear,Crack,Corrosion,Leaf spot,Discolouration", "Crack"
        if cat_key == "plastic":
            return "Moulding mark,Crack,Scratch,Surface damage", "Crack"
        return "Scratch,Dent,Crack,Corrosion,Surface damage", "Crack"

    def _find_or_create_ai_product(name: str, category: str, ptype: str, material_val: str) -> tuple[Product, bool]:
        clean_name = re.sub(r"\s+", " ", (name or "").strip())[:100]
        existing = db.query(Product).filter(Product.name.ilike(clean_name)).first()
        if existing:
            if existing.product_code and existing.product_code.startswith("AI-") and category and category != "UNKNOWN":
                existing.category = category[:60]
            if ptype and (not existing.product_type or (existing.product_code and existing.product_code.startswith("AI-"))):
                existing.product_type = ptype[:80]
            if material_val and (not existing.material or (existing.product_code and existing.product_code.startswith("AI-"))):
                existing.material = material_val[:80]
            return existing, False
        base_code = re.sub(r"[^A-Z0-9]+", "-", clean_name.upper()).strip("-")[:20] or "ITEM"
        candidate_code = f"AI-{base_code}"
        suffix = 1
        while db.query(Product).filter(Product.product_code == candidate_code).first():
            suffix += 1
            candidate_code = f"AI-{base_code}-{suffix}"
        dlabels, clabels = _default_defect_labels(category)
        new_prod = Product(
            name=clean_name,
            product_code=candidate_code,
            category=(category or "Other Materials")[:60],
            product_type=(ptype or clean_name)[:80],
            material=(material_val or "")[:80],
            defect_labels=dlabels,
            critical_labels=clabels,
        )
        db.add(new_prod)
        db.flush()
        return new_prod, True

    def profile_for_category(category_name: str | None, allow_fallback: bool = True):
        if not all_products:
            return None
        if not category_name:
            return all_products[-1] if allow_fallback else None
        category_key = for_category(category_name)["key"]
        exact = next((item for item in all_products if item.category.strip().lower() == category_name.strip().lower()), None)
        if exact:
            return exact
        by_key = next((item for item in all_products if for_category(item.category)["key"] == category_key), None)
        if by_key:
            return by_key
        if category_key == "water-bottles":
            plastic = next((item for item in all_products if for_category(item.category)["key"] == "plastic"), None)
            if plastic:
                return plastic
        if category_key == "tools-equipment":
            metal = next((item for item in all_products if for_category(item.category)["key"] == "steel-metal"), None)
            if metal:
                return metal
        if not allow_fallback:
            return None
        other = next((item for item in all_products if for_category(item.category)["key"] == "other-materials"), None)
        return other or all_products[0]

    created_new_product = False
    if product and matching.get("best_match"):
        identification_status = "reference_match" if matching.get("verified_match") else "pending_reference_match"

    joint_cls = await run_in_threadpool(classify_multi_view, [(item["view"], item["image"]) for item in processed])
    if joint_cls.get("status") == "classified":
        for item in processed:
            if item.get("classification") is None:
                item["classification"] = joint_cls
                classifications.append({"view": item["view"], **joint_cls})
        detected_category = joint_cls.get("category") or detected_category
        category_confidence = joint_cls.get("confidence")
        if joint_cls.get("product_type"):
            product_type = joint_cls["product_type"]
        # Do not let an unverified visual hash match override a clearly identified different AI category
        if (
            matched_from_ref
            and not product_id
            and not matching.get("verified_match")
            and joint_cls.get("category_key")
            and product
            and for_category(product.category)["key"] != joint_cls.get("category_key")
        ):
            product = None
            matched_from_ref = False
        if not product:
            ai_name = (joint_cls.get("product_name") or "").strip()
            if ai_name:
                product, created_new_product = _find_or_create_ai_product(
                    ai_name,
                    detected_category,
                    product_type,
                    joint_cls.get("material") or "",
                )
                identification_status = "ai_assistant_new_product" if created_new_product else "ai_assistant"
            else:
                product = profile_for_category(detected_category)
                identification_status = "ai_assistant"

    if auto_classify:
        if source_mode == "automated" and station_id:
            await publish(station_id, {"event": "classifying", "state": "classifying", "message": "Identifying product category"})
        unresolved = [item["classification"] for item in processed if not item["classification"] or item["classification"]["status"] != "classified"]
        categories = {item["classification"]["category_key"] for item in processed if item["classification"] and item["classification"].get("category_key")}
        if not unresolved and len(categories) == 1:
            category_key = next(iter(categories))
            category_confidence = min(item["classification"]["confidence"] for item in processed)
            detected_category = next(item["classification"]["category"] for item in processed)
            product_type = next((item["classification"].get("product_type") for item in processed if item["classification"].get("product_type")), product_type)
            identification_status = "category_classifier"
            if source_mode == "automated" and station_id:
                await publish(station_id, {"event": "category_identified", "state": "classified", "message": f"Identified {detected_category} ({category_confidence:.0%})",
                                           "product_category": detected_category, "product_type": product_type, "category_confidence": category_confidence})
            if product_id and product and for_category(product.category)["key"] != category_key:
                raise HTTPException(422, "Selected product profile conflicts with the detected image category.")
            if not product:
                product = profile_for_category(detected_category)
        elif not product and category_hint:
            product = profile_for_category(category_hint, allow_fallback=False) or profile_for_category(category_hint)
            if product:
                detected_category = category_hint if joint_cls.get("status") != "classified" else detected_category
                identification_status = "manual_category"
    elif not product and category_hint:
        product = profile_for_category(category_hint, allow_fallback=False) or profile_for_category(category_hint)
        if product:
            detected_category = category_hint if joint_cls.get("status") != "classified" else detected_category
            identification_status = "manual_category"

    if not product:
        raise HTTPException(422, "No matching reference or category profile was found. Select the product profile or category to run independent defect analysis.")

    auto_created_refs = []
    selected_comparison = await run_in_threadpool(match_reference_images, [(item["view"], item["image"]) for item in processed], _snapshot_products([product]), STORAGE_DIR)
    if (created_new_product or not selected_comparison.get("best_match")) and joint_cls.get("status") == "classified":
        existing_ref_views = {ref.view_name.lower() for ref in (getattr(product, "reference_images", []) or []) if ref.image_scope == "external"}
        cat_slug = re.sub(r"[^a-z0-9_-]+", "-", (product.category or "other").lower()).strip("-") or "other"
        for item in processed:
            view = item["view"]
            norm_view = "side" if view.startswith("side-") else view
            if norm_view in existing_ref_views and view in existing_ref_views:
                continue
            ref_rel = Path("references") / "auto" / cat_slug / str(product.id) / f"{view}-{uuid.uuid4().hex[:10]}.jpg"
            ref_abs = STORAGE_DIR / ref_rel
            ref_abs.parent.mkdir(parents=True, exist_ok=True)
            item["image"].save(ref_abs, quality=92)
            ref_row = ReferenceImage(
                product_id=product.id,
                view_name=view,
                image_scope="external",
                component_name="",
                image_path=ref_rel.as_posix(),
                visual_hash=image_hash(item["image"]),
                verified=False,
                auto_generated=True,
            )
            db.add(ref_row)
            auto_created_refs.append({"view_name": view, "image_url": f"/files/{ref_rel.as_posix()}", "verified": False})
        if auto_created_refs:
            db.flush()
            selected_comparison = await run_in_threadpool(match_reference_images, [(item["view"], item["image"]) for item in processed], _snapshot_products([product]), STORAGE_DIR)

    selected_reference = selected_comparison.get("best_match") or selected_comparison.get("closest_candidate")
    verified_match = bool(selected_comparison.get("status") == "matched")
    pending_match = bool(selected_comparison.get("status") == "matched_pending") and not auto_created_refs
    if selected_reference:
        matching["selected_reference"] = selected_reference
        matching["selected_reference_confident"] = verified_match
    matching["reference_available"] = bool(selected_reference)
    matching["auto_created_reference"] = bool(auto_created_refs)
    matching["auto_created_count"] = len(auto_created_refs)
    matching["auto_created_product"] = product.name if created_new_product else ""
    matching["reference_comparison_status"] = (
        "auto_created" if auto_created_refs else
        "matched" if verified_match else
        "matched_pending" if pending_match else
        "unverified" if selected_reference else
        "not_performed"
    )
    matching["reference_comparison_message"] = (
        f"No existing reference existed. Created Pending Verification reference view(s) for '{product.name}' so future uploads can compare automatically." if auto_created_refs else
        "All uploaded views matched and were compared with approved original references." if verified_match else
        "Matched and compared against previously auto-generated Pending Verification references (approve in Product Management to verify)." if pending_match else
        "Available corresponding original views were compared; missing angles or match confidence remain unverified." if selected_reference else
        "No matching original reference was found; independent AI product identification and defect analysis completed without reference comparison."
    )
    matching["product_identification_status"] = identification_status
    candidate = matching.get("best_match") or matching.get("closest_candidate")
    if candidate:
        matching["selected_product_id"] = product.id
        matching["selected_product_matches"] = candidate["product_id"] == product.id

    first_cls = joint_cls if joint_cls.get("status") == "classified" else (next((c for c in classifications if c), None) or joint_cls or {})
    if identification_status == "manual_category" and not first_cls.get("product_name"):
        product_name = f"Unidentified ({category_hint})" if category_hint else "Unidentified Product"
        if not first_cls.get("product_type"):
            product_type = ""
    else:
        product_name = first_cls.get("product_name") or (product.name if product else "")
    material = first_cls.get("material") or ("" if identification_status == "manual_category" else (product.material if product else ""))
    characteristics = first_cls.get("characteristics") or joint_cls.get("characteristics") or ""
    shape_structure = first_cls.get("shape_structure") or ""
    usage_desc = first_cls.get("usage") or ""
    view_consistency = first_cls.get("view_consistency") or ""
    if first_cls.get("product_type"):
        product_type = first_cls["product_type"]
    if first_cls.get("category") and first_cls.get("category") != "UNKNOWN" and not product_id:
        detected_category = first_cls["category"]
    if product and (product.product_code or "").startswith("AI-"):
        if detected_category and detected_category != "UNKNOWN":
            product.category = detected_category[:60]
        if product_type:
            product.product_type = product_type[:80]
        if material:
            product.material = material[:80]

    labels = [s.strip() for s in product.defect_labels.split(",") if s.strip()]
    critical = {s.strip().lower() for s in product.critical_labels.split(",") if s.strip()}
    if source_mode == "automated" and station_id:
        await publish(station_id, {"event": "inspection_started", "state": "inspecting", "message": f"Running {product.category} defect model"})
    for item in processed:
        image = item["image"]
        try:
            gemini_hint = joint_cls if str(joint_cls.get("provider") or "").startswith("gemini:") else item.get("classification")
            detections, model_version, simulated = await run_in_threadpool(
                detector.detect, image, product.category, labels, gemini_hint, item["view"]
            )
            item["detection_error"] = ""
        except Exception as exc:
            detections, model_version, simulated = [], "unavailable:detector-error", True
            item["detection_error"] = str(exc)[:300]
        triaged = "NEEDS_REVIEW" if simulated else triage.decide(detections, product.conf_threshold, product.fail_count, critical)
        product_mismatch = bool(product_id) and (matching.get("selected_product_matches") is False) and bool(matching.get("verified_match"))
        verdict = "FAIL" if triaged == "FAIL" else "NEEDS_REVIEW" if product_mismatch else triaged
        item.update({"detections": detections, "model_version": model_version, "simulated": simulated, "verdict": verdict})
        if source_mode == "automated" and station_id:
            await publish(station_id, {"event": "view_processed", "state": "inspecting", "view": item["view"],
                                       "message": f"Inspected {item['view']} view", "defects_detected": len(detections)})

    verdicts = [item["verdict"] for item in processed]
    overall = "FAIL" if "FAIL" in verdicts else "NEEDS_REVIEW" if "NEEDS_REVIEW" in verdicts else "PASS"
    overall_condition = "DEFECTIVE" if overall == "FAIL" else "GOOD" if overall == "PASS" else "UNCERTAIN"
    all_detections = [d for item in processed for d in item["detections"]]
    simulated_any = any(item["simulated"] for item in processed)
    suitability_text = triage.suitability(overall, product_name, all_detections, simulated_any)
    view_detection_statuses = [
        {"view_name": item["view"], "status": "unavailable" if item["simulated"] else "completed",
         "error": item.get("detection_error", ""), "defect_count": len(item["detections"]),
         "max_severity": max(
             (triage.severity(d, critical, product.conf_threshold) for d in item["detections"]),
             key=lambda s: {"High": 3, "Medium": 2, "Low": 1}.get(s, 0),
             default="None",
         )}
        for item in processed
    ]
    detection_states = {item["status"] for item in view_detection_statuses}
    matching["processing"] = {
        "product_identification": {
            "status": identification_status, "category": detected_category,
            "product_name": product_name, "product_type": product_type,
            "material": material, "shape_structure": shape_structure,
            "characteristics": characteristics, "usage": usage_desc,
            "view_consistency": view_consistency,
        },
        "reference_matching": "auto_created_pending" if auto_created_refs else "matched" if verified_match else "matched_pending" if pending_match else "not_performed" if not matching["reference_available"] else "unverified",
        "reference_comparison": matching["reference_comparison_status"],
        "defect_detection": "unavailable" if detection_states == {"unavailable"} else "partial" if "unavailable" in detection_states else "completed",
        "suitability": suitability_text,
        "views": view_detection_statuses,
        "result_generation": "completed",
    }
    first = processed[0]
    category_folder = re.sub(r"[^a-z0-9_-]", "-", product.category.lower()).strip("-")[:60] or "other"
    inspection = Inspection(user_id=user.id, product_id=product.id, image_path="pending.jpg", annotated_path="",
                            verdict=overall, model_version=first["model_version"],
                            simulated=any(item["simulated"] for item in processed))
    # Keep the original image and prediction columns populated for older pages and clients.
    inspection.predictions = [Prediction(**_prediction_dict(d)) for d in first["detections"]]
    inspection.run = InspectionRun(
        detected_category=detected_category, category_confidence=category_confidence,
        product_name=product_name, product_type=product_type,
        material=material, characteristics=characteristics, condition=overall_condition,
        source_mode=source_mode, station_id=station_id or "",
        classifications_json=json.dumps(classifications),
        matching_json=json.dumps(matching),
    )
    db.add(inspection)
    db.flush()
    folder = Path("categories") / category_folder / f"VIS-{inspection.id:06d}"
    try:
        for item in processed:
            view = item["view"]
            image_path = folder / "original" / f"{view}.jpg"
            annotated_path = folder / "annotated" / f"{view}.jpg"
            (STORAGE_DIR / image_path).parent.mkdir(parents=True, exist_ok=True)
            (STORAGE_DIR / annotated_path).parent.mkdir(parents=True, exist_ok=True)
            item["image"].save(STORAGE_DIR / image_path, quality=92)
            annotate.draw(item["image"], item["detections"], product.conf_threshold).save(STORAGE_DIR / annotated_path, quality=90)
            db.add(InspectionImage(
                inspection_id=inspection.id, view_name=view, image_path=image_path.as_posix(),
                annotated_path=annotated_path.as_posix(), verdict=item["verdict"],
                model_version=item["model_version"], simulated=item["simulated"],
                predictions_json=json.dumps([_prediction_dict(d) for d in item["detections"]]),
                detection_error=item.get("detection_error", ""),
            ))
        inspection.image_path = (folder / "original" / f"{first['view']}.jpg").as_posix()
        inspection.annotated_path = (folder / "annotated" / f"{first['view']}.jpg").as_posix()
        if stored_id_map:
            for image_id in stored_id_map.values():
                up_row = db.query(UploadedImage).filter(UploadedImage.id == str(image_id), UploadedImage.user_id == user.id).first()
                if up_row:
                    up_row.inspection_id = inspection.id
                    up_row.product_category = detected_category
                    up_row.product_name = product_name
                    up_row.main_object = product_type or product_name
                    up_row.material = material
                    up_row.description = characteristics
                    up_row.analysis_status = "COMPLETED"
        db.commit()
        db.refresh(inspection)
    except Exception:
        db.rollback()
        raise
    finally:
        for item in processed:
            img = item.get("image")
            if img is not None and hasattr(img, "close"):
                img.close()
            item["image"] = None
        gc.collect()
    return to_out(inspection)


@router.post("/quality")
async def check_quality(file: UploadFile = File(...), _: User = Depends(current_user)):
    try:
        data = await file.read()
        return await run_in_threadpool(lambda: preprocess.quality_report(preprocess.load_image(data)))
    except preprocess.ImageError as exc:
        raise HTTPException(422, str(exc))


@router.get("", response_model=list[InspectionOut])
def list_inspections(verdict: str | None = None, limit: int = 50, db: Session = Depends(get_db), _: User = Depends(current_user)):
    q = db.query(Inspection).order_by(Inspection.id.desc())
    if verdict:
        q = q.filter(Inspection.verdict == verdict)
    return [to_out(i) for i in q.limit(min(limit, 200)).all()]


@router.get("/{iid}", response_model=InspectionOut)
def get_inspection(iid: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    i = db.get(Inspection, iid)
    if not i:
        raise HTTPException(404, "Inspection not found")
    return to_out(i)


@router.post("/{iid}/review", response_model=InspectionOut)
def review(iid: int, body: ReviewIn, db: Session = Depends(get_db), user: User = Depends(require_roles("admin", "supervisor", "inspector"))):
    i = db.get(Inspection, iid)
    if not i:
        raise HTTPException(404, "Inspection not found")
    db.add(Review(inspection_id=i.id, user_id=user.id, decision=body.decision, final_verdict=body.final_verdict, reason=body.reason))
    if i.run:
        i.run.condition = "DEFECTIVE" if body.final_verdict == "FAIL" else "GOOD" if body.final_verdict == "PASS" else "UNCERTAIN"
    db.commit(); db.refresh(i)
    return to_out(i)


def _collect_and_delete_inspection(i: Inspection, db: Session) -> list[str]:
    file_paths = [i.image_path, i.annotated_path]
    for img in getattr(i, "images", []) or []:
        file_paths.extend([img.image_path, img.annotated_path])
    linked_uploads = db.query(UploadedImage).filter(UploadedImage.inspection_id == i.id).all()
    for up in linked_uploads:
        file_paths.append(up.image_path)
        db.delete(up)
    db.delete(i)
    return file_paths


@router.delete("/{iid}", status_code=204)
def delete_inspection(iid: int, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor", "inspector"))):
    i = db.get(Inspection, iid)
    if not i:
        raise HTTPException(404, "Inspection not found")
    file_paths = _collect_and_delete_inspection(i, db)
    db.commit()
    _remove_storage_paths(file_paths)


@router.post("/bulk-delete")
def bulk_delete_inspections(body: BulkDeleteIn, db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "supervisor", "inspector"))):
    unique_ids = list(dict.fromkeys(body.ids))
    file_paths: list[str] = []
    deleted_ids: list[int] = []
    for iid in unique_ids:
        i = db.get(Inspection, iid)
        if not i:
            continue
        file_paths.extend(_collect_and_delete_inspection(i, db))
        deleted_ids.append(iid)
    db.commit()
    if file_paths:
        _remove_storage_paths(file_paths)
    return {"deleted": len(deleted_ids), "deleted_ids": deleted_ids}
