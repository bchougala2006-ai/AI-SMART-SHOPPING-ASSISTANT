import hashlib
import html
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

import streamlit as st


def _format_inr(price):
    try:
        amount = Decimal(str(price).replace(",", "").replace("₹", "").strip())
    except (InvalidOperation, ValueError):
        return str(price)

    formatted = f"{amount:,.2f}" if amount != amount.to_integral_value() else f"{amount:.0f}"
    integer, separator, fraction = formatted.partition(".")
    integer = integer.replace(",", "")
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


def _availability_style(availability):
    if isinstance(availability, bool):
        return ("In stock" if availability else "Out of stock",
                "#15803d" if availability else "#b91c1c")

    status = str(availability or "Unknown")
    normalized = status.strip().lower()
    if normalized in {"in stock", "available", "yes", "true"}:
        color = "#15803d"
    elif normalized in {"out of stock", "unavailable", "no", "false", "sold out"}:
        color = "#b91c1c"
    else:
        color = "#a16207"
    return status, color


def display_product_card(product: dict):
    title = str(product.get("title") or product.get("name") or "Product")
    brand = str(product.get("brand") or "")
    store = str(product.get("store") or product.get("website") or "Store not specified")
    description = str(product.get("description") or "")
    rating = product.get("rating")
    availability, availability_color = _availability_style(
        product.get("availability", product.get("in_stock"))
    )
    product_url = str(product.get("url") or product.get("product_url") or "").strip()
    parsed_url = urlparse(product_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        product_url = ""

    identity = "|".join(
        str(value)
        for value in (
            product.get("id"),
            product_url,
            title,
            brand,
            store,
            product.get("price", ""),
        )
    )
    button_key = "compare_" + hashlib.sha1(identity.encode("utf-8")).hexdigest()

    with st.container(border=True):
        st.markdown(
            f"""
            <div style="font-family: sans-serif; line-height: 1.5;">
              <div style="font-size: 1.15rem; font-weight: 700;">
                {html.escape(title)}
              </div>
              <div style="color: #64748b;">{html.escape(brand)}</div>
              <div style="margin-top: 0.35rem;">{html.escape(description)}</div>
              <div style="margin-top: 0.35rem; color: #475569;">
                {html.escape(store)}
              </div>
              <div style="font-size: 1.25rem; font-weight: 700; margin-top: 0.55rem;">
                {html.escape(_format_inr(product.get("price", "N/A")))}
              </div>
              <div style="margin-top: 0.3rem;">
                ⭐ {html.escape(str(rating if rating is not None else "N/A"))}/5
                &nbsp;·&nbsp;
                <span style="color: {availability_color}; font-weight: 600;">
                  {html.escape(availability)}
                </span>
              </div>
              {
                  f'<div style="margin-top: 0.65rem;"><a href="{html.escape(product_url, quote=True)}" target="_blank" rel="noopener noreferrer">View product</a></div>'
                  if product_url else ""
              }
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Add to compare", key=button_key):
            st.session_state.setdefault("selected_for_compare", []).append(product)
            st.success(f"Added {title} to comparison.")


def show_product_card(name, price, rating, description):
    display_product_card(
        {
            "title": name,
            "price": price,
            "rating": rating,
            "description": description,
        }
    )
