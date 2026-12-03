"""Pydantic schemas for the AI Smart Shopping Assistant API."""

from typing import Any

from pydantic import BaseModel, Field


class ProductSearchItem(BaseModel):
    """A product result returned by the search endpoint."""

    product_id: str
    title: str
    price: float | int | None = None
    rating: float | int | None = None
    website: str | None = None
    similarity_score: float | None = None
    match_type: str | None = None


class SearchResponse(BaseModel):
    """The query and matching products returned by search."""

    query: str
    results: list[ProductSearchItem]
    warning: str | None = None
    message: str | None = None


class ProductComparisonItem(BaseModel):
    """A product and its comparison details."""

    product_id: str
    title: str
    price: float | int | None = None
    rating: float | int | None = None
    website: str | None = None
    match_type: str | None = None
    spec_comparison: dict[str, Any] | list[Any] | None = None


class CompareResponse(BaseModel):
    """The selected product and its comparison results."""

    product_id: str
    selected_product: dict[str, Any] | ProductComparisonItem | None = None
    comparisons: list[ProductComparisonItem]
    message: str | None = None


class PredictResponse(BaseModel):
    """Current price and forecasting results for a product."""

    product_id: str
    current_price: float | int | None = None
    forecast: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    message: str | None = None
    warning: str | None = None


class AssistantRequest(BaseModel):
    """A question submitted to the shopping assistant."""

    question: str = Field(..., min_length=1)
    product_id: str | None = None
    query: str | None = None


class AssistantResponse(BaseModel):
    """The assistant's answer and supporting product information."""

    question: str
    answer: str
    sources: list[dict[str, Any]] = Field(default_factory=list)
    referenced_products: list[dict[str, Any]] = Field(default_factory=list)
    warning: str | None = None