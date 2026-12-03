import math

import requests
import streamlit as st

from frontend.components.price_chart import render_price_chart


_PREDICT_URL = "http://localhost:8000/predict"
_REQUEST_TIMEOUT_SECONDS = 10


def _available_products():
    candidates = []
    for key in ("search_results", "selected_for_compare"):
        products = st.session_state.get(key, [])
        if isinstance(products, list):
            candidates.extend(product for product in products if isinstance(product, dict))

    products = []
    seen = set()
    for product in candidates:
        product_id = product.get("id")
        if product_id is None:
            product_id = product.get("product_id")
        identity = (
            f"id:{product_id}"
            if product_id is not None
            else "|".join(
                str(product.get(key, ""))
                for key in ("title", "name", "brand", "price", "website", "store")
            )
        )
        if identity not in seen:
            products.append(product)
            seen.add(identity)
    return products


def _product_label(product):
    name = product.get("title") or product.get("name") or "Product"
    brand = product.get("brand")
    return f"{name} ({brand})" if brand else str(name)


def _metric_value(data, keys):
    for key in keys:
        value = data.get(key)
        if value is not None:
            return value
    return None


def _forecast_amount(value):
    if isinstance(value, dict):
        return _metric_value(value, ("estimated_price", "predicted_price", "price", "value"))
    if isinstance(value, list) and value:
        latest = value[-1]
        if isinstance(latest, dict):
            return _metric_value(latest, ("estimated_price", "predicted_price", "price", "value"))
        return latest
    return value


def _as_finite_number(value):
    try:
        number = float(str(value).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _format_inr(value):
    number = _as_finite_number(value)
    return f"₹{number:,.2f}" if number is not None else "N/A"


def render_price_analysis_page():
    st.title("Price Analysis")
    products = _available_products()
    if not products:
        st.warning("Search for products and add one to comparison to analyze its price.")
        return

    product = st.selectbox(
        "Select a product",
        options=products,
        format_func=_product_label,
    )
    product_id = product.get("id")
    if product_id is None:
        product_id = product.get("product_id")
    if product_id is None:
        st.warning("The selected product does not have an ID for price forecasting.")
        return

    with st.spinner("Loading price forecast..."):
        try:
            response = requests.get(
                _PREDICT_URL,
                params={"product_id": product_id},
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException:
            st.error("Unable to reach the price forecasting service. Please try again later.")
            return

    try:
        forecast_data = response.json()
    except ValueError:
        st.error("The price forecasting service returned invalid data.")
        return
    if not isinstance(forecast_data, dict):
        st.error("The price forecasting service returned an unsupported response.")
        return

    current_price = _metric_value(forecast_data, ("current_price",))
    if current_price is None:
        current_price = product.get("price")
    estimated_price = _forecast_amount(
        _metric_value(
            forecast_data,
            ("estimated_price", "predicted_price", "forecast_price", "forecast", "7_day_forecast"),
        )
    )
    current_amount = _as_finite_number(current_price)
    estimated_amount = _as_finite_number(estimated_price)
    if current_amount is None or estimated_amount is None:
        st.error("The forecast response is missing a valid current or 7-day price.")
        return
    if current_amount < 0 or estimated_amount < 0:
        st.error("Current and forecast prices cannot be negative.")
        return

    mae = _metric_value(forecast_data, ("mae", "MAE"))
    rmse = _metric_value(forecast_data, ("rmse", "RMSE"))
    metric_columns = st.columns(4)
    metric_columns[0].metric("Current Price", _format_inr(current_amount))
    metric_columns[1].metric("7-Day Forecast", _format_inr(estimated_amount))
    metric_columns[2].metric("MAE", _format_inr(mae))
    metric_columns[3].metric("RMSE", _format_inr(rmse))

    render_price_chart(
        _product_label(product),
        current_amount,
        estimated_amount,
    )


render_price_analysis_page()