"""Editable product targets and CSS selectors for electronics store scrapers."""

from typing import Any, Dict, List


CATEGORY_CHOICES = (
    "laptop",
    "tv",
    "smartwatch",
    "earbuds",
    "smartphones",
    "appliances",
    "clothing",
    "footwear",
    "accessories",
    "beauty_skincare",
)

# Used only when a page does not expose its brand in product metadata.
KNOWN_BRANDS = (
    "Visio World",
    "Hewlett Packard",
    "Fire-Boltt",
    "Samsung",
    "Panasonic",
    "Motorola",
    "OnePlus",
    "Realme",
    "Xiaomi",
    "Redmi",
    "Nothing",
    "Havells",
    "Lenovo",
    "Anikaa",
    "boAt",
    "Noise",
    "JBL",
    "Sony",
    "Apple",
    "Dell",
    "Acer",
    "Asus",
    "ASUS",
    "Bose",
    "Philips",
    "TCL",
    "Vu",
    "Oppo",
    "LG",
    "HP",
)

# Replace a starter landing-page URL with a direct product URL, and set its
# actual category, when you have chosen the first product to verify.
ELECTRONICS_PRODUCTS: Dict[str, List[Dict[str, Any]]] = {
    "reliance_digital": [
        {
            "product_id": "REL_P002",
            "model_id": "oneplus-nord-buds-3r",
            "variant_id": "ash-black",
            "url": "https://www.reliancedigital.in/product/oneplus-nord-buds-3r-ash-black-mf7rhy-9369617?internal_source=search_collection",
            "brand": "OnePlus",
            "category": "earbuds",
        }
    ],
    "tatacliq": [
        {
            "product_id": "CLIQ_P003",
            "model_id": "sony-wf-c510",
            "url": "https://www.tatacliq.com/sony-wfc510-truly-wireless-bluetooth-earbuds-with-mic-tws-in-ear-up-to-22-hours-battery/p-mp000000025829195",
            "brand": "Sony",
            "category": "earbuds",
        }
    ],
    "amazon": [
        {
            "product_id": "AMZ_P001",
            "model_id": "fire-boltt-ninja-call-pro-plus",
            "url": "https://amzn.in/d/0bb4MbAL",
            "brand": "Fire-Boltt",
            "category": "smartwatch",
        },
        {
            "product_id": "AMZ_P005",
            "model_id": "noise-twist-round-dial",
            "url": "https://amzn.in/d/0bjgctEL",
            "brand": "Noise",
            "category": "smartwatch",
        }
    ],
    "croma": [
        {
            "product_id": "CROMA_P004",
            "model_id": "oneplus-nord-buds-3r",
            "variant_id": "ash-black",
            "url": "https://www.croma.com/oneplus-nord-buds-3r-tws-earbuds-with-ai-call-noise-cancellation-ip55-dust-water-resistance-dual-device-connection-ash-black-/p/318486",
            "brand": "OnePlus",
            "category": "earbuds",
        }
    ],
}

# Keep store selectors together here so selector updates do not require changes
# to the scraper flow. Each selector list is tried in order.
STORE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "reliance_digital": {
        "name": "Reliance Digital",
        "url": "https://www.reliancedigital.in/",
        "cards": [
            ".sp__product",
            ".product-card",
            "[data-testid*='product']",
        ],
        "title": [
            ".sp__name",
            ".product-card__name",
            ".product-name",
            "#productTitle",
            "h1",
            "h2",
            "h3",
        ],
        "brand": [
            ".sp__brand",
            ".product-brand",
            "[itemprop='brand']",
            "meta[property='product:brand']",
        ],
        "price": [
            ".sp__price",
            ".product-card__price",
            ".price",
            "[itemprop='price']",
            "#priceblock_ourprice",
        ],
        "rating": [
            ".sp__rating",
            ".rating",
            "[itemprop='ratingValue']",
            "[aria-label*='out of 5']",
        ],
        "availability": [
            "#availability",
            ".stock-status",
            ".availability",
            "[itemprop='availability']",
        ],
        "image": [
            ".sp__product img",
            ".product-card img",
            "#landingImage",
            "img",
        ],
        "link": [
            ".sp__product a[href]",
            ".product-card a[href]",
            "a[href]",
        ],
    },
    "tatacliq": {
        "name": "Tata CLiQ Electronics",
        "url": "https://www.tatacliq.com/electronics/c-msh12",
        "cards": [
            ".ProductModule__base",
            ".product-card",
            "[data-testid*='product']",
        ],
        "title": [
            ".ProductModule__name",
            ".product-name",
            "#productTitle",
            "h1",
            "h2",
            "h3",
        ],
        "brand": [
            ".ProductModule__brand",
            ".product-brand",
            "[itemprop='brand']",
            "meta[property='product:brand']",
        ],
        "price": [
            ".ProductModule__price",
            ".product-price",
            ".price",
            "[itemprop='price']",
        ],
        "rating": [
            ".ProductModule__rating",
            ".rating",
            "[itemprop='ratingValue']",
            "[aria-label*='out of 5']",
        ],
        "availability": [
            "#availability",
            ".stock-status",
            ".availability",
            "[itemprop='availability']",
        ],
        "image": [
            ".ProductModule__base img",
            ".product-card img",
            "#productImage",
            "img",
        ],
        "link": [
            ".ProductModule__base a[href]",
            ".product-card a[href]",
            "a[href]",
        ],
    },
    "amazon": {
        "name": "Amazon India Electronics",
        "url": "https://www.amazon.in/electronics/b?ie=UTF8&node=976419031",
        "cards": [
            "div[data-component-type='s-search-result']",
            ".s-result-item",
        ],
        "title": [
            "#productTitle",
            "h2 a span",
            "h2",
            ".a-size-base-plus",
            ".a-size-medium",
        ],
        "brand": [
            "#bylineInfo",
            ".a-brand",
            "[itemprop='brand']",
            "meta[property='product:brand']",
        ],
        "price": [
            ".a-price .a-offscreen",
            "#priceblock_ourprice",
            "#priceblock_dealprice",
            "[itemprop='price']",
        ],
        "rating": [
            "#acrPopover",
            ".a-icon-alt",
            "[itemprop='ratingValue']",
            "[aria-label*='out of 5']",
        ],
        "availability": [
            "#availability",
            "#availability span",
            "[itemprop='availability']",
            ".availability",
        ],
        "image": [
            "img.s-image",
            "#landingImage",
            "img",
        ],
        "link": [
            "h2 a[href]",
            "a.a-link-normal[href]",
            "a[href]",
        ],
    },
    "croma": {
        "name": "Croma",
        "url": "https://www.croma.com/",
        "cards": [
            ".product-item",
            ".product-card",
            "[data-testid*='product']",
        ],
        "title": [
            ".product-title",
            ".product-name",
            "#productTitle",
            "h1",
            "h2",
            "h3",
        ],
        "brand": [
            ".brand-name",
            ".product-brand",
            "[itemprop='brand']",
            "meta[property='product:brand']",
        ],
        "price": [
            ".new-price",
            ".amount",
            ".product-price",
            ".price",
            "[itemprop='price']",
        ],
        "rating": [
            ".rating",
            "[itemprop='ratingValue']",
            "[aria-label*='out of 5']",
        ],
        "availability": [
            "#availability",
            ".stock-status",
            ".availability",
            "[itemprop='availability']",
        ],
        "image": [
            ".product-image img",
            ".product-item img",
            "#productImage",
            "img",
        ],
        "link": [
            ".product-item a[href]",
            ".product-card a[href]",
            "a[href]",
        ],
    },
}
