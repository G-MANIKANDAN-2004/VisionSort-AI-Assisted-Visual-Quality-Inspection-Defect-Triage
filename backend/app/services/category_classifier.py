"""Product identification and category classification service.

Supports:
1. Trained Ultralytics classification weights (`models/category-classifier.pt`).
2. Gemini Vision API (`GEMINI_API_KEY` in `.env`) for zero-shot identification
   of arbitrary uploaded products, material, characteristics, and defects.
3. Local OpenCLIP (`ViT-B-32`) zero-shot vision-language identification across
   common products, industrial components, categories, and materials.
4. Optional `torchvision` MobileNetV3 ImageNet classifier if OpenCLIP is unavailable.
5. Honest visual-characteristic summary (never fabricating an object name) when
   no trained classifier or vision API key is available.
"""
import base64
import gc
import io
import json
import logging
import os
import re
import numpy as np
from PIL import Image
from ..config import (
    ENABLE_LOCAL_CLIP,
    ENABLE_TORCHVISION_FALLBACK,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LOW_MEMORY_MODE,
    MODELS_DIR,
)

logger = logging.getLogger("visionsort.classifier")
_BOOT_GEMINI = (GEMINI_API_KEY, GEMINI_MODEL)
_last_gemini_error = ""

CLASSIFIER_PATH = MODELS_DIR / "category-classifier.pt"
CONFIDENCE_THRESHOLD = 0.75

try:
    from ultralytics import YOLO
except ImportError:  # weights and runtime are optional for development
    YOLO = None

_model = None
_tv_model = None
_tv_weights = None
_clip_bundle = None
_clip_load_failed = False

CATEGORY_ALIASES = [
    (("steel", "metal", "gear", "aluminum", "aluminium", "iron", "wrench", "spanner", "bolt", "bracket", "bearing"), "steel-metal", "Steel & Metal"),
    (("agriculture", "cultivator", "farming", "plant", "leaf", "crop", "seed", "tractor", "apple", "banana", "orange", "fruit", "produce"), "agriculture", "Agriculture & Greenery"),
    (("electronics", "electronic", "laptop", "computer", "mobile", "phone", "pcb", "circuit", "gadget", "keyboard", "monitor", "motherboard", "ram", "charger", "headphone", "mouse"), "electronics", "Electronics"),
    (("accessor", "watch", "bag", "purse", "wallet", "belt", "shoe", "slipper", "footwear", "backpack", "glasses"), "personal-accessories", "Personal Accessories"),
    (("bottle", "water bottle", "flask", "tumbler", "thermos", "beverage can", "mug"), "water-bottles", "Water Bottles"),
    (("screwdriver", "blade", "repair tool", "equipment", "maintenance", "tool", "hammer", "pliers", "drill", "spanner", "wrench", "caliper"), "tools-equipment", "Tools and Equipment"),
    (("plastic", "polymer", "container", "cap", "crate"), "plastic", "Plastic"),
    (("textile", "fabric", "cloth", "denim", "shirt", "garment"), "textiles", "Textiles"),
    (("wood", "timber", "paper", "cardboard", "carton", "ceramic", "glass", "rubber"), "other-materials", "Other Materials"),
]
PRODUCT_TYPES = (
    "laptop", "phone", "watch", "bottle", "screwdriver", "spanner", "wrench",
    "cultivator", "gear", "pcb", "seed", "leaf", "stem", "fabric", "sheet", "cap", "bag", "shoe",
)

