import streamlit as st

from frontend.components.comparison_table import display_comparison_table


st.title("Compare Products")

selected_products = st.session_state.get("selected_for_compare", [])

if st.button("Clear comparison"):
    st.session_state["selected_for_compare"] = []
    st.success("Comparison list cleared.")
elif len(selected_products) < 2:
    st.warning("Select at least two products to compare.")
else:
    display_comparison_table(selected_products)