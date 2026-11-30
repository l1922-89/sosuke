"""Assistant tab: chat with Sōsuke, which can search your jobs and act on them.

The conversation lives in st.session_state.messages as {"role", "content"} dicts.
Job cards and documents a reply produced are kept beside it in
st.session_state.chat_extras (keyed by message index), so they redraw on reruns.
"""
from __future__ import annotations

import html

import streamlit as st

from .. import agent, db, llm, resume
from .. import coverletter as cl
from .. import resumetailor as rt
from .common import get_conn, prefs

EXAMPLES = [
    "Find remote analyst internships posted this week",
    "What are my 5 best matches?",
    "Why did my top match get that score?",
    "What one skill would open up the most jobs for me?",
    "What dates do I have coming up?",
]


def _reset() -> None:
    st.session_state.messages = []
    st.session_state.chat_extras = {}
    st.session_state.chat_last_results = []
    st.session_state.chat_last_job = ""


def _job_cards(conn, ids: list[str], scores: dict, key: str) -> None:
    for n, jid in enumerate(ids, 1):
        j = db.get_job(conn, jid)
        if j is None:
            continue
        m = scores.get(jid)
        pill = f'<span class="fit-pill fit-{m.band.split()[0].lower()}">{m.score} · {m.band}</span>' if m else ""
        with st.container(border=True):
            c1, c2 = st.columns([5, 1], vertical_alignment="center")
            c1.markdown(
                f'<div class="board-card-company">{n}. {html.escape(j.company)}</div>'
                f'<div class="job-title-row"><a class="job-title" href="{html.escape(j.url)}" target="_blank">'
                f'{html.escape(j.title)}</a>{pill}</div>'
                f'<div class="board-card-meta">{html.escape(j.location or "n/a")}</div>', unsafe_allow_html=True)
            c2.markdown(f'<a class="apply-btn apply-full" data-apply-id="{jid}" href="{html.escape(j.apply_url)}" '
                        'target="_blank" rel="noopener">Apply ↗</a>', unsafe_allow_html=True)
            with c2.container(key=f"op_{jid}_{key}_{n}"):  # hidden: records the Apply click
                if st.button("opened", key=f"opened_{jid}_{key}_{n}"):
                    db.mark_opened(conn, jid)


def _document(conn, doc: dict, key: str) -> None:
    kind = {"resume": "Resume", "prep": "Interview prep"}.get(doc["kind"], "Cover letter")
    with st.expander(f"{kind} for {doc['name']}", expanded=True):
        st.markdown(doc["body"]) if doc["kind"] == "prep" else st.text(doc["body"])
        c = st.columns(3)
        stem = cl.file_name(*doc["name"].split(" — ", 1)) if " — " in doc["name"] else "Document.pdf"
        if doc["kind"] == "prep":
            stem = stem.replace("Cover_Letter_", "Interview_prep_").replace(".pdf", ".md")
            c[0].download_button("Download", doc["body"].encode(), stem, "text/markdown", key=f"dlm_{key}",
                                 width="stretch")
        elif doc["kind"] == "resume":
            stem = stem.replace("Cover_Letter_", "Resume_")
            c[0].download_button("Download Word", rt.to_docx(doc["body"]), stem.replace(".pdf", ".docx"),
                                 key=f"dlw_{key}", width="stretch")
        else:
            c[0].download_button("Download PDF", cl.to_pdf(doc["body"], title=f"Cover letter — {doc['name']}"),
                                 stem, "application/pdf", key=f"dlp_{key}", width="stretch")
        c[1].download_button("Download text", doc["body"].encode(), stem.replace(".pdf", ".txt"), "text/plain",
                             key=f"dlt_{key}", width="stretch")
        if c[2].button("Save to this job", key=f"sv_{key}", width="stretch", disabled=doc.get("saved", False)):
            db.save_document(conn, doc["kind"], doc["name"], doc["body"], doc.get("job_id"))
            if doc.get("job_id") and doc["job_id"] not in db.statuses(conn):
                db.set_status(conn, doc["job_id"], "Saved")
            doc["saved"] = True
            st.toast("Saved. It's listed under the job on your Saved or Applied tab.")
            st.rerun()


def _extras(conn, i: int, scores: dict) -> None:
    for k, att in enumerate(st.session_state.chat_extras.get(i, [])):
        if att["type"] == "jobs":
            _job_cards(conn, att["ids"], scores, f"{i}_{k}")
        elif att["type"] == "document":
            _document(conn, att, f"{i}_{k}")


def render(scores: dict) -> None:
    conn = get_conn()
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("chat_extras", {})
    st.session_state.setdefault("chat_last_results", [])

    models = [m for m in llm.available_models()]
    if not models:
        st.warning("The assistant runs on Ollama, which isn't running. Open the Ollama app (or run "
                   "`ollama serve`), then reload this page. Everything else in Sōsuke still works.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
    model = c1.selectbox("Model", models, index=models.index(default), key="chat_model",
                         help="Runs on your computer. qwen3:8b is smarter with tools; llama3.2:3b is faster.")
    c2.button("New chat", width="stretch", on_click=_reset)
    st.caption("Ask Sōsuke to find internships, explain a fit score, save or mark jobs applied, tailor your "
               "resume, or write a cover letter. It only uses your real jobs and resume.")

    for i, m in enumerate(st.session_state.messages):
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                _extras(conn, i, scores)

    prompt = st.chat_input("Ask Sōsuke…", key="chat_in")
    if not st.session_state.messages and not prompt:
        st.caption("Try one:")
        cols = st.columns(len(EXAMPLES))
        for col, ex in zip(cols, EXAMPLES):
            if col.button(ex, key=f"ex_{ex}", width="stretch", type="tertiary"):
                prompt = ex
    if not prompt:
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    ctx = agent.Context.build(conn, prefs(), resume.load_text(), st.session_state.chat_last_results, model,
                              st.session_state.get("chat_last_job", ""))
    turn = agent.Turn()
    with st.chat_message("assistant"):
        note = st.empty()
        try:
            reply = st.write_stream(agent.respond(ctx, st.session_state.messages, status=note.caption, turn=turn))
        except Exception as e:  # noqa: BLE001 (Ollama errors vary; show them, never crash the page)
            reply = f"Sorry, the model ran into a problem: {e}"
            st.error(reply)
        note.empty()
    reply = reply if isinstance(reply, str) else "".join(map(str, reply))
    st.session_state.messages.append({"role": "assistant", "content": reply.strip() or "(no reply)"})
    st.session_state.chat_extras[len(st.session_state.messages) - 1] = ctx.attachments
    st.session_state.chat_last_results = ctx.last_results
    st.session_state.chat_last_job = ctx.last_job
    st.rerun()  # redraw the reply with its job cards and documents