# Catalog of zero-shot product prompts: (Display Name, Product Type, Category Key, Category Name, Prompt Text)
CLIP_PRODUCT_CATALOG = [
    ("Copper Water Bottle", "Water Bottle", "water-bottles", "Water Bottles", "a copper metal water bottle or copper flask"),
    ("Stainless Steel Water Bottle", "Water Bottle", "water-bottles", "Water Bottles", "a stainless steel or silver metal insulated water bottle"),
    ("Plastic Water Bottle", "Water Bottle", "water-bottles", "Water Bottles", "a clear or translucent plastic drinking water bottle"),
    ("Glass Bottle", "Bottle", "water-bottles", "Water Bottles", "a glass bottle"),
    ("Insulated Thermos Flask", "Thermos Flask", "water-bottles", "Water Bottles", "an insulated thermos vacuum flask"),
    ("Bottle Cap", "Cap / Closure", "plastic", "Plastic", "a close-up of a single plastic or metal bottle cap"),
    ("Aluminium Beverage Can", "Beverage Can", "water-bottles", "Water Bottles", "a metal aluminium beverage or soda can"),
    ("Ceramic Mug", "Drinkware", "other-materials", "Other Materials", "a ceramic coffee mug or cup"),
    ("Metal Spur Gear", "Mechanical Gear", "steel-metal", "Steel & Metal", "a machined steel or metal toothed gear cog"),
    ("Metal Bracket / Plate", "Metal Component", "steel-metal", "Steel & Metal", "a machined metal bracket, flange, or steel automotive part"),
    ("Metal Shaft / Rod", "Metal Rod", "steel-metal", "Steel & Metal", "a cylindrical steel bar, iron rod, or machined metal shaft"),
    ("Steel Ball Bearing", "Bearing", "steel-metal", "Steel & Metal", "a steel ball bearing or roller bearing"),
    ("Bolt and Nut Fastener", "Fastener", "steel-metal", "Steel & Metal", "a metal bolt, screw, or threaded nut fastener"),
    ("Metal Pipe / Tube", "Metal Pipe", "steel-metal", "Steel & Metal", "a cylindrical metal pipe or steel tube fitting"),
    ("Metal Valve / Fitting", "Valve", "steel-metal", "Steel & Metal", "a brass or steel industrial pipe valve"),
    ("Copper Coil / Sheet", "Copper Part", "steel-metal", "Steel & Metal", "copper wire coil, copper pipe, or brushed copper metal plate"),
    ("Aluminium Extrusion / Sheet", "Aluminium Part", "steel-metal", "Steel & Metal", "brushed silver aluminium sheet, heatsink, or extrusion bar"),
    ("Open-Ended Spanner / Wrench", "Spanner / Wrench", "tools-equipment", "Tools and Equipment", "a chrome steel double open-ended spanner or wrench tool with U-shaped jaws"),
    ("Socket Wrench / Ratchet", "Wrench", "tools-equipment", "Tools and Equipment", "a metal socket wrench, ratchet handle, or box spanner tool"),
    ("Adjustable Wrench", "Wrench", "tools-equipment", "Tools and Equipment", "an adjustable crescent spanner wrench hand tool"),
    ("Allen / Hex Key", "Hand Tool", "tools-equipment", "Tools and Equipment", "an L-shaped metal Allen key or hex wrench"),
    ("Screwdriver", "Hand Tool", "tools-equipment", "Tools and Equipment", "a screwdriver hand tool with handle and metal shaft"),
    ("Pliers", "Hand Tool", "tools-equipment", "Tools and Equipment", "metal pliers or wire cutter hand tool"),
    ("Hammer", "Hand Tool", "tools-equipment", "Tools and Equipment", "a hammer hand tool"),
    ("Utility Knife / Blade", "Cutting Tool", "tools-equipment", "Tools and Equipment", "a utility knife or metal cutting blade"),
    ("Power Drill", "Power Tool", "tools-equipment", "Tools and Equipment", "a cordless electric power drill"),
    ("Vernier Calipers", "Measuring Tool", "tools-equipment", "Tools and Equipment", "steel vernier or digital measuring calipers"),
    ("Padlock", "Lock", "tools-equipment", "Tools and Equipment", "a metal security padlock"),
    ("Agricultural Cultivator / Tractor Tine", "Tractor Tool", "agriculture", "Agriculture & Greenery", "a heavy-duty agricultural tractor cultivator tine or plough machine attachment"),
    ("Agricultural Hand Trowel / Sickle", "Farming Tool", "agriculture", "Agriculture & Greenery", "a gardening hand trowel with wooden handle and wide pointed scoop or curved sickle"),
    ("Tractor / Farm Machine Part", "Agricultural Machinery", "agriculture", "Agriculture & Greenery", "a farm tractor component or heavy agricultural machine attachment"),
    ("Printed Circuit Board (PCB)", "Circuit Board", "electronics", "Electronics", "a green or dark printed circuit board (PCB) with soldered electronic components"),
    ("Computer Motherboard", "Motherboard", "electronics", "Electronics", "a computer or laptop motherboard circuit board"),
    ("Microchip / Processor", "Integrated Circuit", "electronics", "Electronics", "an electronic silicon microchip or processor IC"),
    ("Laptop Computer", "Laptop", "electronics", "Electronics", "a laptop notebook computer"),
    ("Smartphone", "Mobile Phone", "electronics", "Electronics", "a smartphone touchscreen mobile phone"),
    ("Computer Mouse", "Peripheral", "electronics", "Electronics", "a computer mouse"),
    ("Computer Keyboard", "Peripheral", "electronics", "Electronics", "a computer keyboard"),
    ("Laptop Charger / Power Adapter", "Power Adapter", "electronics", "Electronics", "a black power adapter brick or laptop charger"),
    ("USB Cable / Wire", "Cable", "electronics", "Electronics", "a USB charging cable or electrical wire"),
    ("Headphones / Earbuds", "Audio Device", "electronics", "Electronics", "headphones or wireless earbuds"),
    ("Cooling Fan", "Hardware Component", "electronics", "Electronics", "an electronic cooling fan"),
    ("Battery Pack", "Battery", "electronics", "Electronics", "a rechargeable lithium battery pack or battery cell"),
    ("Wristwatch", "Watch", "personal-accessories", "Personal Accessories", "a wristwatch or smartwatch"),
    ("Leather Wallet / Purse", "Wallet", "personal-accessories", "Personal Accessories", "a leather wallet, cardholder, or purse"),
    ("Backpack / Handbag", "Bag", "personal-accessories", "Personal Accessories", "a backpack, handbag, or travel bag"),
    ("Leather Belt", "Belt", "personal-accessories", "Personal Accessories", "a long coiled leather belt strap"),
    ("Metal Belt Buckle / Clasp", "Buckle / Clasp", "personal-accessories", "Personal Accessories", "a rectangular brushed metal belt buckle clasp with clamp teeth"),
    ("Running Shoe / Sneaker", "Footwear", "personal-accessories", "Personal Accessories", "a sneaker, running shoe, or leather shoe"),
    ("Sandal / Slipper", "Footwear", "personal-accessories", "Personal Accessories", "a sandal or slipper footwear"),
    ("Eyeglasses / Sunglasses", "Eyewear", "personal-accessories", "Personal Accessories", "eyeglasses or sunglasses"),
    ("Green Plant Leaf", "Leaf / Foliage", "agriculture", "Agriculture & Greenery", "a green plant leaf or botanical foliage"),
    ("Potted Plant / Sapling", "Plant", "agriculture", "Agriculture & Greenery", "a green potted plant, herb, or seedling"),
    ("Crop Stem / Grass", "Agriculture Sample", "agriculture", "Agriculture & Greenery", "plant stems, grass blades, or agricultural crops"),
    ("Apple Fruit", "Fruit", "agriculture", "Agriculture & Greenery", "a fresh red or green apple fruit"),
    ("Banana Fruit", "Fruit", "agriculture", "Agriculture & Greenery", "a yellow banana fruit"),
    ("Orange Citrus Fruit", "Fruit", "agriculture", "Agriculture & Greenery", "an orange citrus fruit"),
    ("Mango Fruit", "Fruit", "agriculture", "Agriculture & Greenery", "a mango fruit"),
    ("Lemon Fruit", "Fruit", "agriculture", "Agriculture & Greenery", "a yellow lemon fruit"),
    ("Tomato", "Produce", "agriculture", "Agriculture & Greenery", "a ripe red tomato"),
    ("Plastic Storage Container", "Plastic Container", "plastic", "Plastic", "a molded plastic box, jar, or storage container"),
    ("Plastic Spray Bottle", "Spray Bottle", "plastic", "Plastic", "a plastic trigger spray bottle"),
    ("Plastic Bag / Packaging", "Packaging", "plastic", "Plastic", "a plastic pouch, wrapper, or packaging bag"),
    ("Plastic Chair / Armchair", "Plastic Furniture", "plastic", "Plastic", "a molded plastic armchair, patio chair, or monobloc plastic chair"),
    ("Plastic Stool", "Plastic Furniture", "plastic", "Plastic", "a molded plastic step stool or seat"),
    ("Plastic Bucket / Pail", "Plastic Container", "plastic", "Plastic", "a plastic bucket or pail with handle"),
    ("Plastic Drum / Water Barrel", "Storage Barrel", "plastic", "Plastic", "a large cylindrical plastic water drum or industrial barrel"),
    ("Plastic Crate / Basket", "Plastic Crate", "plastic", "Plastic", "a perforated molded plastic crate or basket"),
    ("Wooden Chair", "Furniture", "other-materials", "Other Materials", "a handcrafted wooden chair made of solid timber slats"),
    ("Office / Folding Chair", "Furniture", "other-materials", "Other Materials", "an office swivel chair or metal folding chair"),
    ("Table / Desk", "Furniture", "other-materials", "Other Materials", "a wooden or metal table or desk"),
    ("Ceiling / Pedestal Fan", "Appliance", "electronics", "Electronics", "an electric ceiling fan, table fan, or pedestal fan"),
    ("Electric Motor / Water Pump", "Machinery", "steel-metal", "Steel & Metal", "an electric induction motor or cast-iron water pump"),
    ("Electrical Switch / Socket Board", "Electrical Hardware", "electronics", "Electronics", "a wall electrical switchboard, socket outlet, or circuit breaker"),
    ("LED Bulb / Light Fixture", "Lighting", "electronics", "Electronics", "an LED light bulb or lamp fixture"),
    ("Automotive Tire / Wheel", "Vehicle Part", "other-materials", "Other Materials", "a rubber automotive tire, wheel rim, or motorcycle wheel"),
    ("Safety Helmet", "Safety Gear", "personal-accessories", "Personal Accessories", "a motorcycle helmet or industrial safety hard hat"),
    ("Stainless Steel Pot / Vessel", "Cookware / Vessel", "steel-metal", "Steel & Metal", "a stainless steel cooking pot, pan, or kitchen vessel"),
    ("Ceramic Plate / Bowl", "Ceramicware", "other-materials", "Other Materials", "a glazed ceramic dinner plate or bowl"),
    ("Woven Fabric / Textile", "Textile Swatch", "textiles", "Textiles", "a close-up of woven cloth, denim, or textile fabric"),
    ("Garment / Shirt", "Apparel", "textiles", "Textiles", "a folded cotton shirt or clothing garment"),
    ("Corrugated Cardboard Box", "Cardboard Packaging", "other-materials", "Other Materials", "a brown corrugated cardboard shipping box or carton"),
    ("Paper Sheet / Notebook", "Paper Product", "other-materials", "Other Materials", "white or kraft paper sheets, book, or notebook"),
    ("Wooden Plank / Timber", "Wood Material", "other-materials", "Other Materials", "a piece of natural wood plank, timber board, or wooden block"),
    ("Glass Jar / Container", "Glassware", "other-materials", "Other Materials", "a transparent glass jar or glass container"),
    ("Rubber Gasket / Seal", "Rubber Part", "other-materials", "Other Materials", "a black rubber gasket, o-ring, or seal"),
]

