# Install dependencies: pip install requests beautifulsoup4 lxml chromadb
"""Command-line entry point for the electronics price comparison pipeline."""

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional, Sequence


if __package__:
    from .pipeline import run_pipeline
    from .scrapers import SCRAPER_REGISTRY
    from .scrapers.catalog_config import CATEGORY_CHOICES
    from .storage.database import DEFAULT_DB_PATH
    from .storage.vector_store import DEFAULT_CHROMA_PATH
else:
    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from data_acquisition.pipeline import run_pipeline
    from data_acquisition.scrapers import SCRAPER_REGISTRY
    from data_acquisition.scrapers.catalog_config import CATEGORY_CHOICES
    from data_acquisition.storage.database import DEFAULT_DB_PATH
    from data_acquisition.storage.vector_store import DEFAULT_CHROMA_PATH


SOURCE_CHOICES = ("all", "csv") + tuple(SCRAPER_REGISTRY)
LOGGER = logging.getLogger(__name__)


def _configure_console_encoding() -> None:
    """Best-effort UTF-8 configuration for interactive and redirected output."""
    for stream_name, stream in (("stdout", sys.stdout), ("stderr", sys.stderr)):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError) as error:
            LOGGER.warning(
                "Could not configure %s for UTF-8 output: %s",
                stream_name,
                error,
            )


def _positive_int(value: str) -> int:
    """Parse a positive --limit argument."""
    try:
        limit = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("limit must be a positive integer") from error
    if limit < 1:
        raise argparse.ArgumentTypeError("limit must be at least 1")
    return limit


def create_argument_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for source, category, and per-store product limit."""
    parser = argparse.ArgumentParser(
        description="Scrape, validate, store, and index catalog products."
    )
    parser.add_argument(
        "--limit",
        type=_positive_int,
        default=1,
        help="Maximum configured products per selected store (default: 1).",
    )
    parser.add_argument(
        "--source",
        choices=SOURCE_CHOICES,
        default="amazon",
        help=(
            "Retailer key (default: amazon), 'all' configured scrapers, or "
            "'csv' to run only an imported CSV. Some registry entries are "
            "feed/CSV-only."
        ),
    )
    parser.add_argument(
        "--category",
        choices=CATEGORY_CHOICES,
        default=None,
        help="Only include configured products or CSV rows in this catalog category.",
    )
    parser.add_argument(
        "--csv-input",
        default=None,
        metavar="PATH",
        help=(
            "Import retailer-approved or manually collected prices from CSV. "
            "Rows are added to the selected scraper run."
        ),
    )
    parser.add_argument(
        "--export-csv",
        default=None,
        metavar="PATH",
        help="Write comparison listings and retailer statuses to a CSV file.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the full pipeline and print stage counts and price comparisons."""
    _configure_console_encoding()
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s:%(name)s:%(message)s",
    )
    parser = create_argument_parser()
    args = parser.parse_args(argv)
    if args.source == "csv" and args.csv_input is None:
        parser.error("--source csv requires --csv-input.")
    selected_source = None if args.source == "all" else args.source
    LOGGER.info(
        "Starting catalog pipeline: source=%s, category=%s, limit=%d per store.",
        args.source,
        args.category or "all",
        args.limit,
    )

    result = run_pipeline(
        limit=args.limit,
        source=selected_source,
        category=args.category,
        csv_input_path=args.csv_input,
        csv_export_path=args.export_csv,
    )

    print("\nPipeline summary")
    print("Source: {}".format(result["source"]))
    print("Category: {}".format(result["category"] or "all"))
    print("Scraped records: {}".format(result["raw_count"]))
    print("Cleaned records: {}".format(len(result["cleaned_records"])))
    print("Validated records: {}".format(len(result["validated_records"])))
    print("SQLite listings and price snapshots saved: {}".format(result["saved_count"]))
    if result["vector_store_error"] is None:
        print("ChromaDB embeddings upserted: {}".format(result["vector_upserted"]))
    else:
        LOGGER.error("ChromaDB step did not complete: %s", result["vector_store_error"])
        print("ChromaDB step did not complete: {}".format(result["vector_store_error"]))
    print("SQLite database: {}".format(DEFAULT_DB_PATH))
    print("ChromaDB persistent path: {}".format(DEFAULT_CHROMA_PATH))
    print("\nRetailer status")
    for website, status in result["source_statuses"].items():
        counts = "{}/{} price(s), {} blocked, {} request error(s)".format(
            status.get("prices_found", 0),
            status.get("targets", 0),
            status.get("blocked_count", 0),
            status.get("request_error_count", 0),
        )
        print(
            "- {}: {} ({}, checked {})".format(
                website,
                status.get("status", "not checked"),
                counts,
                status.get("checked_at") or "not checked this run",
            )
        )
    for comparison in result["comparisons"]:
        print()
        print(comparison)
    if result["exported_csv"] is not None:
        print("\nComparison CSV: {}".format(result["exported_csv"]))
    LOGGER.info("Electronics pipeline finished.")
    return 1 if result["vector_store_error"] is not None else 0


if __name__ == "__main__":
    raise SystemExit(main())
