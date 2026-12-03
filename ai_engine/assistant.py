"""Grounded product retrieval and deterministic shopping-answer generation."""

import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any


_RESULT_LIMIT = 10
_STOP_WORDS = {
    "a",
    "about",
    "an",
    "and",
    "are",
    "best",
    "can",
    "cheaper",
    "cheapest",
    "compare",
    "comparison",
    "cost",
    "costs",
    "do",
    "does",
    "find",
    "for",
    "good",
    "have",
    "has",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "of",
    "on",
    "or",
    "please",
    "price",
    "prices",
    "product",
    "products",
    "recommend",
    "show",
    "tell",
    "the",
    "to",
    "which",
    "with",
    "what",
    "where",
    "who",
    "why",
}
_SPECIFICATION_ALIASES = {
    "brand": ("brand", "brand_name", "manufacturer"),
    "model": ("model", "model_number", "model_no", "model_name"),
    "processor": ("processor", "processor_model", "cpu", "cpu_model"),
    "ram": ("ram", "ram_gb", "memory", "memory_gb"),
    "storage": ("storage", "storage_gb", "storage_capacity", "capacity"),
    "screen_size": ("screen_size", "screen_size_inches", "display_size"),
    "category": ("category", "product_category", "category_name"),
    "battery": ("battery", "battery_life", "battery_capacity"),
    "weight": ("weight", "product_weight"),
    "resolution": ("resolution", "display_resolution"),
    "operating_system": ("operating_system", "os"),
    "graphics": ("graphics", "gpu", "graphics_card"),
}
_SPECIFICATION_CONTAINERS = ("specifications", "specs", "attributes")
_SPECIFICATION_FIELDS = {
    alias: canonical
    for canonical, aliases in _SPECIFICATION_ALIASES.items()
    for alias in aliases
}


def _field(record: Mapping[str, Any], *names: str) -> Any:
    """Find a field using case-insensitive names."""
    for name in names:
        for key, value in record.items():
            if isinstance(key, str) and key.casefold() == name:
                return value
    return None


def _text(value: Any) -> str | None:
    """Convert a present value to stripped text."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _number(value: Any) -> float | int | None:
    """Convert a database value to a finite number."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return int(number) if number.is_integer() else number


