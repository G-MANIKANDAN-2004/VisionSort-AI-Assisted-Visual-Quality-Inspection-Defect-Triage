"""Image validation and preprocessing (OpenCV if installed, Pillow fallback)."""
import io
import numpy as np
from PIL import Image, ImageOps

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

MIN_SIDE = 64
MAX_SIDE = 8000
ANALYSIS_DEFAULT_MAX_SIDE = 1280


class ImageError(ValueError):
    pass


def load_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        img.load()
    except Exception as exc:
        raise ImageError("File is not a readable image") from exc
    img = img.convert("RGB")
    w, h = img.size
    if min(w, h) < MIN_SIDE:
        raise ImageError(f"Image too small (minimum {MIN_SIDE}px per side)")
    if max(w, h) > MAX_SIDE:
        raise ImageError(f"Image too large (maximum {MAX_SIDE}px per side)")
    return img


def downscale_for_analysis(img: Image.Image, max_side: int = ANALYSIS_DEFAULT_MAX_SIDE) -> Image.Image:
    """Return an RGB copy bounded to max_side px so AI/OpenCV checks do not blow RAM on 8K photos."""
    rgb = img.convert("RGB") if img.mode != "RGB" else img
    if max(rgb.size) <= max_side:
        return rgb.copy()
    resized = rgb.copy()
    resampling = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    resized.thumbnail((max_side, max_side), resampling)
    return resized


def quality_report(img: Image.Image) -> dict:
    """Brightness and sharpness measured from pixels on a bounded working copy."""
    orig_w, orig_h = img.size
    sample = img.copy()
    resampling = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR
    sample.thumbnail((640, 640), resampling)
    gray = np.asarray(sample.convert("L"), dtype=np.float32)
    sample.close()
    if cv2 is not None:
        sharp = float(cv2.Laplacian(gray, cv2.CV_32F).var())
    else:
        lap = (4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:])
        sharp = float(lap.var())
    bright = float(gray.mean())
    del gray
    return {
        "width": orig_w, "height": orig_h,
        "brightness": round(bright, 1), "sharpness": round(sharp, 1),
        "ok": 50 < bright < 210 and sharp > 50,
    }


def prepare_for_model(img: Image.Image, size: int = 640) -> np.ndarray:
    """Resize keeping aspect ratio, pad to a square, return RGB uint8 array."""
    w, h = img.size
    scale = size / max(w, h)
    resized = img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    canvas.paste(resized, ((size - resized.size[0]) // 2, (size - resized.size[1]) // 2))
    return np.asarray(canvas)
