"""Assistant tab: chat with Sōsuke on a local Ollama model."""
from __future__ import annotations

import streamlit as st

from .. import llm

SYSTEM_PROMPT = (
    "You are Sōsuke, a friendly, honest career coach helping a student find Summer 2027 internships "
    "in product management, data/business analysis, program management and fintech, in Denver, "
    "Boulder, Austin, remote, or elsewhere with relocation help. Never invent experience or numbers."
)


def render() -> None:
    st.caption("Runs on your computer through Ollama. Job search and document tools come next.")
    models = llm.available_models()
    if not models:
        st.warning("Ollama isn't running. Start it with `ollama serve`.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    m1, m2 = st.columns([3, 1], vertical_alignment="bottom")
    model = m1.selectbox("Model", models, index=models.index(default))
    if m2.button("New chat", width="stretch"):
        st.session_state.messages = []
    st.session_state.setdefault("messages", [])
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    if prompt := st.chat_input("Ask about internships, your resume, or cover letters"):
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            convo = [{"role": "system", "content": SYSTEM_PROMPT}, *st.session_state.messages]
            reply = st.write_stream(llm.stream_chat(convo, model))
        st.session_state.messages.append({"role": "assistant", "content": reply})
