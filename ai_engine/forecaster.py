"""Linear-regression price forecasts backed by stored or mock price history."""

import math
import re
import sqlite3
import warnings
from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error


DATABASE_PATH = Path(__file__).resolve().parents[1] / "database" / "products.db"
_MOCK_PRICES = (1499.0, 1475.0, 1450.0, 1425.0, 1399.0, 1375.0, 1350.0, 1325.0)
_DATE_FIELDS = ("date", "recorded_at", "timestamp", "price_date", "created_at")
_PRICE_FIELDS = ("price", "amount", "price_value")
_PRODUCT_FIELDS = ("product_id", "item_id", "product")


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _stored_price_history(product_id: str) -> list[dict[str, Any]]:
    if not DATABASE_PATH.is_file():
        return []

    database_uri = f"{DATABASE_PATH.resolve().as_uri()}?mode=ro"
    records: list[dict[str, Any]] = []
    with closing(sqlite3.connect(database_uri, uri=True)) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = sorted(
            (
                row[0]
                for row in tables
                if "price" in row[0].casefold() or "history" in row[0].casefold()
            ),
            key=lambda name: (name.casefold() != "price_history", name.casefold()),
        )

        for table_name in table_names:
            columns = {
                row[1].casefold(): row[1]
                for row in connection.execute(
                    f"PRAGMA table_info({_quote_identifier(table_name)})"
                )
            }
            product_column = next(
                (columns[name] for name in _PRODUCT_FIELDS if name in columns), None
            )
            date_column = next((columns[name] for name in _DATE_FIELDS if name in columns), None)
            price_column = next(
                (columns[name] for name in _PRICE_FIELDS if name in columns), None
            )
            if not product_column or not date_column or not price_column:
                continue

            query = (
                f"SELECT {_quote_identifier(date_column)}, {_quote_identifier(price_column)} "
                f"FROM {_quote_identifier(table_name)} "
                f"WHERE {_quote_identifier(product_column)} = ? "
                f"ORDER BY {_quote_identifier(date_column)}"
            )
            rows = connection.execute(query, (product_id,)).fetchall()
            records.extend(
                {
                    "product_id": product_id,
                    "date": row[0],
                    "price": float(row[1]),
                    "source": "database",
                }
                for row in rows
                if row[0] is not None and row[1] is not None
            )

    return records


def _mock_price_history(product_id: str) -> list[dict[str, Any]]:
    today = date.today()
    return [
        {
            "product_id": product_id,
            "date": (today - timedelta(days=7 * (len(_MOCK_PRICES) - index - 1))).isoformat(),
            "price": price,
            "source": "mock",
        }
        for index, price in enumerate(_MOCK_PRICES)
    ]


def get_price_history(product_id: str) -> list[dict[str, Any]]:
    """Fetch a product's date/price records, using visibly tagged mock data if absent.

    Stored records are read from a history table in ``database/products.db``.
    Tables may use common date, price, and product-ID column names. When no
    records exist, a warning is emitted and deterministic mock history is
    returned for development and testing.
    """
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id must be a non-empty string")

    product_id = product_id.strip()
    records = _stored_price_history(product_id)
    if records:
        return sorted(records, key=lambda record: _parse_date(record["date"]))

    warnings.warn(
        f"No stored price history for product {product_id!r}; returning mock data.",
        RuntimeWarning,
        stacklevel=2,
    )
    return _mock_price_history(product_id)


def _parse_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Unsupported historical date value: {value!r}")

    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(text, date_format).date()
            except ValueError:
                continue
    raise ValueError(f"Could not parse historical date: {value!r}")


def _history_record(record: Any) -> tuple[date, float]:
    if isinstance(record, Mapping):
        date_value = next(
            (record[key] for key in _DATE_FIELDS if key in record), None
        )
        price_value = next(
            (record[key] for key in _PRICE_FIELDS if key in record), None
        )
    elif (
        isinstance(record, Sequence)
        and not isinstance(record, (str, bytes))
        and len(record) >= 2
    ):
        date_value, price_value = record[0], record[1]
    else:
        raise ValueError(f"Each history entry must contain a date and price: {record!r}")

    if date_value is None or price_value is None:
        raise ValueError(f"History entry is missing its date or price: {record!r}")
    try:
        price = float(str(price_value).replace(",", ""))
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid price in history entry: {record!r}") from error
    if not math.isfinite(price) or price < 0:
        raise ValueError(f"Historical prices must be finite and non-negative: {record!r}")
    return _parse_date(date_value), price


