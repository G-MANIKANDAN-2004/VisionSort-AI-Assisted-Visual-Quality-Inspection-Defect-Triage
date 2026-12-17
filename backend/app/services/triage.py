"""Turns detections into a proposed verdict using per-product rules.

Confidence is NOT severity: thresholds and critical labels are configured per product.
PASS only means "no supported defect found above the threshold".
"""


def decide(detections, threshold: float, fail_count: int, critical_labels: set[str]) -> str:
    counted = [d for d in detections if d.confidence >= threshold]
    if any(d.label.lower() in critical_labels for d in counted):
        return "FAIL"
    if len(counted) >= fail_count:
        return "FAIL"
    if counted or detections:  # uncertain or minor findings go to a human
        return "NEEDS_REVIEW"
    return "PASS"


def severity(det, critical_labels: set[str], threshold: float = 0.6) -> str:
    label = (getattr(det, "label", "") or "").strip().lower()
    conf = float(getattr(det, "confidence", 0.0) or 0.0)
    area = float(getattr(det, "w", 0.0) or 0.0) * float(getattr(det, "h", 0.0) or 0.0)
    if label in critical_labels or (conf >= max(0.75, threshold) and area >= 0.04):
        return "High"
    if conf >= threshold:
        return "Medium"
    return "Low"


def suitability(verdict: str, product_name: str, detections: list, simulated: bool) -> str:
    item = product_name or "This product"
    if verdict == "FAIL":
        labels = ", ".join(sorted({d.label for d in detections})) or "defects"
        return f"Not suitable for intended purpose — {labels} detected; reject or rework before approval."
    if verdict == "PASS":
        return f"{item} appears suitable for intended purpose; no visible defects exceeded inspection rules."
    if simulated:
        return f"Uncertain — automated defect weights unavailable for {item}; perform manual inspection."
    return f"Uncertain — minor or unverified findings on {item}; human review required before approval."
