"""Scraper connectors and catalog-wide retailer registry."""

from typing import Any, Dict

from . import amazon_scraper, croma_scraper, reliance_digital_scraper, tatacliq_scraper
from .catalog_config import CATALOG_PRODUCTS, STORE_CATALOG


_SCRAPER_FUNCTIONS = {
    "amazon": amazon_scraper.scrape_products_with_status,
    "reliance_digital": reliance_digital_scraper.scrape_products_with_status,
    "croma": croma_scraper.scrape_products_with_status,
    "tatacliq": tatacliq_scraper.scrape_products_with_status,
}

SCRAPER_REGISTRY: Dict[str, Dict[str, Any]] = {
    store_key: {
        **store,
        "products": CATALOG_PRODUCTS[store_key],
        "scraper": _SCRAPER_FUNCTIONS.get(store_key),
    }
    for store_key, store in STORE_CATALOG.items()
}

__all__ = ["SCRAPER_REGISTRY"]
