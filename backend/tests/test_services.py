import io, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from PIL import Image
from app.services import triage, preprocess, detector
from app.services.detector import Detection


def D(label, conf):
    return Detection(label, conf, 0.1, 0.1, 0.1, 0.1)


def test_triage_pass_review_fail():
    assert triage.decide([], 0.6, 2, set()) == "PASS"
    assert triage.decide([D("Scratch", 0.9)], 0.6, 2, set()) == "NEEDS_REVIEW"
    assert triage.decide([D("Scratch", 0.9), D("Dent", 0.8)], 0.6, 2, set()) == "FAIL"
    assert triage.decide([D("Crack", 0.7)], 0.6, 5, {"crack"}) == "FAIL"
    assert triage.decide([D("Scratch", 0.4)], 0.6, 2, set()) == "NEEDS_REVIEW"  # below threshold, still human-checked


def test_image_validation():
    buf = io.BytesIO(); Image.new("RGB", (200, 200), "gray").save(buf, "PNG")
    assert preprocess.load_image(buf.getvalue()).size == (200, 200)
    for bad in (b"not an image",):
        try:
            preprocess.load_image(bad); assert False
        except preprocess.ImageError:
            pass
    tiny = io.BytesIO(); Image.new("RGB", (10, 10)).save(tiny, "PNG")
    try:
        preprocess.load_image(tiny.getvalue()); assert False
    except preprocess.ImageError:
        pass


def test_quality_and_model_input():
    img = Image.new("RGB", (300, 200), (120, 120, 120))
    q = preprocess.quality_report(img)
    assert q["width"] == 300 and q["sharpness"] == 0
    assert preprocess.prepare_for_model(img).shape == (640, 640, 3)


def test_simulated_detector_is_deterministic():
    img = Image.new("RGB", (200, 200), (10, 200, 30))
    a, ver, sim = detector.detect(img, "No such category", ["Scratch", "Dent"])
    b, _, _ = detector.detect(img, "No such category", ["Scratch", "Dent"])
    assert sim and ver == "unavailable:no-trained-weights" and a == b