USAGE_BY_TYPE = {
    "Spanner / Wrench": "Tightening and loosening hexagonal nuts, bolts, and mechanical fasteners.",
    "Wrench": "Applying torque to turn nuts, bolts, and threaded pipe or machinery fittings.",
    "Hand Tool": "Manual workshop, repair, assembly, or maintenance operations.",
    "Cutting Tool": "Precision cutting, trimming, or scoring of industrial or packaging materials.",
    "Power Tool": "Powered drilling, fastening, or heavy workshop assembly.",
    "Measuring Tool": "Measuring outer/inner dimensions, thickness, or mechanical tolerances.",
    "Lock": "Securing equipment cabinets, gates, or storage containers.",
    "Tractor Tool": "Soil preparation, tilling, ploughing, or mounted tractor cultivation work.",
    "Farming Tool": "Manual soil cultivation, harvesting, weeding, or crop maintenance.",
    "Agricultural Machinery": "Mechanical power transmission or field attachment for farming operations.",
    "Water Bottle": "Storing and carrying drinking water or beverages safely.",
    "Thermos Flask": "Maintaining hot or cold temperature of stored liquids.",
    "Beverage Can": "Sealed single-use beverage packaging container.",
    "Cap / Closure": "Sealing bottle necks to prevent spills, leaks, or contamination.",
    "Drinkware": "Holding hot or cold beverages.",
    "Mechanical Gear": "Transmitting torque and rotational speed inside mechanical drivetrains.",
    "Metal Component": "Structural mounting, load support, or precision mechanical assembly.",
    "Metal Rod": "Structural axle, shaft, reinforcement, or machining feedstock.",
    "Bearing": "Supporting rotating shafts while minimizing radial or axial friction.",
    "Fastener": "Joining and securing structural or mechanical assemblies.",
    "Metal Pipe": "Conveying fluids, gases, or structural framing.",
    "Valve": "Controlling, regulating, or shutting off fluid flow in piping systems.",
    "Copper Part": "Electrical conduction, heat transfer, or corrosion-resistant piping/fabrication.",
    "Aluminium Part": "Lightweight structural framing, thermal dissipation, or corrosion-resistant housing.",
    "Circuit Board": "Mechanically supporting and electrically routing soldered electronic components.",
    "Motherboard": "Central circuit hub interconnecting CPU, memory, storage, and power rails.",
    "Integrated Circuit": "Processing digital/analog signals inside electronic hardware.",
    "Laptop": "Portable computing, software engineering, and workstation operations.",
    "Mobile Phone": "Mobile telecommunications, imaging, and handheld computing.",
    "Peripheral": "Human input interface for desktop or workstation systems.",
    "Power Adapter": "Converting AC mains electricity into regulated DC device power.",
    "Cable": "Transmitting DC power or data signals between electronic devices.",
    "Audio Device": "Personal audio playback and voice communication.",
    "Hardware Component": "Active thermal cooling or airflow management inside enclosures.",
    "Battery": "Portable electrical energy storage and discharge.",
    "Watch": "Timekeeping and wearable wrist utility.",
    "Wallet": "Carrying cards, currency, and personal identification.",
    "Bag": "Transporting personal gear, tools, or electronics.",
    "Belt": "Securing apparel waistlines.",
    "Buckle / Clasp": "Fastening and adjusting waist belts, straps, or webbing hardware securely.",
    "Footwear": "Foot protection, traction, and daily/workplace walking support.",
    "Eyewear": "Vision correction or eye protection against glare/debris.",
    "Leaf / Foliage": "Botanical plant health, chlorosis, spot, or pest inspection.",
    "Plant": "Agricultural cultivation, botanical growth, or foliage inspection.",
    "Agriculture Sample": "Crop growth monitoring and stem/leaf quality evaluation.",
    "Fruit": "Agricultural harvest produce grading for ripeness, bruising, or blemishes.",
    "Produce": "Fresh produce quality and surface-defect screening.",
    "Plastic Container": "Reusable containment, storage, or product packaging.",
    "Plastic Furniture": "Seating furniture molded from durable polypropylene/HDPE resin for indoor or outdoor use.",
    "Storage Barrel": "Bulk liquid or dry material storage and industrial drum containment.",
    "Plastic Crate": "Stackable storage, produce transport, or warehouse organization.",
    "Furniture": "Indoor or outdoor seating, workspace support, or structural furniture.",
    "Appliance": "Air circulation, ventilation, or domestic/commercial electrical operation.",
    "Machinery": "Electrical-to-mechanical power conversion or fluid pumping.",
    "Electrical Hardware": "Switching, routing, or protecting AC electrical circuits safely.",
    "Lighting": "Artificial illumination for indoor, industrial, or exterior spaces.",
    "Vehicle Part": "Traction, rolling support, or drivetrain assembly for vehicles.",
    "Safety Gear": "Impact protection for head safety in industrial or riding environments.",
    "Cookware / Vessel": "Food preparation, heating, or corrosion-resistant vessel storage.",
    "Ceramicware": "Food serving, thermal holding, or domestic tableware.",
    "Spray Bottle": "Dispensing liquid cleaners, agricultural sprays, or solutions.",
    "Packaging": "Protective product wrapping or outer shipping containment.",
    "Textile Swatch": "Fabric weave, dye consistency, stain, and tear inspection.",
    "Apparel": "Wearable garment manufacturing quality verification.",
    "Cardboard Packaging": "Shipping, cushioning, and protective logistics packaging.",
    "Paper Product": "Printing, documentation, or lightweight paper packaging.",
    "Wood Material": "Carpentry, structural framing, crating, or surface finish inspection.",
    "Glassware": "Transparent chemical-resistant storage or bottling.",
    "Rubber Part": "Vibration damping or fluid-tight sealing between mechanical faces.",
}

