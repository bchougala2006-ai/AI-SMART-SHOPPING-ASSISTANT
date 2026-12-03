"""Product-comparison API routes."""

import json
import re
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Query

try:
    from backend.routes.search import (
        _field,
        _optional_number,
        _optional_text,
        _read_products,
    )
    from backend.schemas import CompareResponse, ProductComparisonItem
except ModuleNotFoundError as error:
    if error.name != "backend":
        raise
    from routes.search import (
        _field,
        _optional_number,
        _optional_text,
        _read_products,
    )
    from schemas import CompareResponse, ProductComparisonItem


router = APIRouter()

_SPECIFICATION_ALIASES = {
    "brand": ("brand", "brand_name", "manufacturer"),
    "model": ("model", "model_number", "model_no", "model_name"),
    "processor": ("processor", "processor_model", "cpu", "cpu_model"),
    "ram": ("ram", "ram_gb", "memory", "memory_gb"),
    "storage": ("storage", "storage_gb", "storage_capacity", "capacity"),
    "screen_size": ("screen_size", "screen_size_inches", "display_size"),
    "category": ("category", "product_category", "category_name"),
}
_SPECIFICATION_CONTAINERS = ("specifications", "specs", "attributes")
_ALIAS_TO_SPECIFICATION = {
    alias: canonical
    for canonical, aliases in _SPECIFICATION_ALIASES.items()
    for alias in aliases
}


def _normalise(value: Any) -> str:
    """Normalise a scalar value for tolerant text comparison."""
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


def _specification_values(product: dict[str, Any]) -> dict[str, Any]:
    """Collect product specifications from columns and optional JSON fields."""
    values: dict[str, Any] = {}
    for canonical, aliases in _SPECIFICATION_ALIASES.items():
        value = _field(product, *aliases)
        if value is not None:
            values[canonical] = value

    for container_name in _SPECIFICATION_CONTAINERS:
        nested = _field(product, container_name)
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
            canonical = _ALIAS_TO_SPECIFICATION.get(key.casefold(), key.casefold())
            values.setdefault(canonical, value)
    return values


def _specification_comparison(
    selected: dict[str, Any], comparison: dict[str, Any]
) -> dict[str, Any] | None:
    """Describe matching and differing specification values for two products."""
    selected_specs = _specification_values(selected)
    comparison_specs = _specification_values(comparison)
    keys = selected_specs.keys() | comparison_specs.keys()
    if not keys:
        return None

    return {
        key: {
            "selected": selected_specs.get(key),
            "comparison": comparison_specs.get(key),
            "match": (
                _normalise(selected_specs[key]) == _normalise(comparison_specs[key])
                if key in selected_specs and key in comparison_specs
                else None
            ),
        }
        for key in sorted(keys)
    }


def _titles_are_similar(selected: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """Check whether titles share enough terms to indicate a related product."""
    selected_title = _optional_text(_field(selected, "title", "product_name", "name"))
    candidate_title = _optional_text(_field(candidate, "title", "product_name", "name"))
    if selected_title is None or candidate_title is None:
        return False

    selected_terms = set(re.findall(r"\w+", selected_title.casefold()))
    candidate_terms = set(re.findall(r"\w+", candidate_title.casefold()))
    shared_terms = selected_terms.intersection(candidate_terms)
    union = selected_terms.union(candidate_terms)
    return bool(union) and len(shared_terms) / len(union) >= 0.25


def _products_are_similar(
    selected: dict[str, Any], candidate: dict[str, Any]
) -> bool:
    """Identify likely alternatives by model, category, or title overlap."""
    selected_specs = _specification_values(selected)
    candidate_specs = _specification_values(candidate)
    selected_model = selected_specs.get("model")
    candidate_model = candidate_specs.get("model")
    if (
        selected_model is not None
        and candidate_model is not None
        and _normalise(selected_model) == _normalise(candidate_model)
    ):
        return True

    selected_category = selected_specs.get("category")
    candidate_category = candidate_specs.get("category")
    if (
        selected_category is not None
        and candidate_category is not None
        and _normalise(selected_category) == _normalise(candidate_category)
    ):
        return True
    return _titles_are_similar(selected, candidate)


def _comparison_item(
    product: dict[str, Any],
    selected_product: dict[str, Any] | None = None,
) -> ProductComparisonItem | None:
    """Convert a database record to the public comparison item schema."""
    product_id = _optional_text(_field(product, "product_id", "id"))
    title = _optional_text(_field(product, "title", "product_name", "name"))
    if product_id is None or title is None:
        return None

    return ProductComparisonItem(
        product_id=product_id,
        title=title,
        price=_optional_number(_field(product, "price")),
        rating=_optional_number(_field(product, "rating")),
        website=_optional_text(
            _field(product, "website", "url", "product_url", "source")
        ),
        match_type="similar_variant" if selected_product is not None else None,
        spec_comparison=(
            _specification_comparison(selected_product, product)
            if selected_product is not None
            else None
        ),
    )


@router.get("/compare", response_model=CompareResponse)
def compare_products(
    product_id: str = Query(..., min_length=1, description="Selected product ID"),
) -> CompareResponse:
    """Return a product and similar listings ordered by ascending price."""
    selected_id = product_id.strip()
    if not selected_id:
        return CompareResponse(
            product_id=product_id,
            selected_product=None,
            comparisons=[],
            message="Product ID must contain at least one non-whitespace character.",
        )

    products, warning = _read_products()
    if warning is not None:
        return CompareResponse(
            product_id=product_id,
            selected_product=None,
            comparisons=[],
            message=warning,
        )
    if not products:
        return CompareResponse(
            product_id=product_id,
            selected_product=None,
            comparisons=[],
            message="Product comparison data is not available yet.",
        )

    selected_product = next(
        (
            product
            for product in products
            if _optional_text(_field(product, "product_id", "id")) == selected_id
        ),
        None,
    )
    if selected_product is None:
        return CompareResponse(
            product_id=product_id,
            selected_product=None,
            comparisons=[],
            message=f"Product '{selected_id}' was not found in available product data.",
        )

    selected_item = _comparison_item(selected_product)
    if selected_item is None:
        return CompareResponse(
            product_id=product_id,
            selected_product=None,
            comparisons=[],
            message="The selected product record is missing its ID or title.",
        )

    comparisons = [
        item
        for product in products
        if product is not selected_product
        and _optional_text(_field(product, "product_id", "id")) != selected_id
        and _products_are_similar(selected_product, product)
        if (item := _comparison_item(product, selected_product)) is not None
    ]
    comparisons.sort(
        key=lambda item: (
            item.price is None,
            item.price if item.price is not None else 0,
        )
    )

    message = (
        None
        if comparisons
        else "No similar products are available for comparison yet."
    )
    return CompareResponse(
        product_id=product_id,
        selected_product=selected_item,
        comparisons=comparisons,
        message=message,
    )