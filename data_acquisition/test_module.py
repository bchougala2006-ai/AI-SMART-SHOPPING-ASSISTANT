# Install dependencies: pip install requests beautifulsoup4 lxml chromadb
"""Verify scraper parsing, cleaning, SQLite history, and ChromaDB search."""

import argparse
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Sequence
from unittest.mock import patch

from bs4 import BeautifulSoup

if not __package__:
    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

from data_acquisition.cleaning.cleaner import clean_products, validate_products
from data_acquisition.scrapers import (
    amazon_scraper,
    croma_scraper,
    reliance_digital_scraper,
    tatacliq_scraper,
)
from data_acquisition.storage.database import (
    create_tables,
    get_all_products,
    get_price_history,
    insert_price_history,
    insert_product,
)
from data_acquisition.storage.vector_store import (
    DEFAULT_CHROMA_PATH,
    get_collection,
    search_similar_products,
    upsert_product_embeddings,
)


SOURCE_CHOICES = ("reliance_digital", "tatacliq", "amazon", "croma")
SCRAPER_MODULES: Dict[str, Any] = {
    "reliance_digital": reliance_digital_scraper,
    "tatacliq": tatacliq_scraper,
    "amazon": amazon_scraper,
    "croma": croma_scraper,
}
TEST_PREFIXES = {
    "reliance_digital": "REL",
    "tatacliq": "CLIQ",
    "amazon": "AMZ",
    "croma": "CROMA",
}
FIXTURE_HTML = """
<!doctype html>
<html>
  <head>
    <meta itemprop="brand" content="HP">
    <link rel="canonical" href="https://example.com/step11-laptop">
  </head>
  <body>
    <h1 id="productTitle">HP Laptop 15 - Step 11 Test</h1>
    <a id="bylineInfo">Visit the HP Store</a>
    <span class="a-price"><span class="a-offscreen">₹52,999</span></span>
    <span class="price">₹52,999</span>
    <span class="new-price">₹52,999</span>
    <span class="rating">4.5 out of 5</span>
    <span class="a-icon-alt">4.5 out of 5 stars</span>
    <div id="availability">In Stock</div>
    <img id="landingImage" src="https://example.com/step11-laptop.jpg">
  </body>
</html>
"""


def _report(number: int, message: str) -> None:
    """Print one successful numbered verification check."""
    print("[PASS] {}/10 {}".format(number, message))


def _scrape_fixture(source: str) -> Dict[str, Any]:
    """Run a store scraper against known HTML without making a network request."""
    scraper_module = SCRAPER_MODULES[source]
    target = {
        "product_id": "{}_STEP11_FIXTURE".format(TEST_PREFIXES[source]),
        "model_id": "step11-hp-laptop",
        "url": "https://example.com/step11-laptop",
        "brand": "HP",
        "category": "laptop",
    }
    soup = BeautifulSoup(FIXTURE_HTML, "lxml")
    with patch.object(scraper_module, "get_page", return_value=soup):
        records = scraper_module.scrape_products(items=[target], limit=1)
    if len(records) != 1:
        raise AssertionError(
            "{} scraper did not return one fixture product.".format(source)
        )
    return records[0]


