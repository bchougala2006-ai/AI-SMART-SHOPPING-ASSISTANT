"""Import authorized/manual retailer price data and export comparisons as CSV."""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping
from urllib.parse import urlsplit


REQUIRED_IMPORT_COLUMNS = (
    "product_id",
    "model_id",
    "variant_id",
    "title",
    "category",
    "website",
    "product_url",
    "price",
)
COMPARISON_EXPORT_COLUMNS = (
    "model_id",
    "variant_id",
    "listing_status",
    "website",
    "product_id",
    "title",
    "brand",
    "category",
    "price",
    "availability",
    "recorded_at",
    "source_type",
    "product_url",
    "savings_vs_highest_in_stock",
)


def _read_specifications(value: str) -> Any:
    """Parse JSON specifications while allowing a plain-text description."""
    text = value.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def load_price_csv(path: str | Path) -> List[Dict[str, Any]]:
    """Load a UTF-8 CSV using the documented listing schema.

    The import requires an explicit variant ID so listings with different
    storage, color, or screen-size options are not accidentally grouped.
    """
    csv_path = Path(path)
    records: List[Dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as input_file:
        reader = csv.DictReader(input_file)
        fieldnames = set(reader.fieldnames or ())
        missing_columns = [
            column for column in REQUIRED_IMPORT_COLUMNS if column not in fieldnames
        ]
        if missing_columns:
            raise ValueError(
                "CSV is missing required columns: {}".format(
                    ", ".join(missing_columns)
                )
            )

        for line_number, row in enumerate(reader, start=2):
            values = {
                key: (value.strip() if value is not None else "")
                for key, value in row.items()
                if key is not None
            }
            missing_values = [
                column
                for column in REQUIRED_IMPORT_COLUMNS
                if not values.get(column)
                and column != "price"
            ]
            if missing_values:
                raise ValueError(
                    "CSV line {} is missing required values: {}".format(
                        line_number, ", ".join(missing_values)
                    )
                )

            parts = urlsplit(values["product_url"])
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError(
                    "CSV line {} has an invalid product_url.".format(line_number)
                )

            recorded_at = values.get("recorded_at")
            if recorded_at:
                try:
                    datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
                except ValueError as error:
                    raise ValueError(
                        "CSV line {} has an invalid ISO recorded_at timestamp.".format(
                            line_number
                        )
                    ) from error
            source_type = values.get("source_type") or "manual_csv"
            if source_type not in ("manual_csv", "official_feed"):
                message = (
                    "CSV line {} source_type must be manual_csv or official_feed."
                ).format(line_number)
                raise ValueError(message)

            records.append(
                {
                    "product_id": values["product_id"],
                    "model_id": values["model_id"],
                    "variant_id": values["variant_id"],
                    "title": values["title"],
                    "brand": values.get("brand") or None,
                    "category": values["category"],
                    "website": values["website"],
                    "product_url": values["product_url"],
                    "url": values["product_url"],
                    "price": values.get("price") or None,
                    "rating": values.get("rating") or None,
                    "availability": values.get("availability") or "Unavailable",
                    "image_url": values.get("image_url") or None,
                    "specifications": _read_specifications(
                        values.get("specifications", "")
                    ),
                    "recorded_at": recorded_at or None,
                    "source_type": source_type,
                }
            )
    return records


def export_comparison_csv(
    path: str | Path, rows: Iterable[Mapping[str, Any]]
) -> Path:
    """Write comparison rows to a UTF-8 CSV and return its resolved path."""
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.DictWriter(
            output_file,
            fieldnames=COMPARISON_EXPORT_COLUMNS,
            extrasaction="ignore",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row))
    return output_path.resolve()
