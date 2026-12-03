# Install dependencies: pip install requests beautifulsoup4 lxml playwright
# Install a browser once: playwright install chromium
"""Reliance Digital product scraper."""

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from bs4 import BeautifulSoup, Tag

if __package__:
    from .electronics_config import (
        CATEGORY_CHOICES,
        ELECTRONICS_PRODUCTS,
        KNOWN_BRANDS,
        STORE_CONFIGS,
    )
    from .scraper_utils import (
        extract_availability_value,
        extract_brand_value,
        extract_image_url,
        extract_price_value,
        extract_rating_value,
        extract_title_value,
        PageFetchResult,
        render_page,
        safe_extract,
        scrape_items,
    )
else:
    from electronics_config import CATEGORY_CHOICES, ELECTRONICS_PRODUCTS, KNOWN_BRANDS, STORE_CONFIGS
    from scraper_utils import (
        extract_availability_value,
        extract_brand_value,
        extract_image_url,
        extract_price_value,
        extract_rating_value,
        extract_title_value,
        PageFetchResult,
        render_page,
        safe_extract,
        scrape_items,
    )


STORE_KEY = "reliance_digital"
SoupNode = Union[BeautifulSoup, Tag]


def get_page(url: str, headless: bool = True) -> Optional[BeautifulSoup]:
    """Return rendered product HTML when the retailer permits browser access.

    Set ``headless=False`` for an interactive debugging run. A 403 or other
    access-control response remains blocked and is not retried or bypassed.
    """
    return render_page(
        url,
        STORE_CONFIGS[STORE_KEY]["name"],
        STORE_CONFIGS[STORE_KEY]["title"],
        headless=headless,
    ).soup


def _fetch_page_result(url: str, headless: bool = True) -> PageFetchResult:
    """Fetch a page while retaining the outcome for the CLI source report."""
    return render_page(
        url,
        STORE_CONFIGS[STORE_KEY]["name"],
        STORE_CONFIGS[STORE_KEY]["title"],
        headless=headless,
    )


def extract_title(soup: SoupNode) -> Optional[str]:
    """Extract and clean a product title using Reliance Digital selectors."""
    return safe_extract(
        "title",
        extract_title_value,
        soup,
        STORE_CONFIGS[STORE_KEY]["title"],
        default=None,
    )


def extract_brand(soup: SoupNode, title: str = "") -> Optional[str]:
    """Extract brand metadata or infer a known brand from the title."""
    return safe_extract(
        "brand",
        extract_brand_value,
        soup,
        title,
        STORE_CONFIGS[STORE_KEY]["brand"],
        KNOWN_BRANDS,
        default=None,
    )


def extract_price(soup: SoupNode) -> Optional[float]:
    """Extract and normalize the product price, or return None if unavailable."""
    return safe_extract(
        "price",
        extract_price_value,
        soup,
        STORE_CONFIGS[STORE_KEY]["price"],
        default=None,
    )


def extract_rating(soup: SoupNode) -> Optional[float]:
    """Extract a valid product rating on a five-point scale."""
    return safe_extract(
        "rating",
        extract_rating_value,
        soup,
        STORE_CONFIGS[STORE_KEY]["rating"],
        default=None,
    )


def extract_image(soup: SoupNode) -> Optional[str]:
    """Extract a complete absolute product image URL, if available."""
    return safe_extract(
        "image_url",
        extract_image_url,
        soup,
        STORE_CONFIGS[STORE_KEY]["image"],
        STORE_CONFIGS[STORE_KEY]["url"],
        default=None,
    )


def extract_availability(soup: SoupNode) -> str:
    """Return In Stock, Out of Stock, or Unavailable from page data."""
    return safe_extract(
        "availability",
        extract_availability_value,
        soup,
        STORE_CONFIGS[STORE_KEY]["availability"],
        default="Unavailable",
    )


def scrape_products(
    items: Optional[Sequence[Mapping[str, Any]]] = None, limit: int = 1
) -> List[Dict[str, Any]]:
    """Scrape up to limit products from configured URLs or supplied targets."""
    targets = items if items is not None else ELECTRONICS_PRODUCTS[STORE_KEY]
    return scrape_items(
        targets,
        limit,
        STORE_KEY,
        STORE_CONFIGS[STORE_KEY],
        CATEGORY_CHOICES,
        get_page,
        extract_title,
        extract_brand,
        extract_price,
        extract_rating,
        extract_image,
        extract_availability,
    )


def scrape_products_with_status(
    items: Optional[Sequence[Mapping[str, Any]]] = None, limit: int = 1
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Scrape products and include a structured retailer health result."""
    targets = items if items is not None else ELECTRONICS_PRODUCTS[STORE_KEY]
    status: Dict[str, Any] = {}
    products = scrape_items(
        targets,
        limit,
        STORE_KEY,
        STORE_CONFIGS[STORE_KEY],
        CATEGORY_CHOICES,
        get_page,
        extract_title,
        extract_brand,
        extract_price,
        extract_rating,
        extract_image,
        extract_availability,
        page_fetcher=_fetch_page_result,
        status_report=status,
    )
    return products, status


if __name__ == "__main__":
    # requests + BeautifulSoup only parse server-rendered HTML. If Reliance
    # Digital renders product data with JavaScript, use an authorized
    # Playwright/headless-browser fallback to wait for the product DOM first.
    print(json.dumps(scrape_products(limit=1), indent=2, ensure_ascii=False))
