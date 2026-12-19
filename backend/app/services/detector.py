"""Defect detector.

Uses:
1. Trained YOLO weights if `ultralytics` and `<category>.pt` weights exist.
2. Gemini Vision defect inspection when `GEMINI_API_KEY` is configured.
3. OpenCLIP + OpenCV multi-patch visual defect & anomaly inspection when
   local OpenCLIP weights are available (no fabricated random boxes).
4. Safe unavailable fallback (`simulated=True`) if no runtime is available.
"""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from PIL import Image
from ..config import GEMINI_API_KEY, GEMINI_MODEL, MODELS_DIR
from .category_classifier import _effective_gemini_config, _get_clip_bundle, analyze_with_gemini
from .category_config import for_category

try:  # optional heavy dependency
    from ultralytics import YOLO
except ImportError:  # pragma: no cover
    YOLO = None

_cache: dict = {}
_defect_text_cache = None

DEFECT_PROMPTS = [
    ("Intact", "a clean intact undamaged product tool part bottle or surface in good condition without breaks or rust"),
    ("Crack / Break", "a broken cracked shattered or split plastic or structural frame with a fracture gap"),
    ("Scratch / Abrasion", "deep ugly gouge scratches or scraped damage across a finished product surface"),
    ("Dent / Deformation", "a crushed bent crumpled or visibly dented damaged body"),
    ("Corrosion / Rust", "heavy orange rust patches oxidized flaking corrosion or tarnished metal surface damage"),
    ("Stain / Contamination", "dirty dark liquid stains mold burn marks or heavy chemical contamination spots"),
    ("Tear / Hole", "torn ripped punctured fabric hole or broken missing chunk"),
]


@dataclass
class Detection:
    label: str
    confidence: float
    x: float
    y: float
    w: float
    h: float


def _slug(category: str) -> str:
    return "".join(c.lower() if c.isalnum() else "_" for c in category)


def model_path(category: str) -> Path:
    configured = MODELS_DIR / f"{for_category(category)['key']}.pt"
    legacy = MODELS_DIR / f"{_slug(category)}.pt"
    project_legacy = Path.cwd() / "models" / f"{_slug(category)}.pt"
    if configured.exists():
        return configured
    if legacy.exists():
        return legacy
    return project_legacy if project_legacy.exists() else configured


def _get_defect_text_feats(bundle):
    global _defect_text_cache
    if _defect_text_cache is not None:
        return _defect_text_cache
    import open_clip
    torch = bundle["torch"]
    model = bundle["model"]
    tokenizer = open_clip.get_tokenizer("ViT-B-32-quickgelu")
    with torch.no_grad():
        tokens = tokenizer([prompt for _, prompt in DEFECT_PROMPTS])
        feats = model.encode_text(tokens)
        feats = feats / feats.norm(dim=-1, keepdim=True)
    _defect_text_cache = feats.cpu()
    return _defect_text_cache


