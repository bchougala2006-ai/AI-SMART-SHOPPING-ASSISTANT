"""Shared parsing helpers used by the store-specific scrapers."""

import logging
import os
import re
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Sequence,
    TypeVar,
    Union,
)
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag
from soupsieve import SelectorSyntaxError

LOGGER = logging.getLogger(__name__)
SoupNode = Union[BeautifulSoup, Tag]
T = TypeVar("T")

WINDOWS_BROWSER_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


class PageFetchResult(NamedTuple):
    """Parsed page plus a concise result suitable for source-health reporting."""

    soup: Optional[BeautifulSoup]
    status: str
    http_status: Optional[int]
    message: Optional[str]


def fetch_page(url: str, retailer: str) -> PageFetchResult:
    """Fetch one public product page and preserve failure type for reporting."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/143.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
    }
    try:
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        return PageFetchResult(
            BeautifulSoup(response.text, "lxml"), "ok", response.status_code, None
        )
    except requests.HTTPError as error:
        response = error.response
        status_code = response.status_code if response is not None else None
        status = "blocked" if status_code in (401, 403, 429) else "http_error"
        message = "HTTP {}".format(status_code or "unknown")
        LOGGER.warning("%s returned %s for %s; skipping page.", retailer, message, url)
        return PageFetchResult(None, status, status_code, message)
    except requests.Timeout:
        LOGGER.warning("%s request timed out for %s.", retailer, url)
        return PageFetchResult(None, "request_error", None, "request timed out")
    except requests.RequestException as error:
        LOGGER.warning("%s request failed for %s: %s", retailer, url, error)
        return PageFetchResult(None, "request_error", None, str(error))


def _is_missing_browser_executable(error: Exception) -> bool:
    """Identify Playwright errors that indicate its bundled browser is absent."""
    message = str(error).casefold()
    return (
        "executable doesn't exist" in message
        or "executable does not exist" in message
        or "executable not found" in message
    )


def render_page(
    url: str,
    retailer: str,
    product_selectors: Sequence[str],
    headless: bool = True,
) -> PageFetchResult:
    """Render a publicly accessible product page with a regular Chromium session.

    This supports client-rendered HTML; it does not disguise automation or retry
    access-control responses. A 401, 403, or 429 is returned as ``blocked``.
    """
    try:
        from playwright.sync_api import (
            Error as PlaywrightError,
            TimeoutError as PlaywrightTimeoutError,
            sync_playwright,
        )
    except ImportError as error:
        LOGGER.error(
            "Playwright is required for rendered %s pages; install it and Chromium: %s",
            retailer,
            error,
        )
        return PageFetchResult(None, "request_error", None, "Playwright is not installed")

    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=headless)
                LOGGER.info("%s using Playwright's bundled Chromium.", retailer)
            except PlaywrightError as error:
                if not _is_missing_browser_executable(error):
                    raise

                browser = None
                fallback_error = error
                if os.name == "nt":
                    for executable_path in WINDOWS_BROWSER_PATHS:
                        if not os.path.isfile(executable_path):
                            continue
                        try:
                            browser = playwright.chromium.launch(
                                headless=headless,
                                executable_path=executable_path,
                            )
                        except PlaywrightError as local_error:
                            fallback_error = local_error
                            LOGGER.warning(
                                "%s could not launch local browser %s: %s",
                                retailer,
                                executable_path,
                                local_error,
                            )
                            continue
                        LOGGER.info(
                            "%s using local browser binary: %s",
                            retailer,
                            executable_path,
                        )
                        break

                if browser is None:
                    LOGGER.error(
                        "%s could not find a usable local Chrome or Edge binary "
                        "after the bundled Chromium was missing.",
                        retailer,
                    )
                    raise fallback_error

            try:
                context = browser.new_context(
                    locale="en-IN",
                    viewport={"width": 1365, "height": 900},
                )
                page = context.new_page()
                response = page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
                status_code = response.status if response is not None else None
                if status_code is not None and not 200 <= status_code < 300:
                    status = (
                        "blocked"
                        if status_code in (401, 403, 429)
                        else "http_error"
                    )
                    message = "HTTP {}".format(status_code)
                    LOGGER.warning(
                        "%s returned %s for %s; skipping page.",
                        retailer,
                        message,
                        url,
                    )
                    return PageFetchResult(None, status, status_code, message)

                if product_selectors:
                    selector = ", ".join(product_selectors)
                    try:
                        page.wait_for_selector(
                            selector,
                            state="attached",
                            timeout=8000,
                        )
                    except PlaywrightTimeoutError:
                        LOGGER.warning(
                            "%s product selector wait timed out for %s; "
                            "checking the rendered HTML anyway.",
                            retailer,
                            url,
                        )
                    except PlaywrightError as error:
                        LOGGER.warning(
                            "%s product selector could not be checked for %s: %s",
                            retailer,
                            url,
                            error,
                        )

                html = page.content()
                soup = BeautifulSoup(html, "lxml")
                title_element = first_element(soup, product_selectors)
                title_text = _element_value(title_element) if title_element else ""
                title_found = bool(title_text and title_text.casefold() in html.casefold())
                LOGGER.info(
                    "%s rendered HTML verification for %s: len=%d, "
                    "title_text_found=%s, rupee_symbol=%s",
                    retailer,
                    url,
                    len(html),
                    title_found,
                    "₹" in html,
                )
                return PageFetchResult(soup, "ok", status_code, None)
            finally:
                browser.close()
    except PlaywrightTimeoutError:
        LOGGER.warning("%s page load timed out for %s.", retailer, url)
        return PageFetchResult(None, "request_error", None, "page load timed out")
    except PlaywrightError as error:
        LOGGER.warning("%s browser fetch failed for %s: %s", retailer, url, error)
        return PageFetchResult(None, "request_error", None, str(error))


def safe_extract(
    field_name: str,
    extractor: Callable[..., T],
    *args: Any,
    default: T,
) -> T:
    """Run one field extractor safely and log expected parsing/selector errors."""
    try:
        return extractor(*args)
    except (
        AttributeError,
        IndexError,
        KeyError,
        SelectorSyntaxError,
        TypeError,
        ValueError,
    ):
        LOGGER.exception("Could not extract product field %s.", field_name)
        return default


def first_element(soup: SoupNode, selectors: Sequence[str]) -> Optional[Tag]:
    """Return the first matching HTML element from an ordered selector list."""
    for selector in selectors:
        element = soup.select_one(selector)
        if isinstance(element, Tag):
            return element
    return None


def _element_value(element: Tag, include_href: bool = False) -> str:
    """Read common metadata attributes, falling back to visible text."""
    for attribute in ("content", "aria-label", "title", "href"):
        if attribute == "href" and not include_href:
            continue
        value = element.get(attribute)
        if value:
            return str(value).strip()
    return element.get_text(" ", strip=True)


def extract_title_value(
    soup: SoupNode, selectors: Sequence[str]
) -> Optional[str]:
    """Extract a clean title from store selectors or Open Graph metadata."""
    element = first_element(soup, selectors)
    text = _element_value(element) if element else ""
    if not text and isinstance(soup, BeautifulSoup):
        meta = soup.select_one("meta[property='og:title']")
        text = str(meta.get("content", "")) if meta and meta.get("content") else ""
    title = " ".join(text.split()) or None
    if title is None:
        LOGGER.debug("No product title matched configured selectors.")
    return title


def extract_brand_value(
    soup: SoupNode,
    title: str,
    selectors: Sequence[str],
    known_brands: Sequence[str],
) -> Optional[str]:
    """Extract metadata brand or infer a known brand at the start of title."""
    element = first_element(soup, selectors)
    if element:
        value = _element_value(element)
        if value:
            value = " ".join(value.split())
            value = re.sub(r"(?i)^visit\s+(?:the\s+)?", "", value)
            value = re.sub(r"(?i)\s+store$", "", value)
            value = re.sub(r"(?i)^brand\s*:\s*", "", value)
            return value or None

    normalized_title = title.strip().casefold()
    for brand in sorted(known_brands, key=len, reverse=True):
        candidate = brand.strip()
        normalized_brand = candidate.casefold()
        if normalized_title.startswith(normalized_brand):
            boundary = len(normalized_brand)
            if boundary == len(normalized_title) or not normalized_title[boundary].isalnum():
                return candidate
    LOGGER.debug("Could not identify a brand from metadata or title %r.", title)
    return None


def extract_price_value(
    soup: SoupNode, selectors: Sequence[str]
) -> Optional[float]:
    """Parse a currency price into a numeric value."""
    element = first_element(soup, selectors)
    if not element:
        LOGGER.debug("No product price matched configured selectors.")
        return None
    raw_price = _element_value(element)
    match = re.search(r"(?<!\d)(\d[\d,]*(?:\.\d{1,2})?)(?!\d)", raw_price)
    if not match:
        LOGGER.debug("Could not find a numeric price in %r.", raw_price)
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except (TypeError, ValueError):
        LOGGER.warning("Could not parse product price %r.", raw_price)
        return None


def extract_rating_value(
    soup: SoupNode, selectors: Sequence[str]
) -> Optional[float]:
    """Parse a valid zero-to-five product rating, when available."""
    element = first_element(soup, selectors)
    if not element:
        LOGGER.debug("No product rating matched configured selectors.")
        return None
    raw_rating = _element_value(element)
    match = re.search(r"(?<!\d)([0-5](?:\.\d+)?)(?!\d)", raw_rating)
    if not match:
        LOGGER.debug("Could not find a numeric rating in %r.", raw_rating)
        return None
    try:
        rating = float(match.group(1))
    except ValueError:
        LOGGER.warning("Could not parse product rating %r.", raw_rating)
        return None
    return rating if 0 <= rating <= 5 else None


def extract_image_url(
    soup: SoupNode, selectors: Sequence[str], base_url: str
) -> Optional[str]:
    """Extract an image URL and make it absolute."""
    element = first_element(soup, selectors)
    if not element:
        LOGGER.debug("No product image matched configured selectors.")
        return None
    raw_url = (
        element.get("data-src")
        or element.get("data-lazy-src")
        or element.get("data-original")
        or element.get("src")
        or ""
    )
    srcset = element.get("data-srcset") or element.get("srcset")
    if not raw_url and srcset:
        raw_url = str(srcset).split(",")[0].strip().split(" ")[0]
    if not raw_url or str(raw_url).startswith("data:"):
        LOGGER.debug("No usable product image URL was found.")
        return None
    resolved_base = base_url
    if isinstance(soup, BeautifulSoup):
        base = soup.select_one("base[href]")
        if base:
            resolved_base = urljoin(base_url, str(base.get("href")))
    return urljoin(resolved_base, str(raw_url))


def extract_availability_value(
    soup: SoupNode, selectors: Sequence[str]
) -> str:
    """Normalize stock text to In Stock, Out of Stock, or Unavailable."""
    element = first_element(soup, selectors)
    if not element:
        LOGGER.debug("No availability field matched configured selectors.")
        return "Unavailable"
    value = (
        _element_value(element, include_href=True)
        .casefold()
        .replace("_", "")
        .replace("-", "")
    )
    out_of_stock = (
        "out of stock",
        "sold out",
        "currently unavailable",
        "temporarily unavailable",
        "not available",
        "unavailable",
        "outofstock",
    )
    if any(phrase in value for phrase in out_of_stock):
        return "Out of Stock"
    in_stock = ("in stock", "available", "instock")
    if any(phrase in value for phrase in in_stock):
        return "In Stock"
    LOGGER.debug("Could not determine stock status from %r.", value)
    return "Unavailable"


def scrape_items(
    items: Sequence[Mapping[str, Any]],
    limit: int,
    store_key: str,
    store_config: Mapping[str, Any],
    category_choices: Sequence[str],
    get_page: Callable[[str], Optional[BeautifulSoup]],
    extract_title: Callable[[SoupNode], Optional[str]],
    extract_brand: Callable[[SoupNode, str], Optional[str]],
    extract_price: Callable[[SoupNode], Optional[float]],
    extract_rating: Callable[[SoupNode], Optional[float]],
    extract_image: Callable[[SoupNode], Optional[str]],
    extract_availability: Callable[[SoupNode], str],
    page_fetcher: Optional[Callable[[str], PageFetchResult]] = None,
    status_report: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Scrape configured targets with per-field and per-item error isolation."""
    checked_at = datetime.now(timezone.utc).isoformat()
    fetch_statuses: List[str] = []
    attempted_model_ids: List[str] = []
    attempted_products: List[Dict[str, Optional[str]]] = []
    if limit <= 0:
        LOGGER.warning("The product limit must be greater than zero.")
        if status_report is not None:
            status_report.update(
                {
                    "status": "no listing",
                    "checked_at": checked_at,
                    "targets": 0,
                    "products": 0,
                    "prices_found": 0,
                    "blocked_count": 0,
                    "request_error_count": 0,
                    "attempted_model_ids": [],
                    "attempted_products": [],
                }
            )
        return []

    products: List[Dict[str, Any]] = []
    for item in items:
        if len(products) >= limit:
            break
        try:
            raw_url = item.get("url")
            raw_category = item.get("category")
            if not isinstance(raw_url, str) or not isinstance(raw_category, str):
                LOGGER.warning("Skipping invalid product target: %r", item)
                continue
            url = raw_url.strip()
            category = raw_category.strip().lower()
            if not url or category not in category_choices:
                LOGGER.warning("Skipping invalid product target: %r", item)
                continue

            model_id = item.get("model_id")
            if isinstance(model_id, str) and model_id.strip():
                attempted_model_ids.append(model_id.strip())
                variant_id = item.get("variant_id")
                attempted_products.append(
                    {
                        "model_id": model_id.strip(),
                        "variant_id": (
                            variant_id.strip()
                            if isinstance(variant_id, str) and variant_id.strip()
                            else None
                        ),
                    }
                )
            if page_fetcher is None:
                soup = get_page(url)
                fetch_statuses.append("ok" if soup is not None else "unknown")
            else:
                fetch_result = page_fetcher(url)
                soup = fetch_result.soup
                fetch_statuses.append(fetch_result.status)
            if soup is None:
                continue

            cards: List[SoupNode] = []
            for selector in store_config["cards"]:
                try:
                    cards = [
                        card for card in soup.select(selector) if isinstance(card, Tag)
                    ]
                except SelectorSyntaxError:
                    LOGGER.exception(
                        "Invalid product-card selector %r for %s.",
                        selector,
                        store_key,
                    )
                    continue
                if cards:
                    break

            page_level_result = not cards
            if page_level_result:
                cards = [soup]

            for card in cards:
                if len(products) >= limit:
                    break
                try:
                    title = safe_extract(
                        "title", extract_title, card, default=None
                    )
                    brand = safe_extract(
                        "brand",
                        extract_brand,
                        card,
                        title or "",
                        default=None,
                    )
                    configured_brand = item.get("brand")
                    if brand is None and isinstance(configured_brand, str):
                        brand = " ".join(configured_brand.split()) or None
                    price = safe_extract(
                        "price", extract_price, card, default=None
                    )
                    rating = safe_extract(
                        "rating", extract_rating, card, default=None
                    )
                    image_url = safe_extract(
                        "image_url", extract_image, card, default=None
                    )
                    availability = safe_extract(
                        "availability",
                        extract_availability,
                        card,
                        default="Unavailable",
                    )
                    if price is None:
                        availability = "Unavailable"

                    if not title or all(
                        value is None for value in (price, rating, image_url)
                    ):
                        LOGGER.warning(
                            "No usable product data found at %s; skipping result.",
                            url,
                        )
                        continue

                    if page_level_result:
                        canonical = soup.select_one("link[rel='canonical'][href]")
                        product_url = (
                            urljoin(url, str(canonical.get("href")))
                            if canonical
                            else url
                        )
                    else:
                        link = first_element(card, store_config["link"])
                        product_url = (
                            urljoin(url, str(link.get("href")))
                            if link and link.get("href")
                            else url
                        )

                    raw_product_id = item.get("product_id")
                    product_id = (
                        raw_product_id.strip()
                        if isinstance(raw_product_id, str)
                        and raw_product_id.strip()
                        else f"P{len(products) + 1:03d}"
                    )
                    product: Dict[str, Any] = {
                        "product_id": product_id,
                        "title": title,
                        "brand": brand,
                        "price": price,
                        "rating": rating,
                        "image_url": image_url,
                        "availability": availability,
                        "url": product_url,
                        "website": store_config["name"],
                        "category": category,
                    }
                    specifications = item.get("specifications")
                    if specifications is not None:
                        product["specifications"] = specifications
                    model_id = item.get("model_id")
                    if isinstance(model_id, str) and model_id.strip():
                        product["model_id"] = model_id.strip()
                    variant_id = item.get("variant_id")
                    if isinstance(variant_id, str) and variant_id.strip():
                        product["variant_id"] = variant_id.strip()
                    product["source_type"] = "scraped"
                    products.append(product)
                except (
                    AttributeError,
                    IndexError,
                    KeyError,
                    SelectorSyntaxError,
                    TypeError,
                    ValueError,
                ):
                    LOGGER.exception(
                        "Could not process product from %s; skipping it.", url
                    )
        except (
            AttributeError,
            IndexError,
            KeyError,
            SelectorSyntaxError,
            TypeError,
            ValueError,
        ):
            LOGGER.exception("Could not process product target %r; skipping it.", item)

    if status_report is not None:
        prices_found = sum(product.get("price") is not None for product in products)
        blocked_count = fetch_statuses.count("blocked")
        request_error_count = fetch_statuses.count("request_error")
        if prices_found:
            status = "price found"
        elif products:
            status = "price unavailable"
        elif blocked_count:
            status = "blocked"
        elif request_error_count:
            status = "request error"
        else:
            status = "no listing"
        status_report.update(
            {
                "status": status,
                "checked_at": checked_at,
                "targets": len(fetch_statuses),
                "products": len(products),
                "prices_found": prices_found,
                "blocked_count": blocked_count,
                "request_error_count": request_error_count,
                "attempted_model_ids": sorted(set(attempted_model_ids)),
                "attempted_products": attempted_products,
            }
        )
    return products
