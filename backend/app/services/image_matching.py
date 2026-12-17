"""Lightweight perceptual matching for registered reference photographs."""
from PIL import Image, ImageOps


def _hash(image: Image.Image) -> int:
    gray = ImageOps.grayscale(ImageOps.fit(image, (9, 8)))
    pixels = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return value


def image_hash(image: Image.Image) -> str:
    """Precompute a compact visual descriptor when a reference is registered."""
    return f"{_hash(image):016x}"


def match_views(uploads, products, storage_dir):
    """Compare each uploaded angle only with the same stored reference angle."""
    ranked = []
    for product in products:
        groups = {}
        for ref in product.reference_images:
            groups.setdefault((ref.image_scope, ref.component_name or ""), {}).setdefault(ref.view_name.lower(), []).append(ref)
        for (scope, component), refs in groups.items():
            per_view = []
            unmatched_views = []
            for view_name, image in uploads:
                normalized_view = view_name.lower()
                reference_angle = normalized_view if normalized_view in refs else "side" if normalized_view == "side" or normalized_view.startswith("side-") else normalized_view
                angle_refs = refs.get(reference_angle, [])
                if not angle_refs:
                    unmatched_views.append(view_name)
                    continue
                try:
                    uploaded_hash = _hash(image)
                    scores = []
                    for ref in angle_refs:
                        reference_hash = int(ref.visual_hash, 16) if ref.visual_hash else None
                        if reference_hash is None:
                            with Image.open(storage_dir / ref.image_path) as source:
                                reference_hash = _hash(source.convert("RGB"))
                        score = 1 - ((uploaded_hash ^ reference_hash).bit_count() / 64)
                        scores.append({"view_name": view_name, "image_scope": scope, "component_name": component,
                                       "verified": bool(getattr(ref, "verified", True)),
                                       "auto_generated": bool(getattr(ref, "auto_generated", False)),
                                       "image_url": f"/files/{ref.image_path}", "similarity": round(score, 4)})
                    per_view.append(max(scores, key=lambda item: (item["verified"], item["similarity"])))
                except (OSError, ValueError):
                    unmatched_views.append(view_name)
            if per_view:
                mean_score = sum(view["similarity"] for view in per_view) / len(per_view)
                all_verified = all(view.get("verified", True) for view in per_view)
                ranked.append({"product_id": product.id, "product_code": product.product_code, "product_name": product.name, "category": product.category,
                               "image_scope": scope, "component_name": component,
                               "verified": all_verified,
                               "matched_view_count": len(per_view), "uploaded_view_count": len(uploads),
                               "unmatched_views": unmatched_views,
                               "similarity": round(mean_score, 4), "matched_view": max(per_view, key=lambda view: view["similarity"])["view_name"],
                               "per_view": per_view})
    ranked.sort(key=lambda item: (item["verified"], item["similarity"]), reverse=True)
    if not ranked:
        names = ", ".join(view for view, _ in uploads)
        return {"status": "unavailable", "message": f"No product has matching original reference views for: {names}.", "candidates": []}
    top = ranked[0]
    # Conservative threshold; perceptual hashes work best on similar framing/backgrounds.
    confident = top["similarity"] >= 0.70 and top["matched_view_count"] == top["uploaded_view_count"]
    verified_match = confident and top.get("verified", True)
    pending_match = confident and not top.get("verified", True)
    status = "matched" if verified_match else "matched_pending" if pending_match else "no_confident_match"
    return {"status": status, "threshold": 0.70,
            "best_match": top if confident else None, "closest_candidate": top,
            "verified_match": verified_match,
            "candidates": ranked[:5],
            "message": "Only corresponding original angles are compared. Pending references require admin/supervisor verification; visual similarity is not proof of exact physical identity."}