CLIP_CATEGORY_PROMPTS = [
    ("steel-metal", "Steel & Metal", "machined metal hardware, steel parts, gears, fasteners, or metallic objects"),
    ("water-bottles", "Water Bottles", "a reusable water bottle, flask, tumbler, or beverage container"),
    ("tools-equipment", "Tools and Equipment", "hand tools or workshop equipment like a spanner, wrench, screwdriver, or pliers"),
    ("electronics", "Electronics", "electronic devices, circuit boards, PCBs, laptops, phones, or chargers"),
    ("personal-accessories", "Personal Accessories", "personal accessories like a watch, wallet, bag, belt, shoes, or eyewear"),
    ("agriculture", "Agriculture & Greenery", "green plant leaves, plants, grass, crops, fruits, or vegetables"),
    ("plastic", "Plastic", "molded plastic items, plastic containers, bottle caps, or polymer parts"),
    ("textiles", "Textiles", "woven fabric, denim, cloth, yarn, or clothing textiles"),
    ("other-materials", "Other Materials", "paper, cardboard boxes, wood planks, glass jars, ceramic mugs, or rubber items"),
]

CLIP_MATERIAL_PROMPTS = [
    ("Copper", "made of reddish-orange copper metal"),
    ("Stainless Steel", "made of polished or brushed silver stainless steel metal"),
    ("Iron / Carbon Steel", "made of dark grey cast iron or machined steel metal"),
    ("Aluminium", "made of lightweight matte silver aluminium metal"),
    ("Brass / Gold-Toned Metal", "made of yellow brass or gold-toned metal"),
    ("Plastic / Polymer", "made of molded plastic or synthetic polymer"),
    ("Fiberglass & Electronic Silicon (PCB)", "an electronic printed circuit board made of fiberglass resin, copper traces, and silicon chips"),
    ("Glass", "made of clear or tinted glass"),
    ("Wood / Timber", "made of natural wood or timber grain"),
    ("Woven Fabric / Textile", "made of woven cotton, denim, or textile cloth fibers"),
    ("Paper / Cardboard", "made of paper or corrugated cardboard"),
    ("Organic Plant / Fruit Matter", "natural green leaves, plant stems, or fresh fruit"),
    ("Leather", "covered in stitched soft leather hide or shoe upper material"),
    ("Ceramic / Porcelain", "made of glazed ceramic or porcelain"),
    ("Rubber / Silicone", "made of matte black or flexible rubber or silicone"),
]


def _match_category(text: str):
    normalized = (text or "").lower().replace("_", " ").replace("-", " ")
    return next(
        ((key, label) for aliases, key, label in CATEGORY_ALIASES if any(alias in normalized for alias in aliases)),
        None,
    )


def _visual_characteristics(image: Image.Image) -> str:
    """Measure real visual properties (aspect ratio, brightness, saturation, edge density)."""
    w, h = image.size
    small = image.resize((96, 96))
    arr = np.asarray(small, dtype=np.float32)
    gray = arr.mean(axis=2)
    bright = float(gray.mean())
    sat = float((arr.max(axis=2) - arr.min(axis=2)).mean())
    gx = np.abs(np.diff(gray, axis=1)).mean()
    gy = np.abs(np.diff(gray, axis=0)).mean()
    edge = float((gx + gy) / 2.0)
    tone = "bright" if bright > 170 else "dark" if bright < 85 else "balanced-tone"
    chroma = "colorful" if sat > 45 else "neutral/metallic-toned"
    texture = "high-detail textured" if edge > 18 else "smooth-surfaced"
    return f"{w}x{h}px, {tone}, {chroma}, {texture}"


