import streamlit as st

from frontend.components.chatbot import render_chatbot_interface


st.title("AI Shopping Assistant")
st.caption("Ask for product recommendations, comparisons, or shopping advice.")

render_chatbot_interface()