def run_verification() -> None:
    """Run the ten offline checks, cleaning the temporary vector test record."""
    fixture_records = {
        source: _scrape_fixture(source) for source in SOURCE_CHOICES
    }
    sample = fixture_records["amazon"]
    _report(1, "all four scraper modules parsed a product from fixture HTML")

    assert sample["title"] == "HP Laptop 15 - Step 11 Test"
    _report(2, "product title was extracted and cleaned")

    assert isinstance(sample["price"], (int, float))
    assert not isinstance(sample["price"], bool) and sample["price"] == 52999.0
    _report(3, "price is numeric and normalized")

    assert isinstance(sample["rating"], float) and sample["rating"] == 4.5
    _report(4, "rating was extracted as a decimal")

    missing_price = clean_products(
        [dict(sample, price=None, availability="In Stock")]
    )
    validated_missing_price = validate_products(missing_price)
    assert len(validated_missing_price) == 1
    assert validated_missing_price[0]["price"] is None
    assert validated_missing_price[0]["availability"] == "Unavailable"
    _report(5, "missing price stays None and availability becomes Unavailable")

    second_store = dict(
        sample,
        product_id="OTHER_STEP11_FIXTURE",
        website="Other Store",
    )
    deduplicated = clean_products(
        [sample, dict(sample), second_store]
    )
    assert len(deduplicated) == 2
    assert {record["website"] for record in deduplicated} == {
        sample["website"],
        "Other Store",
    }
    _report(6, "same-store duplicates are removed; another store stays distinct")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="electronics_step11_") as temp_dir:
        database_path = Path(temp_dir) / "verification.sqlite3"
        create_tables(db_path=database_path)
        product_id = insert_product(sample, db_path=database_path)
        assert product_id.startswith("AMZ_")
        database_record = dict(sample, product_id=product_id)
        insert_price_history(database_record, db_path=database_path)

        stored_products = get_all_products(db_path=database_path)
        assert len(stored_products) == 1
        assert stored_products[0]["product_id"] == product_id
        _report(7, "SQLite stored the product listing")

        price_history = get_price_history(product_id, db_path=database_path)
        assert len(price_history) == 1
        assert price_history[0]["price"] == 52999.0
        assert price_history[0]["recorded_at"]
        _report(8, "SQLite stored a price-history snapshot")

    vector_test_id = "AMZ_STEP11_TEST_{}".format(uuid.uuid4().hex)
    vector_model_id = "step11-test-{}".format(uuid.uuid4().hex)
    vector_record = dict(
        sample,
        product_id=vector_test_id,
        model_id=vector_model_id,
        website="Amazon India Electronics",
        specifications={"RAM": "16GB", "Storage": "512GB SSD"},
    )
    collection = get_collection()
    try:
        upserted = upsert_product_embeddings([vector_record], collection=collection)
        assert upserted == 1
        stored_vector = collection.get(
            ids=[vector_test_id],
            include=["documents", "metadatas"],
        )
        assert stored_vector["ids"] == [vector_test_id]
        assert "RAM: 16GB" in stored_vector["documents"][0]
        assert "price" not in stored_vector["metadatas"][0]
        assert "rating" not in stored_vector["metadatas"][0]
        _report(9, "ChromaDB stored the product embedding and non-price metadata")

        matches = search_similar_products(
            "HP laptop with 16GB RAM and 512GB SSD",
            n_results=1,
            collection=collection,
            where={"model_id": vector_model_id},
        )
        assert len(matches) == 1
        assert matches[0]["product_id"] == vector_test_id
        assert "HP Laptop" in matches[0]["document"]
        _report(10, "similarity search returned the matching product")
    finally:
        collection.delete(ids=[vector_test_id])

    print("All 10 offline verification checks passed.")


def _run_live_check(source: str) -> None:
    """Attempt one real scrape and report site access separately from offline checks."""
    records = SCRAPER_MODULES[source].scrape_products(limit=1)
    if not records:
        print(
            "[LIVE BLOCKED/NO DATA] {} returned no usable product. "
            "Offline checks still verify the scraper parser and pipeline."
            .format(source)
        )
        return
    record = records[0]
    print(
        "[LIVE PASS] {} returned a product: title={!r}, price={!r}, rating={!r}"
        .format(source, record.get("title"), record.get("price"), record.get("rating"))
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run offline checks and optionally try a live retailer scrape."""
    parser = argparse.ArgumentParser(
        description="Run ten deterministic acquisition-module verification checks."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Also request one real configured product from the selected retailer.",
    )
    parser.add_argument(
        "--source",
        choices=SOURCE_CHOICES,
        default="amazon",
        help="Retailer to try with --live (default: amazon).",
    )
    args = parser.parse_args(argv)

    print("Running offline verification checks.")
    run_verification()
    if args.live:
        print("\nTrying one live product from {}.".format(args.source))
        _run_live_check(args.source)
    print("ChromaDB persistent collection: {}".format(DEFAULT_CHROMA_PATH))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