def _shape_and_structure(image: Image.Image) -> str:
    """Measure primary object contour aspect ratio, compactness, and structure using OpenCV."""
    try:
        import cv2
        small = image.convert("RGB")
        small.thumbnail((320, 320))
        rgb = np.asarray(small)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blurred, 40, 130)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return "Uniform surface; no distinct silhouette contour detected"
        largest = max(contours, key=cv2.contourArea)
        area = float(cv2.contourArea(largest))
        total_area = float(gray.shape[0] * gray.shape[1])
        if area < total_area * 0.02:
            return "Fine surface texture or multi-part detail across frame"
        _, _, bw, bh = cv2.boundingRect(largest)
        perim = float(cv2.arcLength(largest, True)) or 1.0
        circularity = (4.0 * np.pi * area) / (perim * perim)
        ratio = max(bw, bh) / max(1.0, min(bw, bh))
        fill_pct = round(area / total_area * 100, 1)
        if ratio >= 2.2:
            form = "Elongated tool/shaft profile" if bw >= bh else "Tall slender vertical profile"
        elif circularity >= 0.68:
            form = "Rounded / circular radial geometry"
        elif ratio >= 1.35:
            form = "Rectangular or tapered structural form"
        else:
            form = "Compact balanced geometric form"
        return f"{form} (aspect ~{ratio:.1f}:1, frame coverage ~{fill_pct}%)"
    except Exception:
        w, h = image.size
        ratio = max(w, h) / max(1, min(w, h))
        return f"Aspect ratio ~{ratio:.1f}:1 ({w}x{h}px)"


def _encode_jpeg_b64(image: Image.Image) -> str:
    thumb = image.copy()
    buf = io.BytesIO()
    try:
        thumb.thumbnail((1024, 1024))
        thumb.convert("RGB").save(buf, format="JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    finally:
        thumb.close()
        buf.close()


def _effective_gemini_config() -> tuple[str, str]:
    if (GEMINI_API_KEY, GEMINI_MODEL) != _BOOT_GEMINI:
        key = (GEMINI_API_KEY or "").strip().strip('"').strip("'")
        model = (GEMINI_MODEL or "gemini-2.5-flash").strip().strip('"').strip("'") or "gemini-2.5-flash"
        return key, model
    key = (os.getenv("GEMINI_API_KEY") or GEMINI_API_KEY or "").strip().strip('"').strip("'")
    model = (os.getenv("GEMINI_MODEL") or GEMINI_MODEL or "gemini-2.5-flash").strip().strip('"').strip("'") or "gemini-2.5-flash"
    return key, model


def _parse_gemini_json(text: str) -> dict:
    cleaned = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, flags=re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)


def analyze_with_gemini(image: Image.Image) -> dict | None:
    """Zero-shot product identification and visible defect analysis via Gemini Vision API."""
    global _last_gemini_error
    gemini_key, gemini_model = _effective_gemini_config()
    if not gemini_key:
        return None
    import httpx

    prompt = (
        "You are an industrial visual quality inspection AI. Analyze this single uploaded product image.\n"
        "Identify the actual object in the photo independently and return ONLY valid JSON with keys:\n"
        '{"product_name": string, "product_type": string, '
        '"category": one of ["Steel & Metal","Electronics","Personal Accessories","Water Bottles","Tools and Equipment","Agriculture & Greenery","Plastic","Textiles","Other Materials"], '
        '"material": string, "shape_structure": string, "characteristics": string, "usage": string, "confidence": float 0..1, '
        '"condition": one of ["GOOD","DEFECTIVE","UNCERTAIN"], '
        '"defects": [{"label": string, "confidence": float 0..1, "x": float 0..1, "y": float 0..1, "w": float 0..1, "h": float 0..1}]}.\n'
        "Rules: For metals, note visual estimate uncertainty (cannot prove exact alloy without lab test). "
        "Only report defects that are clearly visible in this image. If intact, set condition='GOOD' and defects=[]. "
        "If the image is blurry, obstructed, or ambiguous, set condition='UNCERTAIN'."
    )
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": _encode_jpeg_b64(image)}},
            ]
        }],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers={"x-goog-api-key": gemini_key}, json=payload)
            resp.raise_for_status()
            data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = _parse_gemini_json(text)
        _last_gemini_error = ""
        cat_label = str(parsed.get("category") or "Other Materials").strip()
        matched = _match_category(f"{cat_label} {parsed.get('product_name', '')} {parsed.get('product_type', '')}")
        cat_key, resolved_cat = matched if matched else ("other-materials", cat_label)
        prod_type = str(parsed.get("product_type") or "").strip()
        return {
            "category_key": cat_key,
            "category": resolved_cat,
            "product_name": str(parsed.get("product_name") or "").strip(),
            "product_type": prod_type,
            "material": str(parsed.get("material") or "").strip(),
            "shape_structure": str(parsed.get("shape_structure") or _shape_and_structure(image)).strip(),
            "characteristics": str(parsed.get("characteristics") or "").strip(),
            "usage": str(parsed.get("usage") or USAGE_BY_TYPE.get(prod_type, "")).strip(),
            "view_consistency": "single_view",
            "confidence": round(float(parsed.get("confidence") or 0.85), 4),
            "condition": str(parsed.get("condition") or "UNCERTAIN").upper(),
            "defects": parsed.get("defects") if isinstance(parsed.get("defects"), list) else [],
            "status": "classified",
            "provider": f"gemini:{gemini_model}",
            "message": "",
        }
    except Exception as exc:
        _last_gemini_error = str(exc)[:240]
        logger.warning("Gemini single-view vision call failed: %s", _last_gemini_error)
        return None


