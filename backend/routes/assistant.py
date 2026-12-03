"""Grounded shopping-assistant API routes."""

from typing import Any

from fastapi import APIRouter

from ai_engine.assistant import (
    generate_answer,
    product_summary,
    retrieve_relevant_products,
)

try:
    from backend.routes.search import _read_products
    from backend.schemas import AssistantRequest, AssistantResponse
except ModuleNotFoundError as error:
    if error.name != "backend":
        raise
    from routes.search import _read_products
    from schemas import AssistantRequest, AssistantResponse


router = APIRouter()


def _unavailable_response(question: str, message: str) -> AssistantResponse:
    """Return a clear, source-free answer when product data cannot be used."""
    return AssistantResponse(
        question=question,
        answer=(
            "I can't verify product prices, ratings, specifications, or availability "
            f"right now. {message}"
        ),
        warning=message,
    )


@router.post("/assistant", response_model=AssistantResponse)
def answer_shopping_question(payload: AssistantRequest) -> AssistantResponse:
    """Answer a shopping question using only matching product database records."""
    if not payload.question.strip():
        return AssistantResponse(
            question=payload.question,
            answer="Please enter a product or shopping question so I can look it up.",
            warning="The question must contain at least one non-whitespace character.",
        )

    records, data_warning = _read_products()
    if data_warning is not None:
        return _unavailable_response(payload.question, data_warning)
    if records is None or not records:
        return _unavailable_response(
            payload.question,
            "Product data is not available in the database yet.",
        )

    matched_records = retrieve_relevant_products(
        payload.question,
        records,
        query=payload.query,
        product_id=payload.product_id,
    )
    products: list[dict[str, Any]] = [
        summary
        for record in matched_records
        if (summary := product_summary(record)) is not None
    ]
    if not products:
        if payload.product_id and payload.product_id.strip():
            warning = (
                f"Product ID '{payload.product_id.strip()}' was not found in "
                "available product data."
            )
        else:
            warning = "No matching product records were found for the question."
        return AssistantResponse(
            question=payload.question,
            answer=generate_answer(payload.question, products),
            warning=warning,
        )

    sources: list[dict[str, Any]] = []
    for product in products:
        source: dict[str, Any] = {
            "source": "SQLite product database",
            "product_id": product["product_id"],
        }
        if website := product.get("website"):
            source["website"] = website
        sources.append(source)

    return AssistantResponse(
        question=payload.question,
        answer=generate_answer(payload.question, products),
        sources=sources,
        referenced_products=products,
    )