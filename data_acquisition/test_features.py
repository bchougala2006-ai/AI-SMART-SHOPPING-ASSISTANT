"""Focused tests for retailer status, variant matching, and CSV workflows."""

import csv
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from bs4 import BeautifulSoup

from data_acquisition import main as main_module
from data_acquisition.cleaning.cleaner import (
    clean_products,
    normalize_brand,
    normalize_category,
    validate_products,
)
from data_acquisition.scrapers import amazon_scraper
from data_acquisition.scrapers import SCRAPER_REGISTRY
from data_acquisition.scrapers.scraper_utils import (
    WINDOWS_BROWSER_PATHS,
    PageFetchResult,
    render_page,
)
from data_acquisition.storage.csv_exchange import (
    export_comparison_csv,
    load_price_csv,
)
from data_acquisition.storage.database import (
    create_tables,
    format_price_comparison,
    get_all_products,
    get_price_comparison,
    get_price_history,
    save_cleaned_products,
)
from data_acquisition.storage.vector_store import (
    _store_scoped_id,
    build_product_document,
)
from data_acquisition.pipeline import run_pipeline


class CatalogValidationTests(unittest.TestCase):
    def test_generic_store_landing_page_is_rejected(self) -> None:
        generic_page = {
            "product_id": "CLIQ_P003",
            "title": (
                "Online Fashion & Lifestyle Shopping for Women, Men & Kids "
                "in India - Tata CLiQ"
            ),
            "brand": "Sony",
            "price": None,
            "rating": None,
            "availability": "Unavailable",
            "image_url": "https://www.tatacliq.com/src/trustFrame.png",
            "url": "https://www.tatacliq.com/product/example",
            "website": "Tata CLiQ Electronics",
            "category": "earbuds",
            "source_type": "scraped",
        }
        self.assertEqual(validate_products(clean_products([generic_page])), [])
        croma_landing_page = dict(
            generic_page,
            product_id="CROMA_LANDING",
            title="Online Electronics Shopping in India - Croma",
            website="Croma",
        )
        self.assertEqual(
            validate_products(clean_products([croma_landing_page])),
            [],
        )

    def test_real_product_without_price_is_not_rejected_as_generic(self) -> None:
        product = {
            "product_id": "CLIQ_TEST",
            "title": "Sony WF-C510 Wireless Earbuds",
            "brand": "Sony",
            "price": None,
            "rating": None,
            "availability": "Unavailable",
            "url": "https://www.tatacliq.com/product/sony-wf-c510",
            "website": "Tata CLiQ Electronics",
            "category": "earbuds",
        }
        validated = validate_products(clean_products([product]))
        self.assertEqual(len(validated), 1)
        self.assertIsNone(validated[0]["price"])
        self.assertEqual(validated[0]["availability"], "Unavailable")

    def test_catalog_categories_brands_and_specs_are_preserved(self) -> None:
        self.assertEqual(normalize_category("beauty_skincare"), "beauty_skincare")
        self.assertEqual(normalize_category("smartphones"), "smartphones")
        self.assertEqual(normalize_category("footwear"), "footwear")
        self.assertEqual(normalize_brand("mamaearth"), "Mamaearth")

        product = {
            "product_id": "MAM_TEST",
            "title": "Mamaearth Vitamin C Face Serum",
            "brand": "mamaearth",
            "price": "₹499",
            "availability": "In Stock",
            "url": "https://example.com/serum",
            "website": "Mamaearth",
            "category": "beauty_skincare",
            "specifications": {
                "skin_type": "all",
                "ingredients": "Vitamin C",
            },
        }
        cleaned = validate_products(clean_products([product]))[0]
        document = build_product_document(cleaned)
        self.assertIn("skin_type: all", document)
        self.assertIn("ingredients: Vitamin C", document)
        with tempfile.TemporaryDirectory(prefix="catalog_specs_test_") as folder:
            database_path = Path(folder) / "catalog.sqlite3"
            self.assertEqual(save_cleaned_products([cleaned], database_path), 1)
            stored = get_all_products(db_path=database_path)[0]
            self.assertEqual(
                json.loads(stored["specifications"]),
                product["specifications"],
            )

    def test_registry_lists_all_sources_and_only_known_live_connectors(self) -> None:
        self.assertEqual(
            set(SCRAPER_REGISTRY),
            {
                "amazon",
                "flipkart",
                "meesho",
                "reliance_digital",
                "croma",
                "tatacliq",
                "myntra",
                "ajio",
                "nykaa",
                "purplle",
                "mamaearth",
                "tira",
            },
        )
        self.assertIsNotNone(SCRAPER_REGISTRY["amazon"]["scraper"])
        self.assertIsNone(SCRAPER_REGISTRY["flipkart"]["scraper"])

    def test_flipkart_prefix_uses_new_id_and_preserves_legacy_prefix(self) -> None:
        self.assertEqual(_store_scoped_id("P001", "Flipkart"), "FLK_P001")
        self.assertEqual(_store_scoped_id("FLIP_P001", "Flipkart"), "FLIP_P001")
        for registration in SCRAPER_REGISTRY.values():
            self.assertTrue(
                _store_scoped_id("P001", registration["name"]).startswith(
                    registration["prefix"] + "_"
                )
            )
        products = [
            {
                "product_id": "P001",
                "title": "Sample Cotton Shirt",
                "website": "Flipkart",
                "category": "clothing",
                "url": "https://example.com/shirt",
            },
            {
                "product_id": "FLIP_P002",
                "title": "Legacy Prefix Shoes",
                "website": "Flipkart",
                "category": "footwear",
                "url": "https://example.com/shoes",
            },
        ]
        with tempfile.TemporaryDirectory(prefix="store_prefix_test_") as folder:
            database_path = Path(folder) / "prefixes.sqlite3"
            save_cleaned_products(
                validate_products(clean_products(products)),
                database_path,
            )
            stored_ids = {
                item["product_id"] for item in get_all_products(db_path=database_path)
            }
        self.assertEqual(stored_ids, {"FLK_P001", "FLIP_P002"})