def _get_clip_bundle():
    """Load OpenCLIP ViT-B-32 once (skipped automatically on low-memory containers <= 1024 MB)."""
    global _clip_bundle, _clip_load_failed
    if not ENABLE_LOCAL_CLIP:
        logger.warning(
            "OpenCLIP disabled: LOW_MEMORY_MODE=%s, ENABLE_LOCAL_CLIP=%s",
            LOW_MEMORY_MODE,
            ENABLE_LOCAL_CLIP,
        )
        return None
    if _clip_bundle is not None:
        return _clip_bundle
    if _clip_load_failed:
        return None
    try:
        import open_clip
        import torch
    except ImportError:
        return None

    try:
        import hashlib
        import os
        from pathlib import Path
        try:
            torch.set_num_threads(1)
            torch.set_num_interop_threads(1)
        except RuntimeError:
            pass
        hf_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--timm--vit_base_patch32_clip_224.openai" / "snapshots"
        if hf_cache.is_dir() and any(hf_cache.iterdir()):
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        model, _, preprocess = open_clip.create_model_and_transforms("ViT-B-32-quickgelu", pretrained="openai")
        model.eval()
        tokenizer = open_clip.get_tokenizer("ViT-B-32-quickgelu")

        vocab_sig = hashlib.sha256(
            json.dumps([CLIP_PRODUCT_CATALOG, CLIP_CATEGORY_PROMPTS, CLIP_MATERIAL_PROMPTS], sort_keys=True).encode()
        ).hexdigest()[:16]
        cache_path = MODELS_DIR / "clip_vocab_cache.pt"
        cached = None
        for candidate in (cache_path, MODELS_DIR.parent / "models" / "clip_vocab_cache.pt"):
            if candidate.is_file():
                try:
                    loaded = torch.load(candidate, map_location="cpu", weights_only=True)
                    if isinstance(loaded, dict) and loaded.get("sig") == vocab_sig:
                        cached = loaded
                        break
                except Exception:
                    cached = None

        if cached is not None:
            product_feats = cached["product_feats"]
            category_feats = cached["category_feats"]
            material_feats = cached["material_feats"]
        else:
            def encode_prompts(phrases: list[str], templates: tuple[str, ...]):
                all_prompts = [tpl.format(p) for p in phrases for tpl in templates]
                chunks = []
                with torch.no_grad():
                    for start in range(0, len(all_prompts), 32):
                        tokens = tokenizer(all_prompts[start:start + 32])
                        feat = model.encode_text(tokens)
                        feat = feat / feat.norm(dim=-1, keepdim=True)
                        chunks.append(feat.cpu())
                stacked = torch.cat(chunks, dim=0).view(len(phrases), len(templates), -1).mean(dim=1)
                return stacked / stacked.norm(dim=-1, keepdim=True)

            product_feats = encode_prompts(
                [item[4] for item in CLIP_PRODUCT_CATALOG],
                ("a photo of {}", "a close-up photograph of {}"),
            )
            category_feats = encode_prompts(
                [item[2] for item in CLIP_CATEGORY_PROMPTS],
                ("an image showing {}", "a photograph of {}"),
            )
            material_feats = encode_prompts(
                [item[1] for item in CLIP_MATERIAL_PROMPTS],
                ("an object surface {}", "close-up material texture {}"),
            )
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                torch.save({
                    "sig": vocab_sig,
                    "product_feats": product_feats,
                    "category_feats": category_feats,
                    "material_feats": material_feats,
                }, cache_path)
            except Exception:
                pass
        _clip_bundle = {
            "torch": torch,
            "model": model,
            "preprocess": preprocess,
            "product_feats": product_feats,
            "category_feats": category_feats,
            "material_feats": material_feats,
        }
        return _clip_bundle
    except Exception:
        logger.exception(
            "OpenCLIP initialization failed (MODELS_DIR=%s, LOW_MEMORY_MODE=%s, ENABLE_LOCAL_CLIP=%s)",
            MODELS_DIR,
            LOW_MEMORY_MODE,
            ENABLE_LOCAL_CLIP,
        )
        _clip_load_failed = True
        return None


def _classify_with_clip(views: list[tuple[str, Image.Image]]) -> dict | None:
    """Zero-shot joint multi-view identification of product, category, material, shape, and usage via OpenCLIP."""
    bundle = _get_clip_bundle()
    if bundle is None or not views:
        return None
    torch = bundle["torch"]
    model = bundle["model"]
    preprocess = bundle["preprocess"]

    per_view_feats = []
    with torch.no_grad():
        for _, img in views[:8]:
            thumb = img.copy()
            thumb.thumbnail((512, 512))
            tensor = preprocess(thumb.convert("RGB")).unsqueeze(0)
            thumb.close()
            feat = model.encode_image(tensor)
            feat = feat / feat.norm(dim=-1, keepdim=True)
            per_view_feats.append(feat.cpu())
            del tensor, feat
        img_feats = torch.cat(per_view_feats, dim=0)
        del per_view_feats
        fused = img_feats.mean(dim=0, keepdim=True)
        fused = fused / fused.norm(dim=-1, keepdim=True)

        prod_cos = (fused @ bundle["product_feats"].T).squeeze(0)
        prod_probs = torch.softmax(100.0 * prod_cos, dim=-1)
        prod_score, prod_idx = torch.max(prod_probs, dim=0)
        raw_cos = float(prod_cos[int(prod_idx)])

        per_view_idx = torch.argmax(img_feats @ bundle["product_feats"].T, dim=-1).tolist()
        min_pair_sim = float((img_feats @ img_feats.T).min()) if len(views) > 1 else 1.0

        cat_probs = torch.softmax(100.0 * (fused @ bundle["category_feats"].T).squeeze(0), dim=-1)
        cat_score, cat_idx = torch.max(cat_probs, dim=0)

        mat_probs = torch.softmax(100.0 * (fused @ bundle["material_feats"].T).squeeze(0), dim=-1)
        mat_score, mat_idx = torch.max(mat_probs, dim=0)

    prod_name, prod_type, prod_cat_key, prod_cat_name, _ = CLIP_PRODUCT_CATALOG[int(prod_idx)]
    cat_key, cat_name, _ = CLIP_CATEGORY_PROMPTS[int(cat_idx)]
    mat_name, _ = CLIP_MATERIAL_PROMPTS[int(mat_idx)]

    prod_prob = float(prod_score)
    cat_prob = float(cat_score)
    mat_prob = float(mat_score)

    is_known_metal_item = any(
        tok in prod_name.lower()
        for tok in ("metal", "steel", "copper", "aluminium", "brass", "iron", "spanner", "wrench", "gear", "bearing", "bolt", "valve", "padlock", "caliper")
    )
    if is_known_metal_item and mat_name in {"Leather", "Paper / Cardboard", "Wood / Timber", "Organic Plant / Fruit Matter"}:
        metal_indices = [
            i for i, (mname, _) in enumerate(CLIP_MATERIAL_PROMPTS)
            if any(tok in mname.lower() for tok in ("steel", "iron", "copper", "aluminium", "brass"))
        ]
        best_metal_idx = max(metal_indices, key=lambda idx: float(mat_probs[idx]))
        mat_name = CLIP_MATERIAL_PROMPTS[best_metal_idx][0]
        mat_prob = float(mat_probs[best_metal_idx])
    elif "plastic" in prod_name.lower() and mat_name in {"Wood / Timber", "Leather", "Paper / Cardboard"}:
        plastic_idx = next((i for i, (mname, _) in enumerate(CLIP_MATERIAL_PROMPTS) if "plastic" in mname.lower()), None)
        if plastic_idx is not None:
            mat_name = CLIP_MATERIAL_PROMPTS[plastic_idx][0]
            mat_prob = max(float(mat_probs[plastic_idx]), 0.65)

    # Trust the identified product's canonical category unless broad category probability is overwhelming
    resolved_key, resolved_cat = (
        (cat_key, cat_name) if cat_prob > 0.85 and cat_key != prod_cat_key else (prod_cat_key, prod_cat_name)
    )
    is_confident = raw_cos >= 0.215 or prod_prob >= 0.20

    traits = "; ".join(f"{view_name}: {_visual_characteristics(img)}" for view_name, img in views)
    shape_str = _shape_and_structure(views[0][1])
    is_metal = any(tok in mat_name.lower() for tok in ("steel", "iron", "copper", "aluminium", "brass"))
    material_label = (
        f"Appears to be {mat_name} ({round(mat_prob * 100)}% visual estimate; exact alloy requires verification)"
        if is_metal else f"{mat_name} ({round(mat_prob * 100)}% visual estimate)"
    )
    usage_str = USAGE_BY_TYPE.get(prod_type, f"General industrial or consumer use as {prod_name.lower()}.")
    if len(views) > 1:
        view_categories = {CLIP_PRODUCT_CATALOG[i][2] for i in per_view_idx}
        if len(view_categories) > 1 and min_pair_sim < 0.72:
            consistency = f"warning: Uploaded angles appear to show different objects ({round(min_pair_sim * 100)}% view similarity); confirm all views depict the same item."
        else:
            consistency = f"Consistent across {len(views)} views (similarity {round(min_pair_sim * 100)}%)."
    else:
        consistency = "Single uploaded view analyzed."

    summary_conf = round(max(prod_prob, min(0.99, max(0.0, (raw_cos - 0.15) * 4.0))), 4)

    return {
        "category_key": resolved_key if is_confident else None,
        "category": resolved_cat if is_confident else "UNKNOWN",
        "product_name": prod_name if is_confident else f"Uncertain ({prod_name}?)",
        "product_type": prod_type if is_confident else None,
        "material": mat_name if is_confident else "",
        "material_note": material_label if is_confident else "Material uncertain",
        "shape_structure": shape_str,
        "characteristics": f"{material_label}. {shape_str}. Metrics: {traits}.",
        "usage": usage_str if is_confident else "Usage depends on verified product identity.",
        "view_consistency": consistency,
        "details": f"Identified jointly from {len(views)} view(s) via local Vision-Language AI (CLIP ViT-B-32). {consistency}",
        "confidence": summary_conf,
        "status": "classified" if is_confident else "human_confirmation_required",
        "provider": "openclip:ViT-B-32",
        "view_count": len(views),
        "message": "" if is_confident else "Low visual confidence across uploaded image(s); please verify category/product manually.",
    }


