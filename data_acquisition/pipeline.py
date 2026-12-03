"""Run catalog collection, cleaning, validation, SQLite, and vector storage.

The command-line entry point is ``python -m data_acquisition.main``.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from data_acquisition.cleaning.cleaner import (
    clean_products,
    normalize_category,
    normalize_variant_id,
    parse_price,
    validate_products,
)
from data_acquisition.scrapers.amazon_scraper import (
    scrape_products_with_status as scrape_amazon,
)
from data_acquisition.scrapers.croma_scraper import (
    scrape_products_with_status as scrape_croma,
)
from data_acquisition.scrapers.reliance_digital_scraper import (
    scrape_products_with_status as scrape_reliance_digital,
)
from data_acquisition.scrapers.tatacliq_scraper import (
    scrape_products_with_status as scrape_tatacliq,
)
from data_acquisition.scrapers import SCRAPER_REGISTRY
from data_acquisition.scrapers.electronics_config import (
    ELECTRONICS_PRODUCTS,
)
from data_acquisition.scrapers.catalog_config import CATEGORY_CHOICES
from data_acquisition.storage.database import (
    DEFAULT_DB_PATH,
    DatabasePath,
    format_price_comparison,
    get_all_products,
    get_price_comparison,
    save_cleaned_products,
)
from data_acquisition.storage.csv_exchange import (
    export_comparison_csv,
    load_price_csv,
)
from data_acquisition.storage.vector_store import (
    ChromaDBUnavailableError,
    DEFAULT_CHROMA_PATH,
    ChromaPath,
    upsert_product_embeddings,
)


LOGGER = logging.getLogger(__name__)
Scraper = Callable[..., Tuple[List[Dict[str, Any]], Dict[str, Any]]]
STORE_SCRAPERS: Tuple[Tuple[str, Scraper], ...] = (
    ("Reliance Digital", scrape_reliance_digital),
    ("Tata CLiQ Electronics", scrape_tatacliq),
    ("Amazon India Electronics", scrape_amazon),
    ("Croma", scrape_croma),
)
STORE_KEYS_BY_NAME = {
    registration["name"]: store_key
    for store_key, registration in SCRAPER_REGISTRY.items()
}


def run_pipeline(
    limit: int = 1,
    db_path: DatabasePath = DEFAULT_DB_PATH,
    vector_store_path: ChromaPath = DEFAULT_CHROMA_PATH,
    embedding_function: Optional[Any] = None,
    source: Optional[str] = None,
    category: Optional[str] = None,
    csv_input_path: Optional[str | Path] = None,
    csv_export_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Run the pipeline for all stores or a selected store/category."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if source is not None and source not in SCRAPER_REGISTRY and source != "csv":
        raise ValueError(
            "source must be one of: {}, csv".format(
                ", ".join(SCRAPER_REGISTRY)
            )
        )
    if source == "csv" and csv_input_path is None:
        raise ValueError("source='csv' requires csv_input_path.")
    if category is not None:
        category = category.strip().casefold()
        if category not in CATEGORY_CHOICES:
            raise ValueError(
                "category must be one of: {}".format(", ".join(CATEGORY_CHOICES))
            )
    if csv_input_path is not None and csv_export_path is not None:
        if Path(csv_input_path).resolve() == Path(csv_export_path).resolve():
            raise ValueError("CSV input and output paths must be different files.")

    raw_records: List[Dict[str, Any]] = []
    configured_comparison_keys = set()
    checked_at = datetime.now(timezone.utc).isoformat()
    source_statuses: Dict[str, Dict[str, Any]] = {
        website: {
            "status": "not checked",
            "checked_at": None,
            "targets": 0,
            "products": 0,
            "prices_found": 0,
            "blocked_count": 0,
            "request_error_count": 0,
            "attempted_model_ids": [],
            "attempted_products": [],
            "configured_model_ids": [],
            "configured_products": [],
            "selected": source == STORE_KEYS_BY_NAME[website] or source is None,
        }
        for website, _ in STORE_SCRAPERS
    }
    if (
        source in SCRAPER_REGISTRY
        and SCRAPER_REGISTRY[source]["scraper"] is None
    ):
        registration = SCRAPER_REGISTRY[source]
        source_statuses[registration["name"]] = {
            "status": "feed only",
            "checked_at": None,
            "targets": 0,
            "products": 0,
            "prices_found": 0,
            "blocked_count": 0,
            "request_error_count": 0,
            "attempted_model_ids": [],
            "attempted_products": [],
            "configured_model_ids": [],
            "configured_products": [],
            "selected": True,
            "source_type": "manual_csv",
        }
    LOGGER.info(
        "Step 1/6: Collecting products (source=%s, category=%s, limit=%d).",
        source or "all",
        category or "all",
        limit,
    )
    for website, scrape in STORE_SCRAPERS:
        store_key = STORE_KEYS_BY_NAME[website]
        if source == "csv" or (source is not None and source != store_key):
            continue
        LOGGER.info("Scraping up to %d configured product(s) from %s.", limit, website)
        items = [
            item
            for item in ELECTRONICS_PRODUCTS[store_key]
            if category is None or item.get("category", "").casefold() == category
        ]
        configured_model_ids = sorted(
            {
                item["model_id"]
                for item in items
                if isinstance(item.get("model_id"), str)
                and item["model_id"].strip()
            }
        )
        configured_products = []
        for item in items:
            model_id = item.get("model_id")
            if not isinstance(model_id, str) or not model_id.strip():
                continue
            variant_id = normalize_variant_id(item.get("variant_id"))
            configured_products.append(
                {"model_id": model_id.strip(), "variant_id": variant_id}
            )
            configured_comparison_keys.add((model_id.strip(), variant_id))
        if not items:
            LOGGER.info(
                "No configured %s product for %s; skipping that store.",
                category or "electronics",
                website,
            )
            source_statuses[website] = {
                "status": "not configured",
                "checked_at": checked_at,
                "targets": 0,
                "products": 0,
                "prices_found": 0,
                "blocked_count": 0,
                "request_error_count": 0,
                "attempted_model_ids": [],
                "attempted_products": [],
                "configured_model_ids": [],
                "configured_products": [],
                "selected": True,
            }
            continue
        store_records, store_status = scrape(items=items, limit=limit)
        store_status["configured_model_ids"] = configured_model_ids
        store_status["configured_products"] = configured_products
        store_status["selected"] = True
        source_statuses[website] = store_status
        if not isinstance(store_records, list):
            LOGGER.warning(
                "Scraper for %s returned %s instead of a list; ignoring its results.",
                website,
                type(store_records).__name__,
            )
            continue
        raw_records.extend(store_records)

    if csv_input_path is not None:
        imported_records = load_price_csv(csv_input_path)
        if category is not None:
            imported_records = [
                record
                for record in imported_records
                if normalize_category(record.get("category")) == category
            ]
        raw_records.extend(imported_records)
        csv_by_website: Dict[str, List[Dict[str, Any]]] = {}
        for record in imported_records:
            csv_by_website.setdefault(record["website"], []).append(record)
        for website, records in csv_by_website.items():
            price_count = sum(parse_price(record.get("price")) is not None for record in records)
            imported_source_types = {
                record.get("source_type", "manual_csv") for record in records
            }
            imported_products = [
                {
                    "model_id": record["model_id"],
                    "variant_id": normalize_variant_id(record.get("variant_id")),
                }
                for record in records
            ]
            source_statuses[website] = {
                "status": "price found" if price_count else "price unavailable",
                "checked_at": checked_at,
                "targets": len(records),
                "products": len(records),
                "prices_found": price_count,
                "blocked_count": 0,
                "request_error_count": 0,
                "attempted_model_ids": sorted(
                    {
                        record["model_id"]
                        for record in records
                        if record.get("model_id")
                    }
                ),
                "attempted_products": imported_products,
                "configured_model_ids": sorted(
                    {
                        record["model_id"]
                        for record in records
                        if record.get("model_id")
                    }
                ),
                "configured_products": imported_products,
                "selected": True,
                "source_type": (
                    next(iter(imported_source_types))
                    if len(imported_source_types) == 1
                    else "csv_import"
                ),
            }
        LOGGER.info(
            "Loaded %d manually imported listing(s) from %s.",
            len(imported_records),
            csv_input_path,
        )

    LOGGER.info("Step 2/6: Cleaning %d scraped record(s).", len(raw_records))
    cleaned_records = clean_products(raw_records)
    LOGGER.info("Step 3/6: Validating %d cleaned record(s).", len(cleaned_records))
    validated_records = validate_products(cleaned_records)
    LOGGER.info("Step 4/6: Saving %d validated record(s) to SQLite.", len(validated_records))
    saved_count = save_cleaned_products(validated_records, db_path=db_path)
    stored_products = get_all_products(db_path=db_path)
    stored_ids_by_listing = {
        (product["website"], product["product_url"]): product["product_id"]
        for product in stored_products
        if product.get("product_url")
    }
    embedding_records: List[Dict[str, Any]] = []
    for record in validated_records:
        embedding_record = dict(record)
        product_url = record.get("product_url") or record.get("url")
        if product_url:
            stored_id = stored_ids_by_listing.get(
                (record.get("website"), product_url)
            )
            if stored_id is not None:
                embedding_record["product_id"] = stored_id
        embedding_records.append(embedding_record)

    vector_upserted: Optional[int] = None
    vector_store_error: Optional[str] = None
    LOGGER.info(
        "Step 5/6: Generating embeddings and saving them to ChromaDB."
    )
    try:
        vector_upserted = upsert_product_embeddings(
            embedding_records,
            persist_directory=vector_store_path,
            embedding_function=embedding_function,
        )
    except ChromaDBUnavailableError as error:
        vector_store_error = str(error)
        LOGGER.error(
            "SQLite records were saved, but ChromaDB embeddings were not updated: %s",
            error,
        )
    LOGGER.info("Step 6/6: Pipeline stages finished.")
    comparison_keys = sorted(
        configured_comparison_keys
        | {
            (
                record["model_id"],
                normalize_variant_id(record.get("variant_id")),
            )
            for record in validated_records
            if isinstance(record.get("model_id"), str) and record["model_id"].strip()
        },
        key=lambda value: (value[0], value[1] or ""),
    )
    comparisons: List[str] = []
    comparison_rows: List[Dict[str, Any]] = []
    freshness_cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    for model_id, variant_id in comparison_keys:
        latest_rows = get_price_comparison(
            model_id,
            db_path=db_path,
            variant_id=variant_id,
        )
        row_websites = {row["website"] for row in latest_rows}
        model_statuses: Dict[str, Dict[str, Any]] = {}
        for website, status_data in source_statuses.items():
            attempted_products = {
                (
                    product.get("model_id"),
                    normalize_variant_id(product.get("variant_id")),
                )
                for product in status_data.get("attempted_products", [])
            }
            configured_products = {
                (
                    product.get("model_id"),
                    normalize_variant_id(product.get("variant_id")),
                )
                for product in status_data.get("configured_products", [])
            }
            if not status_data.get("selected"):
                status = "not checked"
            elif (model_id, variant_id) in attempted_products:
                status = status_data.get("status", "no listing")
                if website not in row_websites and status in (
                    "price found",
                    "price unavailable",
                ):
                    status = "no listing"
            elif (model_id, variant_id) in configured_products:
                status = "not checked"
            elif website in row_websites:
                status = "not checked"
            else:
                status = "not configured"
            model_statuses[website] = {
                "status": status,
                "checked_at": status_data.get("checked_at"),
            }

        report = format_price_comparison(
            model_id,
            db_path=db_path,
            variant_id=variant_id,
            source_statuses=model_statuses,
        )
        absent_websites = [
            (website, status)
            for website, status in model_statuses.items()
            if website not in row_websites
        ]
        if absent_websites:
            report += "\n" + "\n".join(
                "- {}: {} (checked {})".format(
                    website,
                    status["status"],
                    status.get("checked_at") or "not checked this run",
                )
                for website, status in absent_websites
            )
        comparisons.append(report)

        comparable_prices_by_store: Dict[str, float] = {}
        for row in latest_rows:
            run_status = model_statuses.get(row["website"], {}).get("status")
            try:
                recorded_at = datetime.fromisoformat(
                    str(row["recorded_at"]).replace("Z", "+00:00")
                )
                if recorded_at.tzinfo is None:
                    recorded_at = recorded_at.replace(tzinfo=timezone.utc)
                is_fresh = recorded_at >= freshness_cutoff
            except (TypeError, ValueError):
                is_fresh = False
            if run_status in (
                "blocked",
                "no listing",
                "price unavailable",
                "request error",
            ):
                listing_status = run_status
            elif not is_fresh:
                listing_status = "data outdated"
            elif row.get("price") is None:
                listing_status = "price unavailable"
            else:
                listing_status = "price found"
            comparison_rows.append(
                dict(row, listing_status=listing_status)
            )
            if (
                listing_status == "price found"
                and row.get("availability") == "In Stock"
                and row.get("price") is not None
            ):
                price = float(row["price"])
                current_store_price = comparable_prices_by_store.get(row["website"])
                if current_store_price is None or price < current_store_price:
                    comparable_prices_by_store[row["website"]] = price

        highest_price = (
            max(comparable_prices_by_store.values())
            if len(comparable_prices_by_store) > 1
            else None
        )
        for export_row in comparison_rows:
            if (
                export_row.get("model_id") == model_id
                and export_row.get("variant_id") == variant_id
                and export_row.get("availability") == "In Stock"
                and export_row.get("listing_status") == "price found"
                and highest_price is not None
            ):
                export_row["savings_vs_highest_in_stock"] = round(
                    highest_price - float(export_row["price"]), 2
                )

        for website, status in absent_websites:
            comparison_rows.append(
                {
                    "model_id": model_id,
                    "variant_id": variant_id,
                    "listing_status": status["status"],
                    "website": website,
                    "product_id": "",
                    "title": "",
                    "brand": "",
                    "category": "",
                    "price": "",
                    "availability": "",
                    "recorded_at": status.get("checked_at") or "",
                    "source_type": source_statuses[website].get(
                        "source_type", "scraped"
                    ),
                    "product_url": "",
                    "savings_vs_highest_in_stock": "",
                }
            )

    exported_csv: Optional[str] = None
    if csv_export_path is not None:
        exported_csv = str(export_comparison_csv(csv_export_path, comparison_rows))
        LOGGER.info("Exported comparison CSV to %s.", exported_csv)

    return {
        "raw_count": len(raw_records),
        "source": source or "all",
        "category": category,
        "cleaned_records": cleaned_records,
        "validated_records": validated_records,
        "saved_count": saved_count,
        "vector_upserted": vector_upserted,
        "vector_store_error": vector_store_error,
        "stored_products": stored_products,
        "comparisons": comparisons,
        "comparison_rows": comparison_rows,
        "source_statuses": source_statuses,
        "exported_csv": exported_csv,
    }


def main() -> None:
    """Run one product per store and print SQLite and vector-store status."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
    result = run_pipeline(limit=1)
    print("Validated products:")
    print(json.dumps(result["validated_records"], indent=2, ensure_ascii=False))
    print(
        "Saved {} product listing(s) and price-history snapshot(s).".format(
            result["saved_count"]
        )
    )
    if result["vector_store_error"] is None:
        print(
            "Upserted {} product embedding(s) to ChromaDB.".format(
                result["vector_upserted"]
            )
        )
    else:
        print("ChromaDB step not completed: {}".format(result["vector_store_error"]))
    print("ChromaDB persistent path: {}".format(DEFAULT_CHROMA_PATH))
    print("Stored product rows:")
    print(json.dumps(result["stored_products"], indent=2, ensure_ascii=False))
    for comparison in result["comparisons"]:
        print()
        print(comparison)
    print(
        "\nTo inspect the database in VS Code, install an SQLite viewer extension, "
        "open {}, and browse the products and price_history tables.".format(
            DEFAULT_DB_PATH
        )
    )


if __name__ == "__main__":
    main()
