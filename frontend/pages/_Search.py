import math

import requests
import streamlit as st

from frontend.components.product_card import display_product_card


_SEARCH_URL = "http://localhost:8000/search"
_REQUEST_TIMEOUT_SECONDS = 10
_AVAILABILITY_OPTIONS = ("In Stock", "Out of Stock", "Unknown")
_SORT_OPTIONS = (
    "Price Low-to-High",
    "Price High-to-Low",
    "Rating",
    "Brand",
)


def _price_value(product):
    price = product.get("price")
    if price is None:
        return None
    try:
        parsed_price = float(str(price).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None
    return parsed_price if math.isfinite(parsed_price) else None


def _availability_value(product):
    value = product.get("availability")
    if value is None:
        value = product.get("in_stock")
    if isinstance(value, bool):
        return "In Stock" if value else "Out of Stock"
    normalized = str(value or "").strip().lower()
    if normalized in {"in stock", "available", "yes", "true"}:
        return "In Stock"
    if normalized in {"out of stock", "unavailable", "no", "false", "sold out"}:
        return "Out of Stock"
    return "Unknown"


def _extract_products(payload):
    if isinstance(payload, list):
        products = payload
    elif isinstance(payload, dict):
        products = next(
            (
                payload[key]
                for key in ("products", "results", "items")
                if isinstance(payload.get(key), list)
            ),
            None,
        )
    else:
        products = None

    if products is None or any(not isinstance(product, dict) for product in products):
        raise ValueError("The search response does not contain a valid product list.")
    return products


def _sort_products(products, sort_option):
    if sort_option == "Price Low-to-High":
        return sorted(
            products,
            key=lambda product: (
                _price_value(product) is None,
                _price_value(product) or 0,
            ),
        )
    if sort_option == "Price High-to-Low":
        return sorted(
            products,
            key=lambda product: (
                _price_value(product) is not None,
                _price_value(product) or 0,
            ),
            reverse=True,
        )
    if sort_option == "Rating":
        return sorted(
            products,
            key=lambda product: (
                _numeric_value(product.get("rating")) is not None,
                _numeric_value(product.get("rating")) or 0,
            ),
            reverse=True,
        )
    return sorted(
        products,
        key=lambda product: str(product.get("brand") or "").casefold(),
    )


def _numeric_value(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _render_filters(products):
    prices = [
        price
        for price in (_price_value(product) for product in products)
        if price is not None
    ]
    if prices:
        minimum_price = min(prices)
        maximum_price = max(prices)
        slider_maximum = maximum_price if maximum_price > minimum_price else minimum_price + 1
        step = max((slider_maximum - minimum_price) / 100, 0.01)
    else:
        minimum_price, slider_maximum, step = 0.0, 100000.0, 1000.0

    price_range = st.slider(
        "Price Range (₹)",
        min_value=float(minimum_price),
        max_value=float(slider_maximum),
        value=(float(minimum_price), float(slider_maximum)),
        step=float(step),
    )
    availability = st.multiselect(
        "Availability",
        options=list(_AVAILABILITY_OPTIONS),
        default=list(_AVAILABILITY_OPTIONS),
    )
    sort_option = st.selectbox("Sort by", options=list(_SORT_OPTIONS))

    filtered = [
        product
        for product in products
        if (
            (price := _price_value(product)) is not None
            and price_range[0] <= price <= price_range[1]
            and _availability_value(product) in availability
        )
    ]
    return _sort_products(filtered, sort_option)


def render_search_page():
    st.title("Search Products")
    query = st.text_input(
        "What are you looking for?",
        value=st.session_state.get("search_query", ""),
        key="search_query",
    ).strip()

    if not query:
        st.info("Enter a product name to search.")
        return

    with st.spinner("Searching products..."):
        try:
            response = requests.get(
                _SEARCH_URL,
                params={"q": query},
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException:
            st.error("Unable to reach the product search service. Please try again later.")
            return

    try:
        products = _extract_products(response.json())
    except ValueError:
        st.error("The product search service returned an invalid response.")
        return

    if not products:
        st.info("No products found.")
        return

    results = _render_filters(products)
    st.caption(f"{len(results)} product(s) match your filters.")
    if not results:
        st.info("No products match the selected filters.")
        return

    for product in results:
        display_product_card(product)


render_search_page()