class ConsoleEncodingTests(unittest.TestCase):
    def test_main_reconfigures_stdout_and_stderr_to_utf8(self) -> None:
        stdout = Mock()
        stderr = Mock()
        empty_result = {
            "source": "csv",
            "category": None,
            "raw_count": 0,
            "cleaned_records": [],
            "validated_records": [],
            "saved_count": 0,
            "vector_store_error": None,
            "vector_upserted": 0,
            "source_statuses": {},
            "comparisons": [],
            "exported_csv": None,
        }
        with (
            patch.object(main_module.sys, "stdout", stdout),
            patch.object(main_module.sys, "stderr", stderr),
            patch.object(main_module, "run_pipeline", return_value=empty_result),
            patch("builtins.print"),
        ):
            exit_code = main_module.main(
                ["--source", "csv", "--csv-input", "unused.csv"]
            )

        self.assertEqual(exit_code, 0)
        stdout.reconfigure.assert_called_once_with(encoding="utf-8")
        stderr.reconfigure.assert_called_once_with(encoding="utf-8")


class PlaywrightFetchTests(unittest.TestCase):
    def _render_with_status(
        self, status_code: int, missing_executable: bool = False
    ) -> tuple[PageFetchResult, Mock, Mock, Mock]:
        html = '<h1 class="product-title">Example Earbuds</h1><p>₹1,499</p>'
        browser = Mock()
        page = Mock()
        page.goto.return_value = Mock(status=status_code)
        page.content.return_value = html
        context = Mock()
        context.new_page.return_value = page
        browser.new_context.return_value = context
        playwright = Mock()
        manager = MagicMock()
        manager.__enter__ = Mock(return_value=playwright)
        manager.__exit__ = Mock(return_value=False)

        class FakePlaywrightError(Exception):
            pass

        class FakePlaywrightTimeoutError(FakePlaywrightError):
            pass

        launch = playwright.chromium.launch
        launch.return_value = browser
        if missing_executable:
            launch.side_effect = [
                FakePlaywrightError("Executable doesn't exist at bundled path"),
                browser,
            ]

        package = types.ModuleType("playwright")
        package.__path__ = []
        api = types.ModuleType("playwright.sync_api")
        api.Error = FakePlaywrightError
        api.TimeoutError = FakePlaywrightTimeoutError
        api.sync_playwright = Mock(return_value=manager)
        with patch.dict(sys.modules, {"playwright": package, "playwright.sync_api": api}):
            if missing_executable:
                with patch(
                    "data_acquisition.scrapers.scraper_utils.os.path.isfile",
                    return_value=True,
                ):
                    result = render_page(
                        "https://example.com/product",
                        "Example Store",
                        [".product-title"],
                        headless=False,
                    )
            else:
                result = render_page(
                    "https://example.com/product",
                    "Example Store",
                    [".product-title"],
                    headless=False,
                )
        return result, browser, page, launch

    def test_rendered_html_waits_for_selector_and_returns_soup(self) -> None:
        result, browser, page, _ = self._render_with_status(200)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.http_status, 200)
        self.assertEqual(
            result.soup.select_one(".product-title").get_text(strip=True),
            "Example Earbuds",
        )
        page.wait_for_selector.assert_called_once_with(
            ".product-title",
            state="attached",
            timeout=8000,
        )
        browser.close.assert_called_once()

    def test_rendered_fetch_preserves_blocked_status(self) -> None:
        result, browser, page, _ = self._render_with_status(403)
        self.assertIsNone(result.soup)
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.http_status, 403)
        page.content.assert_not_called()
        browser.close.assert_called_once()

    def test_missing_bundled_browser_falls_back_to_first_local_path(self) -> None:
        result, browser, _, launch = self._render_with_status(
            200,
            missing_executable=True,
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(launch.call_count, 2)
        self.assertEqual(
            launch.call_args_list[0].kwargs,
            {"headless": False},
        )
        self.assertEqual(
            launch.call_args_list[1].kwargs,
            {
                "headless": False,
                "executable_path": WINDOWS_BROWSER_PATHS[0],
            },
        )
        browser.close.assert_called_once()


class CSVAndComparisonTests(unittest.TestCase):
    def test_pipeline_reports_registry_only_store_as_feed_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="feed_only_pipeline_test_") as folder:
            result = run_pipeline(
                limit=1,
                db_path=Path(folder) / "pipeline.sqlite3",
                vector_store_path=Path(folder) / "chroma",
                source="myntra",
            )
        self.assertEqual(result["raw_count"], 0)
        self.assertEqual(result["source_statuses"]["Myntra"]["status"], "feed only")

    def test_csv_import_persists_manual_source_and_exports_comparison(self) -> None:
        with tempfile.TemporaryDirectory(prefix="electronics_csv_test_") as folder:
            root = Path(folder)
            input_path = root / "prices.csv"
            with input_path.open("w", encoding="utf-8", newline="") as output_file:
                writer = csv.DictWriter(
                    output_file,
                    fieldnames=[
                        "product_id",
                        "model_id",
                        "variant_id",
                        "title",
                        "brand",
                        "category",
                        "website",
                        "product_url",
                        "price",
                        "availability",
                        "specifications",
                    ],
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "product_id": "FLIP_P001",
                        "model_id": "sample-earbuds",
                        "variant_id": "black",
                        "title": "Sample Earbuds Black",
                        "brand": "Sony",
                        "category": "earbuds",
                        "website": "Flipkart",
                        "product_url": "https://www.flipkart.com/sample-earbuds",
                        "price": "₹4,999",
                        "availability": "In Stock",
                        "specifications": '{"color": "Black"}',
                    }
                )

            imported = load_price_csv(input_path)
            self.assertEqual(imported[0]["source_type"], "manual_csv")
            self.assertEqual(imported[0]["variant_id"], "black")
            self.assertEqual(imported[0]["specifications"], {"color": "Black"})

            scraped = {
                "product_id": "AMZ_P001",
                "model_id": "sample-earbuds",
                "variant_id": "black",
                "title": "Sample Earbuds Black",
                "brand": "Sony",
                "category": "earbuds",
                "website": "Amazon India Electronics",
                "url": "https://www.amazon.in/dp/example",
                "price": 5499,
                "availability": "In Stock",
                "source_type": "scraped",
            }
            records = validate_products(clean_products(imported + [scraped]))
            database_path = root / "prices.sqlite3"
            self.assertEqual(save_cleaned_products(records, database_path), 2)

            exact_variant = get_price_comparison(
                "sample-earbuds",
                db_path=database_path,
                variant_id="black",
            )
            self.assertEqual(len(exact_variant), 2)
            report = format_price_comparison(
                "sample-earbuds",
                db_path=database_path,
                variant_id="black",
            )
            self.assertIn("Lowest fresh in-stock price: ₹4,999.00", report)
            self.assertIn("Potential savings across stores: ₹500.00", report)
            self.assertIn("[manual CSV]", report)
            self.assertIn("https://www.flipkart.com/sample-earbuds", report)

            different_variant = dict(scraped)
            different_variant.update(
                {
                    "product_id": "AMZ_P002",
                    "variant_id": "white",
                    "url": "https://www.amazon.in/dp/example-white",
                    "price": 4999,
                }
            )
            save_cleaned_products(
                validate_products(clean_products([different_variant])),
                database_path,
            )
            self.assertEqual(
                len(
                    get_price_comparison(
                        "sample-earbuds",
                        db_path=database_path,
                        variant_id="black",
                    )
                ),
                2,
            )

            export_path = root / "comparison.csv"
            export_comparison_csv(
                export_path,
                [dict(exact_variant[0], listing_status="price found")],
            )
            with export_path.open("r", encoding="utf-8-sig", newline="") as input_file:
                exported = list(csv.DictReader(input_file))
            self.assertEqual(exported[0]["listing_status"], "price found")
            self.assertEqual(exported[0]["variant_id"], "black")

    def test_old_prices_are_marked_outdated_and_not_recommended(self) -> None:
        with tempfile.TemporaryDirectory(prefix="electronics_stale_test_") as folder:
            record = {
                "product_id": "AMZ_OLD",
                "model_id": "old-laptop",
                "variant_id": "16gb-512gb",
                "title": "Sample Laptop",
                "brand": "HP",
                "category": "laptop",
                "website": "Amazon India Electronics",
                "url": "https://www.amazon.in/dp/old",
                "price": 50000,
                "availability": "In Stock",
                "recorded_at": "2020-01-01T00:00:00+00:00",
            }
            database_path = Path(folder) / "stale.sqlite3"
            save_cleaned_products(
                validate_products(clean_products([record])),
                database_path,
            )
            report = format_price_comparison(
                "old-laptop",
                db_path=database_path,
                variant_id="16gb-512gb",
            )
            self.assertIn("data outdated", report)
            self.assertIn("No fresh in-stock prices", report)

    def test_existing_database_migrates_without_losing_price_history(self) -> None:
        with tempfile.TemporaryDirectory(prefix="electronics_migration_test_") as folder:
            database_path = Path(folder) / "legacy.sqlite3"
            connection = sqlite3.connect(database_path)
            connection.executescript(
                """
                CREATE TABLE products (
                    product_id TEXT PRIMARY KEY,
                    title TEXT,
                    brand TEXT,
                    model_id TEXT,
                    category TEXT,
                    specifications TEXT,
                    image_url TEXT,
                    product_url TEXT,
                    website TEXT NOT NULL,
                    UNIQUE (website, product_url)
                );
                CREATE TABLE price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    price REAL,
                    rating REAL,
                    availability TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                INSERT INTO products VALUES (
                    'AMZ_OLD_SCHEMA', 'Old Laptop', 'HP', 'old-laptop',
                    'laptop', NULL, NULL, 'https://example.com/old',
                    'Amazon India Electronics'
                );
                INSERT INTO price_history (
                    product_id, price, rating, availability, recorded_at
                ) VALUES (
                    'AMZ_OLD_SCHEMA', 40000, 4.0, 'In Stock',
                    '2020-01-01T00:00:00+00:00'
                );
                """
            )
            connection.close()

            create_tables(db_path=database_path)
            product = get_all_products(db_path=database_path)[0]
            history = get_price_history("AMZ_OLD_SCHEMA", db_path=database_path)[0]
            self.assertIsNone(product["variant_id"])
            self.assertEqual(product["source_type"], "scraped")
            self.assertEqual(history["source_type"], "scraped")
            self.assertEqual(history["price"], 40000)

    def test_scraper_status_reports_http_access_block(self) -> None:
        target = {
            "product_id": "AMZ_STATUS",
            "model_id": "status-test",
            "variant_id": "black",
            "url": "https://example.com/product",
            "category": "earbuds",
        }
        blocked = PageFetchResult(None, "blocked", 403, "HTTP 403")
        with patch.object(amazon_scraper, "_fetch_page_result", return_value=blocked):
            records, status = amazon_scraper.scrape_products_with_status(
                items=[target],
                limit=1,
            )
        self.assertEqual(records, [])
        self.assertEqual(status["status"], "blocked")
        self.assertEqual(status["blocked_count"], 1)

    def test_scraper_status_reports_price_from_a_successful_page(self) -> None:
        html = """
        <h1 id="productTitle">Sony Sample Earbuds Black</h1>
        <span class="a-price"><span class="a-offscreen">₹4,999</span></span>
        <span class="a-icon-alt">4.5 out of 5 stars</span>
        <div id="availability">In Stock</div>
        <img id="landingImage" src="https://example.com/earbuds.jpg">
        """
        target = {
            "product_id": "AMZ_STATUS",
            "model_id": "status-test",
            "variant_id": "black",
            "url": "https://example.com/product",
            "category": "earbuds",
        }
        page = BeautifulSoup(html, "lxml")
        fetched = PageFetchResult(page, "ok", 200, None)
        with patch.object(amazon_scraper, "_fetch_page_result", return_value=fetched):
            records, status = amazon_scraper.scrape_products_with_status(
                items=[target],
                limit=1,
            )
        self.assertEqual(len(records), 1)
        self.assertEqual(status["status"], "price found")
        self.assertEqual(status["prices_found"], 1)
        self.assertEqual(records[0]["variant_id"], "black")

    def test_pipeline_combines_csv_and_reports_partial_store_coverage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="electronics_pipeline_test_") as folder:
            root = Path(folder)
            csv_path = root / "prices.csv"
            csv_path.write_text(
                "product_id,model_id,variant_id,title,brand,category,website,"
                "product_url,price,availability\n"
                "FLIP_P001,oneplus-nord-buds-3r,ash-black,"
                "OnePlus Nord Buds 3R Ash Black,OnePlus,earbuds,Flipkart,"
                "https://www.flipkart.com/sample,1499,In Stock\n",
                encoding="utf-8",
            )
            amazon_record = {
                "product_id": "AMZ_PIPELINE",
                "model_id": "oneplus-nord-buds-3r",
                "variant_id": "ash-black",
                "title": "OnePlus Nord Buds 3R Ash Black",
                "brand": "OnePlus",
                "category": "earbuds",
                "website": "Amazon India Electronics",
                "url": "https://www.amazon.in/dp/sample",
                "price": 1799,
                "availability": "In Stock",
            }
            success = (
                [amazon_record],
                {
                    "status": "price found",
                    "checked_at": "2026-12-02T00:00:00+00:00",
                    "targets": 1,
                    "products": 1,
                    "prices_found": 1,
                    "blocked_count": 0,
                    "request_error_count": 0,
                    "attempted_model_ids": ["oneplus-nord-buds-3r"],
                    "attempted_products": [
                        {
                            "model_id": "oneplus-nord-buds-3r",
                            "variant_id": "ash-black",
                        }
                    ],
                },
            )
            blocked = (
                [],
                {
                    "status": "blocked",
                    "checked_at": "2026-12-02T00:00:00+00:00",
                    "targets": 1,
                    "products": 0,
                    "prices_found": 0,
                    "blocked_count": 1,
                    "request_error_count": 0,
                    "attempted_model_ids": ["oneplus-nord-buds-3r"],
                    "attempted_products": [
                        {
                            "model_id": "oneplus-nord-buds-3r",
                            "variant_id": "ash-black",
                        }
                    ],
                },
            )
            no_listing = (
                [],
                {
                    "status": "no listing",
                    "checked_at": "2026-12-02T00:00:00+00:00",
                    "targets": 1,
                    "products": 0,
                    "prices_found": 0,
                    "blocked_count": 0,
                    "request_error_count": 0,
                    "attempted_model_ids": ["sony-wf-c510"],
                    "attempted_products": [
                        {"model_id": "sony-wf-c510", "variant_id": None}
                    ],
                },
            )
            fake_scrapers = (
                ("Reliance Digital", Mock(return_value=blocked)),
                ("Tata CLiQ Electronics", Mock(return_value=no_listing)),
                ("Amazon India Electronics", Mock(return_value=success)),
                ("Croma", Mock(return_value=blocked)),
            )
            with (
                patch("data_acquisition.pipeline.STORE_SCRAPERS", fake_scrapers),
                patch(
                    "data_acquisition.pipeline.upsert_product_embeddings",
                    return_value=2,
                ),
            ):
                result = run_pipeline(
                    limit=1,
                    db_path=root / "pipeline.sqlite3",
                    vector_store_path=root / "unused_chroma",
                    source=None,
                    category=None,
                    csv_input_path=csv_path,
                    csv_export_path=root / "comparison.csv",
                )

            self.assertEqual(result["saved_count"], 2)
            self.assertEqual(result["source_statuses"]["Reliance Digital"]["status"], "blocked")
            self.assertEqual(result["source_statuses"]["Croma"]["status"], "blocked")
            oneplus_rows = [
                row
                for row in result["comparison_rows"]
                if row["model_id"] == "oneplus-nord-buds-3r"
            ]
            self.assertEqual(len(oneplus_rows), 5)
            oneplus_report = next(
                report
                for report in result["comparisons"]
                if "oneplus-nord-buds-3r" in report
            )
            self.assertIn("Lowest fresh in-stock price: ₹1,499.00", oneplus_report)
            self.assertIn("- Croma: blocked", oneplus_report)
            self.assertTrue(Path(result["exported_csv"]).is_file())

            forbidden_scrapers = tuple(
                (website, Mock(side_effect=AssertionError("CSV-only run scraped a site")))
                for website, _ in fake_scrapers
            )
            with (
                patch(
                    "data_acquisition.pipeline.STORE_SCRAPERS",
                    forbidden_scrapers,
                ),
                patch(
                    "data_acquisition.pipeline.upsert_product_embeddings",
                    return_value=1,
                ),
            ):
                csv_only_result = run_pipeline(
                    limit=1,
                    db_path=root / "csv_only.sqlite3",
                    vector_store_path=root / "unused_chroma",
                    source="csv",
                    csv_input_path=csv_path,
                )
            self.assertEqual(csv_only_result["raw_count"], 1)
            self.assertEqual(csv_only_result["saved_count"], 1)
            self.assertEqual(
                csv_only_result["source_statuses"]["Amazon India Electronics"][
                    "status"
                ],
                "not checked",
            )


if __name__ == "__main__":
    unittest.main()