def _classify_with_torchvision(image: Image.Image) -> dict | None:
    if not ENABLE_TORCHVISION_FALLBACK:
        return None
    try:
        import torch
        from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small
    except ImportError:
        return None

    try:
        torch.set_num_threads(1)
    except RuntimeError:
        pass
    global _tv_model, _tv_weights
    if _tv_model is None:
        _tv_weights = MobileNet_V3_Small_Weights.DEFAULT
        _tv_model = mobilenet_v3_small(weights=_tv_weights)
        _tv_model.eval()
    preprocess_fn = _tv_weights.transforms()
    thumb = image.copy()
    thumb.thumbnail((512, 512))
    batch = preprocess_fn(thumb.convert("RGB")).unsqueeze(0)
    thumb.close()
    with torch.no_grad():
        probs = torch.nn.functional.softmax(_tv_model(batch)[0], dim=0)
        score, idx = torch.max(probs, dim=0)
    del batch
    label = str(_tv_weights.meta["categories"][int(idx)]).strip()
    conf = float(score)
    matched = _match_category(label)
    cat_key, cat_label = matched if matched else ("other-materials", "Other Materials")
    return {
        "category_key": cat_key if conf >= 0.35 else None,
        "category": cat_label if conf >= 0.35 else "UNKNOWN",
        "product_name": label.title(),
        "product_type": label.title(),
        "material": "",
        "characteristics": _visual_characteristics(image),
        "confidence": round(conf, 4),
        "status": "classified" if conf >= 0.35 else "human_confirmation_required",
        "provider": "torchvision:mobilenet_v3_small",
        "message": "" if conf >= 0.35 else "Low visual classification confidence; confirm product details.",
    }


def classify(image: Image.Image) -> dict:
    # 1. Local trained Ultralytics classifier if present
    if YOLO is not None and CLASSIFIER_PATH.is_file():
        global _model
        if _model is None:
            _model = YOLO(str(CLASSIFIER_PATH))
        result = _model.predict(image, verbose=False)[0]
        probs = getattr(result, "probs", None)
        if probs is None:
            return {
                "category_key": None, "category": "UNKNOWN", "product_name": None,
                "product_type": None, "material": "", "characteristics": _visual_characteristics(image),
                "confidence": 0.0, "status": "invalid_classifier",
                "message": "The configured model is not a classification model.",
            }
        name = str(result.names[int(probs.top1)]).strip()
        confidence = float(probs.top1conf)
        match = _match_category(name)
        if not match or confidence < CONFIDENCE_THRESHOLD:
            return {
                "category_key": None, "category": "UNKNOWN", "product_name": name,
                "product_type": name, "material": "", "characteristics": _visual_characteristics(image),
                "confidence": round(confidence, 4), "status": "human_confirmation_required",
                "message": "Category confidence is too low or the class is unsupported.",
            }
        category_key, category = match
        product_type = next((word.title() for word in PRODUCT_TYPES if word in name.lower()), name.title())
        return {
            "category_key": category_key, "category": category,
            "product_name": name.title(), "product_type": product_type,
            "material": "", "characteristics": _visual_characteristics(image),
            "confidence": round(confidence, 4), "status": "classified",
            "provider": f"yolo:{CLASSIFIER_PATH.name}", "message": "",
        }

    # 2. Gemini Vision zero-shot identification (if GEMINI_API_KEY configured)
    gemini_result = analyze_with_gemini(image)
    if gemini_result is not None:
        return gemini_result

    # 3. Local OpenCLIP zero-shot product/material classifier
    clip_result = _classify_with_clip([("front", image)])
    if clip_result is not None:
        return clip_result

    # 4. Local torchvision MobileNetV3 (if installed)
    tv_result = _classify_with_torchvision(image)
    if tv_result is not None:
        return tv_result

    # 5. Honest fallback: report actual visual characteristics, never invent a fake product name
    gemini_key, _ = _effective_gemini_config()
    if gemini_key and _last_gemini_error:
        unavailable_msg = f"Gemini Vision API error ({_last_gemini_error}); check GEMINI_API_KEY and GEMINI_MODEL on the backend."
    elif LOW_MEMORY_MODE and not gemini_key:
        unavailable_msg = (
            "Server is running in low-memory mode (<=1024 MB RAM); configure GEMINI_API_KEY in Render/environment for AI identification and defect analysis."
        )
    else:
        unavailable_msg = "Add GEMINI_API_KEY in .env or install ultralytics/models/category-classifier.pt for automatic object identification."
    return {
        "category_key": None,
        "category": "UNKNOWN",
        "product_name": "",
        "product_type": None,
        "material": "",
        "shape_structure": _shape_and_structure(image),
        "characteristics": _visual_characteristics(image),
        "confidence": 0.0,
        "status": "classifier_unavailable",
        "provider": "visual-descriptor",
        "message": unavailable_msg,
    }


