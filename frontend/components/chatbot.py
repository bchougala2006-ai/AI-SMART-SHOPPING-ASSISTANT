import requests
import streamlit as st


_ASSISTANT_URL = "http://localhost:8000/assistant"
_REQUEST_TIMEOUT_SECONDS = 10
_CHAT_HISTORY_KEY = "chat_messages"


def _extract_reply(payload):
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        for key in ("response", "answer", "reply", "message"):
            reply = payload.get(key)
            if isinstance(reply, str) and reply.strip():
                return reply
    raise ValueError("The assistant returned an empty or unsupported response.")


def _request_assistant_reply(query):
    response = requests.post(
        _ASSISTANT_URL,
        json={"query": query},
        timeout=_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return _extract_reply(response.json())


def render_chatbot_interface():
    history = st.session_state.setdefault(_CHAT_HISTORY_KEY, [])

    for message in history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    query = st.chat_input("Ask me about products, prices, or shopping advice")
    if not query:
        return

    history.append({"role": "user", "content": query})
    with st.chat_message("user"):
        st.markdown(query)

    try:
        reply = _request_assistant_reply(query)
    except requests.RequestException:
        reply = (
            "The shopping assistant is temporarily unavailable. "
            "Please check that the backend is running and try again."
        )
    except ValueError:
        reply = (
            "The shopping assistant returned an unexpected response. "
            "Please try again shortly."
        )

    history.append({"role": "assistant", "content": reply})
    with st.chat_message("assistant"):
        st.markdown(reply)