def _refine_box_opencv(crop: Image.Image, patch_box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Locate the highest high-frequency / contrast anomaly subregion inside a flagged patch."""
    px, py, pw, ph = patch_box
    try:
        import cv2
        arr = np.asarray(crop.convert("L"), dtype=np.float32)
        h, w = arr.shape
        gx = cv2.Sobel(arr, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(arr, cv2.CV_32F, 0, 1, ksize=3)
        mag = cv2.GaussianBlur(np.hypot(gx, gy), (15, 15), 0)
        # Split patch into 3x3 cells and center bounding box around peak gradient cell
        best_r, best_c, best_val = 1, 1, -1.0
        for r in range(3):
            for c in range(3):
                y0, y1 = r * h // 3, (r + 1) * h // 3
                x0, x1 = c * w // 3, (c + 1) * w // 3
                val = float(mag[y0:y1, x0:x1].mean())
                if val > best_val:
                    best_val = val
                    best_r, best_c = r, c
        sub_w = round(pw * 0.55, 4)
        sub_h = round(ph * 0.55, 4)
        sub_x = round(max(0.0, min(1.0 - sub_w, px + (best_c * 0.22 + 0.05) * pw)), 4)
        sub_y = round(max(0.0, min(1.0 - sub_h, py + (best_r * 0.22 + 0.05) * ph)), 4)
        return sub_x, sub_y, sub_w, sub_h
    except Exception:
        return round(px + pw * 0.15, 4), round(py + ph * 0.15, 4), round(pw * 0.7, 4), round(ph * 0.7, 4)


def _detect_with_clip_opencv(img: Image.Image, labels: list[str]) -> tuple[list[Detection], str, bool] | None:
    """Scan global + 3x3 spatial patches via OpenCLIP + OpenCV for visible surface defects."""
    if float(np.asarray(img.convert("L"), dtype=np.float32).std()) < 3.0:
        return None
    bundle = _get_clip_bundle()
    if bundle is None:
        return None
    torch = bundle["torch"]
    model = bundle["model"]
    preprocess = bundle["preprocess"]
    text_feats = _get_defect_text_feats(bundle)

    rgb = img.convert("RGB")
    rgb.thumbnail((1024, 1024))
    W, H = rgb.size
    patches: list[tuple[Image.Image, tuple[float, float, float, float]]] = []
    for r in range(3):
        for c in range(3):
            x_rel = c * 0.28
            y_rel = r * 0.28
            size_rel = 0.44
            crop = rgb.crop((
                int(x_rel * W),
                int(y_rel * H),
                int(min(1.0, x_rel + size_rel) * W),
                int(min(1.0, y_rel + size_rel) * H),
            ))
            patches.append((crop, (x_rel, y_rel, size_rel, size_rel)))

    sim_rows = []
    with torch.no_grad():
        for crop, _ in patches:
            tensor = preprocess(crop).unsqueeze(0)
            feat = model.encode_image(tensor)
            feat = feat / feat.norm(dim=-1, keepdim=True)
            sim_rows.append((feat @ text_feats.T).squeeze(0).cpu().numpy())
            del tensor, feat
    sims = np.stack(sim_rows, axis=0)  # shape (9, 7)
    rgb.close()

    allowed_lower = {lbl.strip().lower() for lbl in labels if lbl.strip()}
    findings: list[Detection] = []
    # Require clear localized defect margin over intact baseline so clean tools/textures stay PASS
    best_patch = None
    best_margin = -1.0
    for idx, (crop, box) in enumerate(patches):
        intact_cos = float(sims[idx, 0])
        defect_scores = sims[idx, 1:]
        top_d = int(np.argmax(defect_scores))
        defect_cos = float(defect_scores[top_d])
        margin = defect_cos - intact_cos
        prob = float(1.0 / (1.0 + np.exp(-32.0 * (margin - 0.018))))
        if margin > 0.036 and prob >= 0.64:
            if margin > best_margin:
                best_margin = margin
                best_patch = (crop, box, DEFECT_PROMPTS[top_d + 1][0], round(min(0.96, prob), 4))

    if best_patch is not None:
        crop, box, raw_label, conf = best_patch
        label = raw_label
        if allowed_lower:
            for candidate in labels:
                cl = candidate.strip().lower()
                if cl and (cl in raw_label.lower() or raw_label.split("/")[0].strip().lower() in cl):
                    label = candidate.strip()
                    break
        bx, by, bw, bh = _refine_box_opencv(crop, box)
        findings.append(Detection(label=label, confidence=conf, x=bx, y=by, w=bw, h=bh))

    for crop, _ in patches:
        crop.close()
    return findings, "openclip+opencv:ViT-B-32", False


def detect(
    img: Image.Image,
    category: str,
    labels: list[str],
    vision_analysis: dict | None = None,
    view_name: str | None = None,
):
    """Return (detections, model_version, simulated)."""
    path = model_path(category)
    if YOLO is not None and path.exists():
        if str(path) not in _cache:  # cache loaded weights between requests
            _cache[str(path)] = YOLO(str(path))
        result = _cache[str(path)].predict(img, verbose=False)[0]
        names = result.names
        W, H = img.size
        dets = []
        for b in result.boxes:
            x1, y1, x2, y2 = b.xyxy[0].tolist()
            dets.append(Detection(names[int(b.cls)], float(b.conf), x1 / W, y1 / H, (x2 - x1) / W, (y2 - y1) / H))
        return dets, f"yolo:{path.name}", False

    gemini_key, gemini_model = _effective_gemini_config()
    if GEMINI_API_KEY and not gemini_key:
        gemini_key = GEMINI_API_KEY
    if gemini_key or (isinstance(vision_analysis, dict) and str(vision_analysis.get("provider") or "").startswith("gemini:")):
        analysis = vision_analysis or analyze_with_gemini(img)
        if analysis is not None:
            dets = []
            norm_view = (view_name or "").strip().lower()
            for d in analysis.get("defects", []):
                try:
                    d_view = str(d.get("view") or "").strip().lower()
                    if norm_view and d_view and d_view != norm_view and norm_view not in d_view:
                        continue
                    label = str(d.get("label") or "Defect").strip()
                    conf = max(0.0, min(1.0, float(d.get("confidence") or 0.75)))
                    x = max(0.0, min(0.95, float(d.get("x") or 0.25)))
                    y = max(0.0, min(0.95, float(d.get("y") or 0.25)))
                    w = max(0.05, min(1.0 - x, float(d.get("w") or 0.2)))
                    h = max(0.05, min(1.0 - y, float(d.get("h") or 0.2)))
                    dets.append(Detection(label, conf, x, y, w, h))
                except (TypeError, ValueError):
                    continue
            uncertain = analysis.get("condition") == "UNCERTAIN" and not dets
            return dets, f"gemini:{gemini_model or GEMINI_MODEL}", uncertain

    clip_scan = _detect_with_clip_opencv(img, labels)
    if clip_scan is not None:
        return clip_scan

    # Fallback when neither YOLO weights, Gemini API key, nor OpenCLIP is available.
    return [], "unavailable:no-trained-weights", True