def _safe_value(value: Any) -> Any:
    """Convert nested values to JSON-compatible primitives."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Mapping):
        return {str(key): _safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _specifications(record: Mapping[str, Any]) -> dict[str, Any]:
    """Collect structured specifications from columns and JSON attributes."""
    values: dict[str, Any] = {}
    for canonical, aliases in _SPECIFICATION_ALIASES.items():
        value = _field(record, *aliases)
        if value is not None:
            values[canonical] = _safe_value(value)

    for container_name in _SPECIFICATION_CONTAINERS:
        nested = _field(record, container_name)
        if isinstance(nested, str):
            try:
                nested = json.loads(nested)
            except json.JSONDecodeError:
                continue
        if not isinstance(nested, Mapping):
            continue
        for key, value in nested.items():
            if not isinstance(key, str) or value is None:
                continue
            canonical = _SPECIFICATION_FIELDS.get(key.casefold(), key)
            values.setdefault(canonical, _safe_value(value))
    return values


def product_summary(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """Build the public, factual context for one retrieved product row."""
    product_id = _text(_field(record, "product_id", "id"))
    title = _text(_field(record, "title", "product_name", "name"))
    if product_id is None or title is None:
        return None

    product: dict[str, Any] = {
        "product_id": product_id,
        "title": title,
    }
    price = _number(_field(record, "price", "current_price"))
    rating = _number(_field(record, "rating", "average_rating"))
    website = _text(_field(record, "website", "url", "product_url", "source"))
    if price is not None:
        product["price"] = price
    if rating is not None:
        product["rating"] = rating
    if website is not None:
        product["website"] = website

    specifications = _specifications(record)
    if specifications:
        product["specifications"] = specifications

    availability = _text(
        _field(record, "availability", "stock_status", "in_stock", "quantity")
    )
    if availability is not None:
        product["availability"] = availability
    return product


def _terms(text: str) -> set[str]:
    """Tokenize a query and remove common request and intent words."""
    return {
        token
        for token in re.findall(r"[a-z0-9]+", text.casefold())
        if token not in _STOP_WORDS
    }


def _record_terms(record: Mapping[str, Any]) -> set[str]:
    """Tokenize searchable product fields, excluding identifiers and price data."""
    excluded = {
        "price",
        "current_price",
        "rating",
        "website",
        "url",
        "product_url",
    }
    text = " ".join(
        f"{key} {value}"
        for key, value in record.items()
        if isinstance(key, str) and key.casefold() not in excluded and value is not None
    )
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def _relatedness(left: Mapping[str, Any], right: Mapping[str, Any]) -> float:
    """Estimate product relatedness from model, category, and title fields."""
    left_specs = _specifications(left)
    right_specs = _specifications(right)
    left_model = _text(left_specs.get("model"))
    right_model = _text(right_specs.get("model"))
    if left_model and right_model and left_model.casefold() == right_model.casefold():
        return 1.0

    left_category = _text(left_specs.get("category"))
    right_category = _text(right_specs.get("category"))
    if (
        left_category
        and right_category
        and left_category.casefold() == right_category.casefold()
    ):
        return 0.75

    left_title = _text(_field(left, "title", "product_name", "name")) or ""
    right_title = _text(_field(right, "title", "product_name", "name")) or ""
    left_terms = _terms(left_title)
    right_terms = _terms(right_title)
    union = left_terms | right_terms
    if not union:
        return 0.0
    score = len(left_terms & right_terms) / len(union)
    return score if score >= 0.25 else 0.0


def _id_is_mentioned(product_id: str, text: str) -> bool:
    """Check whether text contains a product ID as a distinct token."""
    return re.search(
        rf"(?<!\w){re.escape(product_id)}(?!\w)",
        text,
        flags=re.IGNORECASE,
    ) is not None


def retrieve_relevant_products(
    question: str,
    records: Sequence[Mapping[str, Any]],
    *,
    query: str | None = None,
    product_id: str | None = None,
) -> list[Mapping[str, Any]]:
    """Select records relevant to a question or a requested product ID."""
    if product_id and product_id.strip():
        selected_id = product_id.strip()
        selected = next(
            (
                record
                for record in records
                if (_text(_field(record, "product_id", "id")) or "") == selected_id
            ),
            None,
        )
        if selected is None:
            return []

        related: list[tuple[float, Mapping[str, Any]]] = [(2.0, selected)]
        for record in records:
            if record is selected:
                continue
            score = _relatedness(selected, record)
            if score > 0:
                related.append((score, record))
        related.sort(key=lambda result: result[0], reverse=True)
        return [record for _, record in related[:_RESULT_LIMIT]]

    search_text = f"{question} {query or ''}"
    explicitly_named = [
        record
        for record in records
        if (record_id := _text(_field(record, "product_id", "id"))) is not None
        and _id_is_mentioned(record_id, search_text)
    ]
    if explicitly_named:
        return explicitly_named[:_RESULT_LIMIT]

    search_text = query.strip() if query and query.strip() else question
    query_terms = _terms(search_text)
    if not query_terms:
        return []

    matches: list[tuple[float, Mapping[str, Any]]] = []
    for record in records:
        matched_terms = query_terms & _record_terms(record)
        if matched_terms:
            score = len(matched_terms) / len(query_terms)
            matches.append((score, record))
    matches.sort(key=lambda result: result[0], reverse=True)
    return [record for _, record in matches[:_RESULT_LIMIT]]


def _format_number(value: Any) -> str:
    """Format a validated numeric product value for a concise answer."""
    number = _number(value)
    return f"{number:g}" if number is not None else "not recorded"


def _listing_details(product: Mapping[str, Any]) -> str:
    """Render only product facts present in the retrieved context."""
    details: list[str] = []
    if product.get("price") is not None:
        details.append(f"price {_format_number(product['price'])}")
    if product.get("rating") is not None:
        details.append(f"rating {_format_number(product['rating'])}")
    if product.get("availability") is not None:
        details.append(f"availability {product['availability']}")
    if product.get("website"):
        details.append(f"site {product['website']}")
    return f"{product['title']} ({'; '.join(details)})" if details else str(product["title"])


def _has_intent(question: str, terms: set[str]) -> bool:
    question_words = set(re.findall(r"[a-z0-9]+", question.casefold()))
    return bool(terms & question_words)


def generate_answer(question: str, products: Sequence[Mapping[str, Any]]) -> str:
    """Generate a deterministic answer grounded only in supplied product records."""
    if not products:
        return (
            "I couldn't find matching product records, so I can't verify prices, "
            "ratings, specifications, or availability. Try a product name, brand, "
            "category, or product ID."
        )

    if _has_intent(
        question,
        {
            "cheaper",
            "cheapest",
            "cheap",
            "price",
            "prices",
            "cost",
            "costs",
            "lower",
            "lowest",
        },
    ):
        priced = sorted(
            (product for product in products if _number(product.get("price")) is not None),
            key=lambda product: _number(product.get("price")),
        )
        if not priced:
            return (
                "I found matching products, but their prices aren't recorded, "
                "so I can't determine which is cheaper."
            )
        if len(priced) == 1:
            product = priced[0]
            return (
                f"Only one matching product has a recorded price: "
                f"{_listing_details(product)}. There isn't another priced listing "
                "in the available records to compare."
            )
        lowest_price = _number(priced[0].get("price"))
        lowest = [
            product for product in priced if _number(product.get("price")) == lowest_price
        ]
        return (
            f"The lowest recorded price among the matching listings is "
            f"{_format_number(lowest_price)} for "
            f"{', '.join(str(product['title']) for product in lowest)}. "
            f"Recorded prices: {'; '.join(_listing_details(product) for product in priced)}."
        )

    if _has_intent(question, {"best", "top", "rating", "ratings", "rated"}):
        rated = [
            product
            for product in products
            if _number(product.get("rating")) is not None
        ]
        if not rated:
            return (
                "The matching records don't include ratings, so I can't determine "
                "which product is best based on customer ratings."
            )
        highest_rating = max(_number(product["rating"]) for product in rated)
        highest = [
            product
            for product in rated
            if _number(product["rating"]) == highest_rating
        ]
        return (
            f"The highest recorded rating is {_format_number(highest_rating)} for "
            f"{', '.join(str(product['title']) for product in highest)}. "
            "This compares only the matching records, not all products on the market."
        )

    if _has_intent(
        question,
        {
            "spec",
            "specs",
            "specification",
            "specifications",
            "processor",
            "cpu",
            "ram",
            "memory",
            "battery",
            "weight",
            "storage",
            "ssd",
            "screen",
            "resolution",
            "display",
            "model",
            "brand",
            "operating",
            "os",
            "graphics",
        },
    ):
        descriptions = []
        for product in products[:3]:
            specifications = product.get("specifications")
            if isinstance(specifications, Mapping) and specifications:
                details = "; ".join(
                    f"{key.replace('_', ' ')}: {_safe_value(value)}"
                    for key, value in specifications.items()
                )
                descriptions.append(f"{product['title']}: {details}")
        if not descriptions:
            return (
                "The matching product records don't include specification details, "
                "so I can't verify those features."
            )
        return "Available recorded specifications: " + " | ".join(descriptions)

    if _has_intent(question, {"available", "availability", "stock", "instock"}):
        with_availability = [
            product for product in products if product.get("availability") is not None
        ]
        if not with_availability:
            return (
                "Availability or stock status isn't included in the matching records, "
                "so I can't confirm whether these products are currently available."
            )
        return "Recorded availability: " + "; ".join(
            f"{product['title']}: {product['availability']}"
            for product in with_availability
        )

    return (
        "Matching product records: "
        + "; ".join(_listing_details(product) for product in products[:5])
        + ". Availability can only be confirmed when stock information is present in the records."
    )