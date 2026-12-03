"""Product-search API routes."""

import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query

try:
    from backend.schemas import ProductSearchItem, SearchResponse
except ModuleNotFoundError as error:
    if error.name != "backend":
        raise
    from schemas import ProductSearchItem, SearchResponse


router = APIRouter()
_DATABASE_PATH = Path(__file__).resolve().parents[2] / "database" / "products.db"
_PRODUCT_ID_COLUMNS = ("product_id", "id")
_TITLE_COLUMNS = ("title", "product_name", "name")
_EXCLUDED_SEARCH_COLUMNS = {
    "id",
    "product_id",
    "price",
    "rating",
    "website",
    "url",
    "product_url",
}
_RESULT_LIMIT = 10


def _quoted_identifier(identifier: str) -> str:
    """Quote an SQLite identifier obtained from database metadata."""
    return '"' + identifier.replace('"', '""') + '"'


def _read_products() -> tuple[list[dict[str, Any]] | None, str | None]:
    """Read product rows from a supported SQLite table, without creating a database."""
    database_uri = f"{_DATABASE_PATH.as_uri()}?mode=ro"
    try:
        with closing(sqlite3.connect(database_uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            tables = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()

            candidates: list[tuple[str, dict[str, str]]] = []
            for table_row in tables:
                table_name = str(table_row["name"])
                columns = connection.execute(
                    f"PRAGMA table_info({_quoted_identifier(table_name)})"
                ).fetchall()
                column_names = {
                    str(column["name"]).casefold(): str(column["name"])
                    for column in columns
                }
                has_id = any(name in column_names for name in _PRODUCT_ID_COLUMNS)
                has_title = any(name in column_names for name in _TITLE_COLUMNS)
                if has_id and has_title:
                    candidates.append((table_name, column_names))

            candidates.sort(
                key=lambda candidate: (
                    candidate[0].casefold() not in ("products", "product"),
                    candidate[0].casefold(),
                )
            )
            if not candidates:
                return None, None

            table_name, _ = candidates[0]
            rows = connection.execute(
                f"SELECT * FROM {_quoted_identifier(table_name)}"
            ).fetchall()
            return [dict(row) for row in rows], None
    except (OSError, sqlite3.Error) as error:
        return None, f"Product data could not be read: {error}"


def _field(record: dict[str, Any], *names: str) -> Any:
    """Return a value from a record using case-insensitive column names."""
    fields = {key.casefold(): value for key, value in record.items()}
    for name in names:
        if name in fields:
            return fields[name]
    return None


def _optional_text(value: Any) -> str | None:
    """Convert a present scalar value to optional text."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_number(value: Any) -> float | int | None:
    """Convert a database value to a finite number when possible."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def _searchable_text(record: dict[str, Any]) -> str:
    """Combine non-price product data into text used for local keyword matching."""
    values = (
        str(value)
        for key, value in record.items()
        if key.casefold() not in _EXCLUDED_SEARCH_COLUMNS and value is not None
    )
    return " ".join(values).casefold()


def _to_search_item(
    record: dict[str, Any], similarity_score: float
) -> ProductSearchItem | None:
    """Map a database row to the public search-result schema."""
    product_id = _optional_text(_field(record, *_PRODUCT_ID_COLUMNS))
    title = _optional_text(_field(record, *_TITLE_COLUMNS))
    if product_id is None or title is None:
        return None

    return ProductSearchItem(
        product_id=product_id,
        title=title,
        price=_optional_number(_field(record, "price")),
        rating=_optional_number(_field(record, "rating")),
        website=_optional_text(
            _field(record, "website", "url", "product_url", "source")
        ),
        similarity_score=similarity_score,
        match_type="keyword",
    )


def _match_products(
    query: str, records: list[dict[str, Any]]
) -> list[ProductSearchItem]:
    """Rank product rows by the proportion of query terms found in their data."""
    query_terms = set(re.findall(r"\w+", query.casefold()))
    if not query_terms:
        return []

    ranked: list[tuple[float, ProductSearchItem]] = []
    for record in records:
        record_terms = set(re.findall(r"\w+", _searchable_text(record)))
        matched_terms = query_terms.intersection(record_terms)
        if not matched_terms:
            continue
        score = len(matched_terms) / len(query_terms)
        item = _to_search_item(record, score)
        if item is not None:
            ranked.append((score, item))

    ranked.sort(key=lambda result: result[0], reverse=True)
    return [item for _, item in ranked[:_RESULT_LIMIT]]


@router.get("/search", response_model=SearchResponse)
def search_products(
    q: str = Query(..., min_length=1, description="Product search query"),
) -> SearchResponse:
    """Search available SQLite product records for keyword matches."""
    query = q.strip()
    if not query:
        return SearchResponse(
            query=q,
            results=[],
            warning="Search query must contain at least one non-whitespace character.",
        )

    records, warning = _read_products()
    if warning is not None:
        return SearchResponse(query=q, results=[], warning=warning)
    if records is None:
        return SearchResponse(
            query=q,
            results=[],
            message="Product data is not available yet.",
        )
    if not records:
        return SearchResponse(
            query=q,
            results=[],
            message="No product records are available yet.",
        )

    results = _match_products(query, records)
    if not results:
        return SearchResponse(
            query=q,
            results=[],
            message="No products matched the search query.",
        )
    return SearchResponse(query=q, results=results)