# Install scraper dependencies: pip install requests beautifulsoup4 lxml
"""Normalize, audit, and deduplicate product catalog records."""

import json
import logging
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit


LOGGER = logging.getLogger(__name__)
VALID_CATEGORIES = (
    "laptop",
    "tv",
    "smartwatch",
    "earbuds",
    "smartphones",
    "appliances",
    "clothing",
    "footwear",
    "accessories",
    "beauty_skincare",
)
AUDIT_FIELDS = (
    "title",
    "price",
    "rating",
    "image_url",
    "brand",
    "availability",
)
PRODUCT_FIELDS = (
    "product_id",
    "title",
    "brand",
    "price",
    "rating",
    "image_url",
    "availability",
    "url",
    "website",
    "category",
    "model_id",
    "variant_id",
    "specifications",
    "source_type",
)

BRAND_CANONICAL = {
    "hp": "HP",
    "hewlett packard": "HP",
    "hewlett-packard": "HP",
    "samsung": "Samsung",
    "boat": "boAt",
    "boat lifestyle": "boAt",
    "sony": "Sony",
    "oneplus": "OnePlus",
    "lg": "LG",
    "apple": "Apple",
    "dell": "Dell",
    "lenovo": "Lenovo",
    "acer": "Acer",
    "asus": "ASUS",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "realme": "Realme",
    "noise": "Noise",
    "jbl": "JBL",
    "visio world": "Visio World",
    "mamaearth": "Mamaearth",
    "l'oreal": "L'Oréal",
    "loreal": "L'Oréal",
    "mac": "MAC",
    "nykaa": "Nykaa",
    "purplle": "Purplle",
    "tira": "Tira",
    "nike": "Nike",
    "adidas": "Adidas",
    "puma": "Puma",
    "reebok": "Reebok",
    "h&m": "H&M",
    "zara": "Zara",
    "levis": "Levi's",
    "levi's": "Levi's",
    "united colors of benetton": "United Colors of Benetton",
}

GENERIC_STORE_ALIASES = {
    "amazon india electronics": ("amazon",),
    "flipkart": ("flipkart",),
    "meesho": ("meesho",),
    "reliance digital": ("reliance digital",),
    "croma": ("croma",),
    "tata cliq electronics": ("tata cliq",),
    "myntra": ("myntra",),
    "ajio": ("ajio",),
    "nykaa": ("nykaa",),
    "purplle": ("purplle",),
    "mamaearth": ("mamaearth",),
    "tira": ("tira",),
}
GENERIC_LANDING_MARKERS = (
    "online shopping",
    "online fashion lifestyle shopping",
    "online electronics shopping",
    "electronics shopping in india",
    "online beauty shopping",
    "shop online",
    "official website",
    "home page",
    "homepage",
    "welcome to",
)


def clean_text(value: Any) -> Optional[str]:
    """Trim text and collapse repeated whitespace, preserving None."""
    if value is None:
        return None
    cleaned = " ".join(str(value).split())
    return cleaned or None


def normalize_brand(value: Any) -> Optional[str]:
    """Standardize common brand casing and variants."""
    cleaned = clean_text(value)
    if cleaned is None:
        return None
    return BRAND_CANONICAL.get(cleaned.casefold(), cleaned.title())