def prepare_training_data(history: list) -> dict[str, Any]:
    """Convert date/price history into chronological regression train/test data.

    The first observation is day 1; later observations use elapsed calendar
    days. The final 20% (at least one observation) is held out for testing.
    At least three records are needed to retain two training records and one
    test record.
    """
    if not isinstance(history, list):
        raise TypeError("history must be a list of date/price records")
    if len(history) < 3:
        raise ValueError("At least three historical records are required for a train/test split")

    observations = sorted((_history_record(record) for record in history), key=lambda item: item[0])
    start_date = observations[0][0]
    x_values = [[float((record_date - start_date).days + 1)] for record_date, _ in observations]
    y_values = [price for _, price in observations]
    split_index = max(2, min(len(observations) - 1, int(len(observations) * 0.8)))

    return {
        "X_train": x_values[:split_index],
        "X_test": x_values[split_index:],
        "y_train": y_values[:split_index],
        "y_test": y_values[split_index:],
        "X_all": x_values,
        "y_all": y_values,
        "dates": [record_date for record_date, _ in observations],
        "split_index": split_index,
    }


def train_model(data: dict) -> LinearRegression:
    """Fit and return a linear price model using the training partition."""
    if not isinstance(data, dict):
        raise TypeError("data must be the dictionary returned by prepare_training_data")
    try:
        x_train = data["X_train"]
        y_train = data["y_train"]
    except KeyError as error:
        raise ValueError("data must contain X_train and y_train") from error
    if len(x_train) < 2 or len(y_train) != len(x_train):
        raise ValueError("At least two aligned training observations are required")
    if len({row[0] for row in x_train}) < 2:
        raise ValueError("Training observations must span at least two distinct dates")

    model = LinearRegression()
    model.fit(x_train, y_train)
    all_features = data.get("X_all")
    if all_features is not None and len(all_features) > 0:
        model.forecast_origin_day_ = float(all_features[-1][0])
    else:
        model.forecast_origin_day_ = float(x_train[-1][0])
    dates = data.get("dates")
    model.forecast_origin_date_ = dates[-1] if dates is not None and len(dates) > 0 else None
    return model


def predict_price(model: LinearRegression, future_days: int) -> dict[str, Any]:
    """Estimate price ``future_days`` after the latest observed history day."""
    if isinstance(future_days, bool) or not isinstance(future_days, int) or future_days < 1:
        raise ValueError("future_days must be a positive integer")
    if not hasattr(model, "forecast_origin_day_"):
        raise ValueError("model must be trained with train_model before forecasting")

    target_day = model.forecast_origin_day_ + future_days
    estimated_price = float(model.predict([[target_day]])[0])
    result: dict[str, Any] = {
        "future_days": future_days,
        "estimated_price": estimated_price,
        "label": "estimate",
        "estimated_for_day": target_day,
    }
    origin_date = getattr(model, "forecast_origin_date_", None)
    if origin_date is not None:
        result["estimated_for_date"] = (origin_date + timedelta(days=future_days)).isoformat()
    if estimated_price < 0:
        result["warning"] = "The linear trend extrapolates below zero; interpret this estimate cautiously."
    return result


def evaluate_model(model: LinearRegression, test_data: dict) -> dict[str, Any]:
    """Report MAE and RMSE with a caution when the holdout sample is small."""
    if not isinstance(test_data, dict):
        raise TypeError("test_data must be the dictionary returned by prepare_training_data")
    try:
        x_test = test_data["X_test"]
        y_test = test_data["y_test"]
    except KeyError as error:
        raise ValueError("test_data must contain X_test and y_test") from error
    if len(x_test) != len(y_test):
        raise ValueError("X_test and y_test must contain the same number of observations")
    if len(x_test) == 0:
        return {
            "mae": None,
            "rmse": None,
            "n_test_samples": 0,
            "evaluation_quality": "unavailable",
            "warning": "No held-out observations are available for evaluation.",
        }

    predictions = model.predict(x_test)
    mae = float(mean_absolute_error(y_test, predictions))
    rmse = float(math.sqrt(mean_squared_error(y_test, predictions)))
    small_sample = len(y_test) < 5
    result = {
        "mae": mae,
        "rmse": rmse,
        "n_test_samples": len(y_test),
        "evaluation_quality": "limited" if small_sample else "indicative",
    }
    if small_sample:
        result["warning"] = (
            f"Metrics use only {len(y_test)} held-out observation(s); treat them as "
            "highly uncertain, not as a guarantee of future accuracy."
        )
    return result   