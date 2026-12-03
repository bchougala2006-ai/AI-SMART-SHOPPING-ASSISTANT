"""Shared catalog metadata for configured Indian retail sources."""

from typing import Any, Dict, List, Tuple

from .electronics_config import CATEGORY_CHOICES, ELECTRONICS_PRODUCTS

CATEGORY_SPECIFICATION_FIELDS: Dict[str, Tuple[str, ...]] = {
    "laptop": ("processor", "memory", "storage", "screen_size", "graphics"),
    "tv": ("screen_size", "resolution", "panel_type", "smart_platform"),
    "smartwatch": ("display_size", "battery_life", "connectivity", "color"),
    "earbuds": ("form_factor", "connectivity", "battery_life", "color"),
    "smartphones": ("storage", "memory", "display_size", "color", "network"),
    "appliances": ("appliance_type", "capacity", "energy_rating", "color"),
    "clothing": ("size", "color", "material", "fit"),
    "footwear": ("shoe_size", "color", "material", "style"),
    "accessories": ("type", "color", "material"),
    "beauty_skincare": ("skin_type", "ingredients", "net_quantity", "concern"),
}

STORE_CATALOG: Dict[str, Dict[str, Any]] = {
    "amazon": {
        "name": "Amazon India Electronics",
        "prefix": "AMZ",
        "connector": "scraper",
    },
    "flipkart": {"name": "Flipkart", "prefix": "FLK", "connector": "csv_feed"},
    "meesho": {"name": "Meesho", "prefix": "MSH", "connector": "csv_feed"},
    "reliance_digital": {
        "name": "Reliance Digital",
        "prefix": "REL",
        "connector": "scraper",
    },
    "croma": {"name": "Croma", "prefix": "CROMA", "connector": "scraper"},
    "tatacliq": {
        "name": "Tata CLiQ Electronics",
        "prefix": "CLIQ",
        "connector": "scraper",
    },
    "myntra": {"name": "Myntra", "prefix": "MYN", "connector": "csv_feed"},
    "ajio": {"name": "AJIO", "prefix": "AJI", "connector": "csv_feed"},
    "nykaa": {"name": "Nykaa", "prefix": "NYK", "connector": "csv_feed"},
    "purplle": {"name": "Purplle", "prefix": "PUR", "connector": "csv_feed"},
    "mamaearth": {"name": "Mamaearth", "prefix": "MAM", "connector": "csv_feed"},
    "tira": {"name": "Tira", "prefix": "TIR", "connector": "csv_feed"},
}

CATALOG_PRODUCTS: Dict[str, List[Dict[str, Any]]] = {
    store_key: list(ELECTRONICS_PRODUCTS.get(store_key, ()))
    for store_key in STORE_CATALOG
}