def clean_price_string(value: Any) -> Optional[str]:
    """Extract a numeric price string from currency text without defaulting to zero."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or float(value) < 0:
            return None
        return str(value)

    text = clean_text(value)
    if text is None:
        return None

    if re.search(
        r"(?<!\w)-\s*(?:(?:₹|\$|Rs\.?|INR)\s*)?\d|"
        r"(?:₹|\$|Rs\.?|INR)\s*-\s*\d",
        text,
        re.IGNORECASE,
    ):
        LOGGER.warning("Negative price value %r; treating it as invalid.", value)
        return None

    number_pattern = r"(\d[\d,]*(?:\.\d+)?)"
    currency_prefix = re.search(
        rf"(?<![A-Za-z])(?:₹|\$|Rs\.?|INR)\s*{number_pattern}", text, re.IGNORECASE
    )
    currency_suffix = re.search(
        rf"{number_pattern}\s*(?:INR|Rs\.?)\b", text, re.IGNORECASE
    )
    match = currency_prefix or currency_suffix
    if match is None:
        match = re.search(number_pattern, text)
    if match is None:
        return None

    number = match.group(1).replace(",", "")
    try:
        parsed = float(number)
    except ValueError:
        LOGGER.warning("Could not parse price value %r.", value)
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return number


def parse_price(value: Any) -> Optional[float]:
    """Convert currency text or numbers to float; return None if invalid."""
    cleaned = clean_price_string(value)
    if cleaned is None:
        return None
    try:
        price = float(cleaned)
    except ValueError:
        LOGGER.warning("Could not convert cleaned price %r to a number.", cleaned)
        return None
    return price if math.isfinite(price) and price >= 0 else None


def parse_rating(value: Any) -> Optional[float]:
    """Parse a rating from text and validate that it is on a five-point scale."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        rating = float(value)
    else:
        text = clean_text(value)
        if text is None:
            return None
        match = re.search(r"(?<!\d)([0-5](?:\.\d+)?)(?!\d)", text)
        if match is None:
            return None
        rating = float(match.group(1))
    return rating if math.isfinite(rating) and 0 <= rating <= 5 else None


def normalize_availability(value: Any) -> str:
    """Map stock text to In Stock, Out of Stock, or Unavailable."""
    text = clean_text(value)
    if text is None:
        return "Unavailable"
    normalized = text.casefold().replace("_", " ").replace("-", " ")
    if any(
        phrase in normalized
        for phrase in ("out of stock", "sold out", "not in stock", "outofstock")
    ):
        return "Out of Stock"
    if any(
        phrase in normalized
        for phrase in ("currently unavailable", "temporarily unavailable", "unavailable")
    ):
        return "Unavailable"
    if any(
        phrase in normalized
        for phrase in ("in stock", "available", "instock")
    ):
        return "In Stock"
    return "Unavailable"


def normalize_category(value: Any) -> str:
    """Normalize supported catalog categories; map unknown values to other."""
    text = clean_text(value)
    if text is None:
        return "other"
    normalized = re.sub(r"[\s_-]+", " ", text.casefold())
    aliases = {
        "laptop": "laptop",
        "laptops": "laptop",
        "notebook": "laptop",
        "notebooks": "laptop",
        "tv": "tv",
        "television": "tv",
        "televisions": "tv",
        "smart tv": "tv",
        "smart television": "tv",
        "smartwatch": "smartwatch",
        "smart watch": "smartwatch",
        "smartwatches": "smartwatch",
        "earbud": "earbuds",
        "earbuds": "earbuds",
        "earphone": "earbuds",
        "earphones": "earbuds",
        "wireless earbuds": "earbuds",
        "smartphone": "smartphones",
        "smartphones": "smartphones",
        "mobile": "smartphones",
        "mobile phone": "smartphones",
        "mobile phones": "smartphones",
        "home appliance": "appliances",
        "home appliances": "appliances",
        "appliance": "appliances",
        "appliances": "appliances",
        "clothing": "clothing",
        "clothes": "clothing",
        "apparel": "clothing",
        "footwear": "footwear",
        "shoes": "footwear",
        "shoe": "footwear",
        "accessory": "accessories",
        "accessories": "accessories",
        "beauty": "beauty_skincare",
        "skincare": "beauty_skincare",
        "skin care": "beauty_skincare",
        "personal care": "beauty_skincare",
        "beauty skincare": "beauty_skincare",
    }
    return aliases.get(normalized, "other")


def _normalized_words(value: Any) -> str:
    """Normalize a title or store label for generic-page comparisons."""
    text = clean_text(value)
    if text is None:
        return ""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.casefold()).split())


def _is_generic_landing_page(product: Mapping[str, Any]) -> bool:
    """Detect store-branded landing titles when product-specific data is absent."""
    source_type = clean_text(product.get("source_type"))
    if source_type is not None and source_type.casefold() != "scraped":
        return False
    if parse_price(product.get("price")) is not None:
        return False
    if parse_rating(product.get("rating")) is not None:
        return False

    title = _normalized_words(product.get("title"))
    website = (clean_text(product.get("website")) or "").casefold()
    aliases = GENERIC_STORE_ALIASES.get(website, (website,))
    normalized_aliases = tuple(_normalized_words(alias) for alias in aliases)
    if any(title == alias for alias in normalized_aliases if alias):
        return True
    return any(alias in title for alias in normalized_aliases if alias) and any(
        _normalized_words(marker) in title
        for marker in GENERIC_LANDING_MARKERS
    )


