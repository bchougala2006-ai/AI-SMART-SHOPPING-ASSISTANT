"""Price-prediction API routes."""

import math
import sqlite3
import warnings
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import APIRouter, Query

from ai_engine.forecaster import (
    evaluate_model,
    get_price_history,
    predict_price,
    prepare_training_data,
    train_model,
)

try:
    from backend.schemas import PredictResponse
except ModuleNotFoundError as error:
    if error.name != "backend":
        raise
    from schemas import PredictResponse


router = APIRouter()
_PRICE_FIELDS = ("price", "amount", "price_value")


def _safe_price(value: Any) -> float | int | None:
    """Return a finite, non-negative product price when possible."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        price = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price < 0:
        return None
    return int(price) if price.is_integer() else price


def _current_price(history: Any) -> float | int | None:
    """Find the latest valid price in chronologically ordered history."""
    if not isinstance(history, list):
        return None

    for record in reversed(history):
        price_value: Any = None
        if isinstance(record, Mapping):
            price_value = next(
                (record[field] for field in _PRICE_FIELDS if field in record),
                None,
            )
        elif (
            isinstance(record, Sequence)
            and not isinstance(record, (str, bytes))
            and len(record) >= 2
        ):
            price_value = record[1]
        price = _safe_price(price_value)
        if price is not None:
            return price
    return None


def _combine_warnings(*messages: str | None) -> str | None:
    """Join distinct warning messages while preserving their original wording."""
    unique_messages = list(dict.fromkeys(message for message in messages if message))
    return "; ".join(unique_messages) or None


@router.get("/predict", response_model=PredictResponse)
def predict_product_price(
    product_id: str = Query(..., min_length=1, description="Product ID"),
    future_days: int = Query(
        default=7,
        ge=1,
        le=90,
        description="Number of days ahead to forecast",
    ),
) -> PredictResponse:
    """Forecast a product's price from its available historical observations."""
    selected_id = product_id.strip()
    if not selected_id:
        return PredictResponse(
            product_id=product_id,
            message="Product ID must contain at least one non-whitespace character.",
        )

    try:
        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter("always")
            history = get_price_history(selected_id)
        history_warning = _combine_warnings(
            *(str(item.message) for item in caught_warnings)
        )
    except (ValueError, sqlite3.Error) as error:
        return PredictResponse(
            product_id=product_id,
            message=f"Price history is unavailable: {error}",
        )

    current_price = _current_price(history)
    if not history:
        return PredictResponse(
            product_id=product_id,
            current_price=current_price,
            message="No historical price observations are available yet.",
            warning=history_warning,
        )

    try:
        training_data = prepare_training_data(history)
    except (TypeError, ValueError) as error:
        return PredictResponse(
            product_id=product_id,
            current_price=current_price,
            message=f"A forecast is not available from the current price history: {error}",
            warning=history_warning,
        )

    current_price = _safe_price(training_data["y_all"][-1])
    try:
        model = train_model(training_data)
    except (TypeError, ValueError) as error:
        return PredictResponse(
            product_id=product_id,
            current_price=current_price,
            message=f"A forecast could not be trained from the current price history: {error}",
            warning=history_warning,
        )

    try:
        forecast = predict_price(model, future_days)
        evaluation = evaluate_model(model, training_data)
    except (TypeError, ValueError) as error:
        return PredictResponse(
            product_id=product_id,
            current_price=current_price,
            message=f"The price forecast could not be completed: {error}",
            warning=history_warning,
        )

    warning = _combine_warnings(
        history_warning,
        forecast.get("warning"),
        evaluation.get("warning"),
    )
    return PredictResponse(
        product_id=product_id,
        current_price=current_price,
        forecast=forecast,
        evaluation=evaluation,
        warning=warning,
    )