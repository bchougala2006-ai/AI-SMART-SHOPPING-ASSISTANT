import streamlit as st


st.set_page_config(
    page_title="AI Smart Shopping Assistant",
    page_icon="🛒",
    layout="wide",
)

st.session_state.setdefault("search_query", "")
st.session_state.setdefault("selected_for_compare", [])


def _open_search(query):
    st.session_state["search_query"] = query
    st.switch_page("pages/_Search.py")


st.title("🛒 AI Smart Shopping Assistant")
st.subheader("Find the best products at the best prices.")
st.write(
    "Search products across stores, compare specifications, and explore price trends."
)

with st.form("hero_search"):
    search_input = st.text_input(
        "What are you looking for?",
        placeholder="Search laptops, headphones, home appliances...",
        value=st.session_state["search_query"],
        key="home_search_input",
    )
    search_submitted = st.form_submit_button("Search products", use_container_width=True)

if search_submitted:
    query = search_input.strip()
    if query:
        _open_search(query)
    else:
        st.warning("Enter a product or category to search.")

st.header("Popular categories")
categories = ("Electronics", "Fashion", "Home & Kitchen", "Books")
category_columns = st.columns(len(categories))
for column, category in zip(category_columns, categories):
    with column:
        if st.button(category, use_container_width=True, key=f"category_{category}"):
            _open_search(category)

st.markdown("---")
st.caption("AI Smart Shopping Assistant · Compare thoughtfully and shop confidently.")