def normalize_variant_id(value: Any) -> Optional[str]:
    """Normalize a user-assigned variant key for exact cross-store matching."""
    text = clean_text(value)
    if text is None:
        return None
    normalized = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    return normalized or None


def normalize_url(value: Any) -> Optional[str]:
    """Normalize a URL for matching duplicates, ignoring query and fragment."""
    cleaned = clean_text(value)
    if cleaned is None:
        return None
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return cleaned.casefold()
    if not parts.scheme and not parts.netloc:
        return cleaned.rstrip("/").casefold()
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), path, "", ""))


def _clean_record(record: Mapping[str, Any]) -> Dict[str, Any]:
    """Clean one record, preserve its original title, and audit required fields."""
    cleaned: Dict[str, Any] = dict(record)
    original_title = record.get("raw_title", record.get("title"))
    cleaned["raw_title"] = original_title
    cleaned["display_title"] = original_title

    for field in PRODUCT_FIELDS:
        cleaned.setdefault(field, None)

    for field, value in tuple(cleaned.items()):
        if field in ("raw_title", "display_title"):
            continue
        if isinstance(value, str):
            cleaned[field] = clean_text(value)

    cleaned["title"] = clean_text(record.get("title", original_title))
    cleaned["brand"] = normalize_brand(record.get("brand"))
    cleaned["price"] = parse_price(record.get("price"))
    cleaned["rating"] = parse_rating(record.get("rating"))
    cleaned["availability"] = normalize_availability(
        record.get("availability")
    )
    if cleaned["price"] is None:
        cleaned["availability"] = "Unavailable"
    cleaned["category"] = normalize_category(record.get("category"))
    cleaned["variant_id"] = normalize_variant_id(record.get("variant_id"))
    cleaned["source_type"] = clean_text(record.get("source_type")) or "scraped"
    cleaned["url"] = clean_text(record.get("url"))
    cleaned["website"] = clean_text(record.get("website"))

    missing = []
    for field in AUDIT_FIELDS:
        value = cleaned.get(field)
        if value is None or value == "" or (
            field == "availability" and value == "Unavailable"
        ):
            missing.append(field)
    cleaned["missing_fields"] = missing
    if missing:
        LOGGER.warning(
            "Product %s is missing or lacks usable values for: %s",
            cleaned.get("product_id") or "<unknown>",
            ", ".join(missing),
        )
    return cleaned


def _deduplication_key(record: Mapping[str, Any]) -> Tuple[str, ...]:
    """Create a store-scoped key so listings from different retailers stay distinct."""
    url = normalize_url(record.get("url"))
    website = (clean_text(record.get("website")) or "").casefold()
    if url:
        return ("url", website, url)
    return (
        "product",
        website,
        (clean_text(record.get("product_id")) or "").casefold(),
        (clean_text(record.get("title")) or "").casefold(),
    )


def _completeness_score(record: Mapping[str, Any]) -> int:
    """Score records by the number of usable product fields they contain."""
    fields = (
        "title",
        "brand",
        "price",
        "rating",
        "image_url",
        "url",
        "website",
        "category",
    )
    score = sum(record.get(field) not in (None, "") for field in fields)
    if record.get("availability") not in (None, "", "Unavailable"):
        score += 1
    return score