def classify_multi_view(views: list[tuple[str, Image.Image]]) -> dict:
    """Analyze all uploaded product views together for accurate identification."""
    if not views:
        return {
            "category_key": None, "category": "UNKNOWN", "product_name": "",
            "product_type": None, "material": "", "characteristics": "",
            "details": "", "confidence": 0.0, "status": "no_views",
            "provider": "none", "view_count": 0, "message": "No images provided.",
        }

    # 1. Gemini Vision multi-view joint analysis (if GEMINI_API_KEY configured)
    gemini_key, gemini_model = _effective_gemini_config()
    if gemini_key:
        global _last_gemini_error
        import httpx

        parts = [{
            "text": (
                "You are an industrial visual quality inspection AI. You are given multiple angle photographs "
                "of the SAME product. Analyze ALL views together to accurately identify the product and return ONLY valid JSON with keys:\n"
                '{"product_name": string, "product_type": string, '
                '"category": one of ["Steel & Metal","Electronics","Personal Accessories","Water Bottles","Tools and Equipment","Agriculture & Greenery","Plastic","Textiles","Other Materials"], '
                '"material": string, "shape_structure": string, "characteristics": string, "usage": string, "details": string, "confidence": float 0..1, '
                '"condition": one of ["GOOD","DEFECTIVE","UNCERTAIN"], '
                '"defects": [{"label": string, "view": string, "confidence": float 0..1, "x": float 0..1, "y": float 0..1, "w": float 0..1, "h": float 0..1}]}.\n'
                "Rules: Combine evidence from all uploaded angles. Only report defects actually visible in the specified view. "
                "If intact with no visible defect, set condition='GOOD' and defects=[]."
            )
        }]
        for view_name, image in views[:8]:
            parts.append({"text": f"View: {view_name}"})
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": _encode_jpeg_b64(image)}})
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent"
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(url, headers={"x-goog-api-key": gemini_key}, json={
                    "contents": [{"parts": parts}],
                    "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
                })
                resp.raise_for_status()
                data = resp.json()
            del parts
            gc.collect()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = _parse_gemini_json(text)
            _last_gemini_error = ""
            cat_label = str(parsed.get("category") or "Other Materials").strip()
            matched = _match_category(f"{cat_label} {parsed.get('product_name', '')} {parsed.get('product_type', '')}")
            cat_key, resolved_cat = matched if matched else ("other-materials", cat_label)
            prod_type = str(parsed.get("product_type") or "").strip()
            return {
                "category_key": cat_key,
                "category": resolved_cat,
                "product_name": str(parsed.get("product_name") or "").strip(),
                "product_type": prod_type,
                "material": str(parsed.get("material") or "").strip(),
                "shape_structure": str(parsed.get("shape_structure") or _shape_and_structure(views[0][1])).strip(),
                "characteristics": str(parsed.get("characteristics") or "").strip(),
                "usage": str(parsed.get("usage") or USAGE_BY_TYPE.get(prod_type, "")).strip(),
                "details": str(parsed.get("details") or "").strip(),
                "confidence": round(float(parsed.get("confidence") or 0.85), 4),
                "condition": str(parsed.get("condition") or "UNCERTAIN").upper(),
                "defects": parsed.get("defects") if isinstance(parsed.get("defects"), list) else [],
                "status": "classified",
                "provider": f"gemini:{gemini_model}",
                "view_count": len(views),
                "message": "",
            }
        except Exception as exc:
            _last_gemini_error = str(exc)[:240]
            logger.warning("Gemini multi-view vision call failed: %s", _last_gemini_error)
            del parts
            gc.collect()

    # 2. Local OpenCLIP joint multi-view identification
    clip_result = _classify_with_clip(views)
    if clip_result is not None and clip_result.get("status") == "classified":
        return clip_result

    # 3. Run local classifier across each view and aggregate when available
    per_view = []
    for view_name, image in views:
        res = classify(image)
        per_view.append((view_name, res))

    classified = [(v, r) for v, r in per_view if r.get("status") == "classified"]
    if classified:
        best_view, best = max(classified, key=lambda item: float(item[1].get("confidence") or 0))
        combined_traits = "; ".join(
            f"{v}: {r.get('characteristics')}" for v, r in per_view if r.get("characteristics")
        )
        return {
            **best,
            "characteristics": combined_traits or best.get("characteristics", ""),
            "details": f"Aggregated across {len(views)} view(s); highest confidence on {best_view} view.",
            "view_count": len(views),
        }

    if clip_result is not None:
        return clip_result

    # 4. Honest multi-view visual descriptor summary
    combined_traits = "; ".join(
        f"{v}: {r.get('characteristics')}" for v, r in per_view if r.get("characteristics")
    )
    return {
        "category_key": None,
        "category": "UNKNOWN",
        "product_name": "",
        "product_type": None,
        "material": "",
        "characteristics": combined_traits,
        "details": f"Inspected {len(views)} view(s) together. Add GEMINI_API_KEY or trained classifier weights for object naming.",
        "confidence": 0.0,
        "status": "classifier_unavailable",
        "provider": "visual-descriptor",
        "view_count": len(views),
        "message": per_view[0][1].get("message", ""),
    }
