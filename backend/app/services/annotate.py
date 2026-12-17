from PIL import Image, ImageDraw


def draw(img: Image.Image, detections, threshold: float) -> Image.Image:
    out = img.copy()
    d = ImageDraw.Draw(out)
    W, H = out.size
    for det in detections:
        color = (229, 72, 77) if det.confidence >= threshold else (242, 168, 29)
        x1, y1 = det.x * W, det.y * H
        x2, y2 = x1 + det.w * W, y1 + det.h * H
        d.rectangle([x1, y1, x2, y2], outline=color, width=max(2, W // 250))
        tag = f"{det.label} {det.confidence:.2f}"
        d.rectangle([x1, max(0, y1 - 16), x1 + 7 * len(tag), y1], fill=color)
        d.text((x1 + 3, max(0, y1 - 14)), tag, fill=(255, 255, 255))
    return out
