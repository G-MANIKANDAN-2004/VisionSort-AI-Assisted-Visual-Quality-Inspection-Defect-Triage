"""Shared category and multi-view inspection configuration."""
from pathlib import Path
from ..config import MODELS_DIR
from .category_classifier import CLASSIFIER_PATH, YOLO as CLASSIFIER_RUNTIME

CATEGORIES = [
    {"key": "steel-metal", "name": "Steel & Metal", "match": ("steel", "metal"), "views": ["front", "back", "side"]},
    {"key": "electronics", "name": "Electronics", "match": ("electronic", "pcb", "circuit", "laptop", "computer", "mobile", "phone", "charger", "device", "motherboard", "component", "ram", "processor"), "views": ["front", "back", "close-up"]},
    {"key": "personal-accessories", "name": "Personal Accessories", "match": ("accessor", "watch", "bag", "purse", "belt", "shoe", "slipper", "footwear"), "views": ["front", "back", "side"]},
    {"key": "water-bottles", "name": "Water Bottles", "match": ("bottle", "water bottle"), "views": ["front", "back", "side"]},
    {"key": "tools-equipment", "name": "Tools and Equipment", "match": ("tool", "equipment", "screwdriver", "blade", "repair"), "views": ["front", "back", "side"]},
    {"key": "agriculture", "name": "Agriculture & Greenery", "match": ("agri", "farm", "cultivator", "machinery", "plant", "leaf", "crop"), "views": ["leaf", "stem", "plant", "wood"]},
    {"key": "plastic", "name": "Plastic", "match": ("plastic", "bottle", "container"), "views": ["front", "back", "side"]},
    {"key": "textiles", "name": "Textiles", "match": ("textile", "fabric", "cloth"), "views": ["front", "back"]},
    {"key": "other-materials", "name": "Other Materials", "match": ("other", "general"), "views": ["front", "back"]},
]

def for_category(value: str) -> dict:
    normalized = (value or "").lower()
    return next((item for item in CATEGORIES if any(token in normalized for token in item["match"])), CATEGORIES[-1])

def model_available(category: str) -> bool:
    item = for_category(category)
    candidates = [MODELS_DIR / f"{item['key']}.pt", MODELS_DIR / f"{item['name'].lower().replace(' & ', '_').replace(' ', '_')}.pt"]
    candidates.append(Path.cwd() / "models" / f"{''.join(c.lower() if c.isalnum() else '_' for c in category)}.pt")
    return any(path.is_file() for path in candidates)

def public_config() -> list[dict]:
    return [{"key": item["key"], "name": item["name"], "views": item["views"],
             "manual_views": ["front", "back", "side"], "minimum_views": 2,
             "model_available": model_available(item["name"]),
             "category_classifier_available": bool(CLASSIFIER_RUNTIME and CLASSIFIER_PATH.is_file()),
             "model_status": "trained weights available" if model_available(item["name"]) else "trained weights unavailable; human review required"}
            for item in CATEGORIES]
