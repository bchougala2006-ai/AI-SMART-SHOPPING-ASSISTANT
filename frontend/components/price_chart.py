from datetime import date, timedelta
import math

import plotly.graph_objects as go
import streamlit as st


def render_price_chart(product_name: str, current_price: float, estimated_price: float):
    current_price = float(current_price)
    estimated_price = float(estimated_price)
    if not math.isfinite(current_price) or not math.isfinite(estimated_price):
        raise ValueError("Current and estimated prices must be finite numbers.")
    if current_price < 0 or estimated_price < 0:
        raise ValueError("Current and estimated prices cannot be negative.")

    today = date.today()
    historical_dates = [today - timedelta(days=offset) for offset in range(13, -1, -1)]
    forecast_dates = [today + timedelta(days=offset) for offset in range(8)]
    forecast_prices = [
        current_price + (estimated_price - current_price) * day / 7
        for day in range(8)
    ]

    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=historical_dates,
            y=[current_price] * len(historical_dates),
            mode="lines",
            name="14-day historical baseline",
            line={"color": "#4c78a8", "width": 2},
            hovertemplate="%{x|%b %d}: ₹%{y:,.2f}<extra>Historical baseline</extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=[today],
            y=[current_price],
            mode="markers",
            name="Today's current price",
            marker={"color": "#1f2937", "size": 10},
            hovertemplate="Today: ₹%{y:,.2f}<extra>Current price</extra>",
        )
    )
    figure.add_trace(
        go.Scatter(
            x=forecast_dates,
            y=forecast_prices,
            mode="lines+markers",
            name="7-day predicted trend",
            line={"color": "#16a34a", "width": 2, "dash": "dash"},
            marker={"color": "#16a34a", "size": 6},
            hovertemplate="%{x|%b %d}: ₹%{y:,.2f}<extra>Predicted price</extra>",
        )
    )
    figure.update_layout(
        template="plotly_white",
        title={"text": f"Price Trend: {product_name}", "x": 0.02},
        xaxis_title="Date",
        yaxis_title="Price (INR)",
        hovermode="x unified",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        margin={"l": 20, "r": 20, "t": 80, "b": 20},
    )
    figure.update_yaxes(tickprefix="₹", tickformat=",.0f", rangemode="tozero")
    st.plotly_chart(figure, use_container_width=True)