def clean_products(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Clean, audit, and deduplicate scraped product records."""
    cleaned_records: List[Dict[str, Any]] = []
    positions: Dict[Tuple[str, ...], int] = {}
    for record in records:
        if not isinstance(record, Mapping):
            LOGGER.warning("Skipping non-mapping product record %r.", record)
            continue
        try:
            cleaned = _clean_record(record)
            key = _deduplication_key(cleaned)
            existing_position = positions.get(key)
            if existing_position is None:
                positions[key] = len(cleaned_records)
                cleaned_records.append(cleaned)
            elif _completeness_score(cleaned) > _completeness_score(
                cleaned_records[existing_position]
            ):
                cleaned_records[existing_position] = cleaned
        except (AttributeError, TypeError, ValueError):
            LOGGER.exception("Could not clean product record %r; skipping it.", record)
    return cleaned_records


def validate_products(records: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Validate cleaned records before storage, skipping invalid identities.

    Missing or malformed prices and ratings are retained as NULL-compatible
    ``None`` values; invalid prices also make availability Unavailable.
    """
    validated: List[Dict[str, Any]] = []
    required_fields = ("product_id", "title", "website", "category")

    for record in records:
        if not isinstance(record, Mapping):
            LOGGER.warning("Skipping non-mapping product during validation: %r.", record)
            continue

        product = dict(record)
        missing = [
            field
            for field in required_fields
            if clean_text(product.get(field)) is None
        ]
        if missing:
            LOGGER.warning(
                "Skipping product with missing required fields %s: %r",
                ", ".join(missing),
                product,
            )
            continue

        category = normalize_category(product.get("category"))
        if category not in VALID_CATEGORIES:
            LOGGER.warning(
                "Skipping product with unsupported catalog category %r.",
                product.get("category"),
            )
            continue
        product["category"] = category
        product["variant_id"] = normalize_variant_id(product.get("variant_id"))
        product["source_type"] = clean_text(product.get("source_type")) or "scraped"

        raw_price = product.get("price")
        price = parse_price(raw_price)
        if raw_price is not None and price is None:
            LOGGER.warning(
                "Invalid price %r for product %s; storing it as unavailable.",
                raw_price,
                product.get("product_id"),
            )
        product["price"] = price

        raw_rating = product.get("rating")
        rating = parse_rating(raw_rating)
        if raw_rating is not None and rating is None:
            LOGGER.warning(
                "Invalid rating %r for product %s; storing it as NULL.",
                raw_rating,
                product.get("product_id"),
            )
        product["rating"] = rating
        product["availability"] = normalize_availability(
            product.get("availability")
        )
        if price is None:
            product["availability"] = "Unavailable"

        if _is_generic_landing_page(product):
            LOGGER.warning(
                "Skipping product %s because the page contains generic %s "
                "landing-page content, not a product listing.",
                product.get("product_id"),
                product.get("website"),
            )
            continue

        validated.append(product)

    return validated


if __name__ == "__main__":
    price_cases = {
        "₹52,999": 52999.0,
        "52,999 INR": 52999.0,
        "52999": 52999.0,
        "-52999": None,
        "₹-52999": None,
        None: None,
    }
    for raw_price, expected in price_cases.items():
        assert parse_price(raw_price) == expected
    assert normalize_brand(" hp ") == "HP"
    assert normalize_brand("boat") == "boAt"
    assert parse_rating("4.3 out of 5") == 4.3
    assert normalize_category("Smart TV") == "tv"

    records = [
        {
            "product_id": "P001",
            "title": "  HP   Laptop 15 ",
            "price": "52,999 INR",
            "url": "https://example.com/laptop?ref=tracking",
            "website": " Example Store ",
            "category": "Laptop",
        },
        {
            "product_id": "P001",
            "title": " HP   Laptop 15 ",
            "brand": "HP",
            "price": "₹52,999",
            "rating": 4.3,
            "image_url": " https://example.com/laptop.jpg ",
            "availability": "In Stock",
            "url": "https://example.com/laptop",
            "website": "Example Store",
            "category": "laptop",
        },
    ]
    cleaned_records = clean_products(records)
    assert len(cleaned_records) == 1
    assert cleaned_records[0]["brand"] == "HP"
    assert cleaned_records[0]["title"] == "HP Laptop 15"
    assert cleaned_records[0]["raw_title"] == " HP   Laptop 15 "
    assert cleaned_records[0]["price"] == 52999.0
    assert len(validate_products(cleaned_records)) == 1
    assert len(
        clean_products(
            [
                dict(records[0], website="Amazon India"),
                dict(records[0], website="Reliance Digital"),
            ]
        )
    ) == 2
    print(json.dumps(cleaned_records, indent=2, ensure_ascii=False))
