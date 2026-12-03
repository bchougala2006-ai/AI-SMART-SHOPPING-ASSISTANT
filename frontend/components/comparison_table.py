from decimal import Decimal, InvalidOperation

import pandas as pd
import streamlit as st


_SPECIFICATIONS = (
    ("Brand", ("brand",)),
    ("Price", ("price",)),
    ("Rating", ("rating",)),
    ("Availability", ("availability", "in_stock")),
    ("Website", ("website", "store")),
    ("Processor", ("processor",)),
    ("RAM", ("ram",)),
    ("Storage", ("storage",)),
)


def _get_product_value(product, keys):
    normalized_keys = {key.lower() for key in keys}
    for key, value in product.items():
        if str(key).lower() in normalized_keys and value is not None:
            return value
    return "N/A"


def _parse_price(price):
    try:
        amount = Decimal(str(price).replace(",", "").replace("₹", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() else None


def _format_inr(price):
    amount = _parse_price(price)
    if amount is None:
        return str(price) if price is not None else "N/A"

    formatted = f"{amount:.2f}" if amount != amount.to_integral_value() else f"{amount:.0f}"
    integer, separator, fraction = formatted.partition(".")
    leading_group = integer[:-3]
    last_group = integer[-3:]
    if leading_group:
        groups = []
        while len(leading_group) > 2:
            groups.insert(0, leading_group[-2:])
            leading_group = leading_group[:-2]
        groups.insert(0, leading_group)
        integer = ",".join(groups + [last_group])
    else:
        integer = last_group
    return f"₹{integer}{separator}{fraction}"


def display_comparison_table(products: list):
    if not products:
        st.info("Add products to compare to see their specifications.")
        return

    prices = [_parse_price(product.get("price")) for product in products]
    comparable_prices = [price for price in prices if price is not None]
    lowest_price = min(comparable_prices) if comparable_prices else None

    column_names = []
    seen_names = {}
    for index, product in enumerate(products, start=1):
        base_name = str(product.get("title") or product.get("name") or f"Product {index}")
        seen_names[base_name] = seen_names.get(base_name, 0) + 1
        name = base_name
        if seen_names[base_name] > 1:
            name = f"{base_name} ({seen_names[base_name]})"
        if lowest_price is not None and prices[index - 1] == lowest_price:
            name = f"{name} 🏷️ LOWEST PRICE"
        column_names.append(str(name))

    rows = {
        specification: [
            _format_inr(value) if specification == "Price" else value
            for value in (_get_product_value(product, keys) for product in products)
        ]
        for specification, keys in _SPECIFICATIONS
    }
    comparison = pd.DataFrame(rows, index=column_names).transpose()
    comparison.index.name = "Specification"
    st.dataframe(comparison, use_container_width=True)