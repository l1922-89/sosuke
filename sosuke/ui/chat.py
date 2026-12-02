"""Assistant tab: chat with Sōsuke, which can search your jobs and act on them.

The conversation lives in st.session_state.messages as {"role", "content"} dicts.
Job cards and documents a reply produced are kept beside it in
st.session_state.chat_extras (keyed by message index), so they redraw on reruns.
"""
from __future__ import annotations

import html

import streamlit as st

from .. import agent, db, llm, location, resume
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
    st.session_state.chat_tools = {}
    st.session_state.chat_last_results = []
    st.session_state.chat_last_job = ""


WHERE = {"home": "Home area", "remote": "Remote", "other": "Relocation"}


def _job_cards(conn, ids: list[str], scores: dict, key: str) -> None:
    """Compact job rows under a reply: the details live here, so the reply text can stay short."""
    saved = db.statuses(conn)
    for n, jid in enumerate(ids, 1):
        j = db.get_job(conn, jid)
        if j is None:
            continue
        m = scores.get(jid)
        pill = f'<span class="fit-pill fit-{m.band.split()[0].lower()}">{m.score} · {m.band}</span>' if m else ""
        group = j.location_group or location.classify(j.location, "", prefs().home_areas, j.remote, j.title)[0]
        where = " · ".join(x for x in (WHERE.get(group, ""), j.location) if x)
        why = m.reason if m else ""
        with st.container(border=True, key=f"cc_job_{key}_{n}"):
            c1, c2 = st.columns([5, 2.2], vertical_alignment="center")
            c1.markdown(
                f'<div class="cc-job"><span class="cc-num">{n}</span><div>'
                f'<div class="cc-job-top"><b>{html.escape(j.company)}</b> · '
                f'<a href="{html.escape(j.url)}" target="_blank">{html.escape(j.title)}</a> {pill}</div>'
                f'<div class="cc-job-meta">{html.escape(where)}</div>'
                + (f'<div class="cc-job-why">{html.escape(why)}</div>' if why else "")
                + "</div></div>", unsafe_allow_html=True)
            b1, b2, b3 = c2.columns(3, gap="small")
            b1.markdown(f'<a class="apply-btn apply-full" data-apply-id="{jid}" href="{html.escape(j.apply_url)}" '
                        'target="_blank" rel="noopener">Apply</a>', unsafe_allow_html=True)
            is_saved = jid in saved
            if b2.button("Saved" if is_saved else "Save", key=f"cs_{key}_{n}", disabled=is_saved, width="stretch"):
                db.set_status(conn, jid, "Saved")
                st.rerun()
            if b3.button("Tailor", key=f"ct_{key}_{n}", width="stretch", help="Tailor your resume for this job"):
                st.session_state.cc_pending = f"Tailor my resume for {j.company} — {j.title}"
                st.rerun()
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


DONE = {
    "search_jobs": "Searched your jobs", "explain_score": "Read the fit score", "save_job": "Saved the job",
    "mark_applied": "Moved it to Applied", "tailor_resume": "Tailored your resume",
    "write_cover_letter": "Wrote a cover letter", "interview_prep": "Wrote an interview prep sheet",
    "upcoming_dates": "Checked your dates", "skill_gaps": "Compared skills across your jobs",
}

CSS = """<style>
/* Two panes: Recents on the left, the conversation on the right (Claude Code style). */
.st-key-cc_side { border-right: 1px solid var(--border); padding-right: 1rem; min-height: 70vh; }
.st-key-cc_side button { justify-content: flex-start; text-align: left; width: 100%; padding: .38rem .6rem;
  min-height: 0; border-radius: 8px; color: var(--text-primary); font-size: .9rem;
  border: none !important; background: transparent; box-shadow: none; }
.st-key-cc_side button p { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.st-key-cc_side button:hover { background: var(--surface-muted); }
.st-key-cc_side [class*="st-key-cc_cur_"] button { background: var(--surface-muted); font-weight: 600; }
.st-key-cc_side [data-testid="stVerticalBlock"] { gap: .1rem; }
.cc-label { font-size: .75rem; color: var(--text-secondary); margin: 1rem 0 .25rem .6rem; }
.st-key-cc_main { max-width: 820px; margin: 0 auto; width: 100%; }
.cc-title { font-size: 1rem; font-weight: 600; color: var(--text-primary); white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }
.cc-job { display: flex; gap: .7rem; align-items: flex-start; font-size: .9rem; }
.cc-num { color: var(--text-secondary); font-size: .8rem; min-width: 1rem; padding-top: .1rem; }
.cc-job-top a { color: var(--text-primary); text-decoration: none; } .cc-job-top a:hover { text-decoration: underline; }
.cc-job-meta { color: var(--text-secondary); font-size: .8rem; margin-top: .1rem; }
.cc-job-why { color: var(--text-secondary); font-size: .8rem; margin-top: .15rem; }
.st-key-cc_main [class*="st-key-cc_job_"] { padding: .55rem .8rem; }
.st-key-cc_main [class*="st-key-cc_job_"] button, .st-key-cc_main [class*="st-key-cc_job_"] .apply-btn {
  min-height: 0; padding: .25rem .4rem; font-size: .8rem; }
.cc-hello { text-align: center; margin: 14vh 0 1.6rem; font-family: Georgia, "Times New Roman", serif;
  font-size: 2rem; color: var(--text-primary); }
.cc-sub { text-align: center; color: var(--text-secondary); font-size: .92rem; margin: -1rem 0 1.4rem; }
.st-key-cc_examples { display: flex; flex-flow: row wrap; justify-content: center; gap: .45rem; }
.st-key-cc_examples > div { width: auto !important; flex: 0 0 auto; }
.st-key-cc_examples button { border: 1px solid var(--border); border-radius: 999px; padding: .3rem .85rem;
  min-height: 0; font-size: .84rem; color: var(--text-secondary); background: transparent; }
.st-key-cc_examples button:hover { color: var(--text-primary); border-color: var(--accent); }
.st-key-cc_main [data-testid="stChatMessageAvatarUser"],
.st-key-cc_main [data-testid="stChatMessageAvatarAssistant"],
.st-key-cc_main [data-testid="stChatMessageAvatarCustom"] { display: none !important; }
.st-key-cc_main [data-testid="stChatMessage"] { background: transparent; padding: .3rem 0; gap: 0; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--surface-muted); border-radius: 14px; padding: .55rem .95rem;
  margin: 1.2rem 0 .5rem auto; max-width: 80%; width: fit-content; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) p { margin: 0; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) * {
  overflow: visible; min-height: 0; }
.cc-tool { font-size: .84rem; color: var(--text-secondary); margin: .1rem 0 .3rem; display: flex;
  align-items: center; gap: .5rem; }
.cc-tool::before { content: ""; width: .45rem; height: .45rem; border-radius: 50%; background: var(--accent);
  flex: none; }
.cc-tool.cc-run::before { animation: ccpulse 1s ease-in-out infinite; }
@keyframes ccpulse { 50% { opacity: .25; } }
.st-key-cc_main [data-testid="stChatInput"] { border-radius: 16px; border: 1px solid var(--border);
  background: var(--surface); box-shadow: 0 2px 10px rgba(0,0,0,.06); }
.st-key-cc_main [data-testid="stChatInput"] > div { background: transparent; border: none; }
.st-key-cc_main [data-testid="stChatInput"] textarea { font-size: .95rem; background: transparent; }
.cc-hint { text-align: center; font-size: .74rem; color: var(--text-secondary); margin-top: .4rem; }
.st-key-cc_head [data-testid="stSelectbox"] > div > div { min-height: 0; border: none; background: transparent;
  font-size: .82rem; color: var(--text-secondary); }
</style>"""


def _tool_lines(names: list[str], running: str = "") -> str:
    done = "".join(f'<div class="cc-tool"><b>{html.escape(DONE.get(n, n))}</b></div>'
                   for n in dict.fromkeys(names))
    run = f'<div class="cc-tool cc-run">{html.escape(running)}</div>' if running else ""
    return done + run


def _extras(conn, i: int, scores: dict) -> None:
    for k, att in enumerate(st.session_state.chat_extras.get(i, [])):
        if att["type"] == "jobs":
            _job_cards(conn, att["ids"], scores, f"{i}_{k}")
        elif att["type"] == "document":
            _document(conn, att, f"{i}_{k}")


def _title(text: str) -> str:
    """A short conversation title from the first message, cut at a word boundary."""
    text = " ".join(text.split())
    return text if len(text) <= 42 else text[:42].rsplit(" ", 1)[0] + "…"


def _open(chat_id: int | None) -> None:
    """Switch to a saved conversation (or a blank one when chat_id is None)."""
    _reset()
    st.session_state.chat_id = chat_id
    data = db.load_chat(get_conn(), chat_id) if chat_id else None
    if data:
        st.session_state.messages = data.get("messages", [])
        st.session_state.chat_extras = {int(k): v for k, v in data.get("extras", {}).items()}
        st.session_state.chat_tools = {int(k): v for k, v in data.get("tools", {}).items()}


def _save(conn) -> None:
    data = {"messages": st.session_state.messages, "extras": st.session_state.chat_extras,
            "tools": st.session_state.chat_tools}
    first = next((m["content"] for m in st.session_state.messages if m["role"] == "user"), "New chat")
    st.session_state.chat_id = db.save_chat(conn, st.session_state.get("chat_id"), _title(first), data)


def _sidebar(conn) -> None:
    st.button("New chat", key="cc_new", on_click=_open, args=(None,), icon=":material/edit_square:",
              type="tertiary")
    chats = db.list_chats(conn)
    if chats:
        st.markdown('<div class="cc-label">Recents</div>', unsafe_allow_html=True)
    cur = st.session_state.get("chat_id")
    for c in chats:
        with st.container(key=f"cc_cur_{c['id']}" if c["id"] == cur else f"cc_row_{c['id']}"):
            st.button(c["title"], key=f"cc_open_{c['id']}", on_click=_open, args=(c["id"],), help=c["title"],
                      type="tertiary")


def render(scores: dict) -> None:
    conn = get_conn()
    st.markdown(CSS, unsafe_allow_html=True)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("chat_extras", {})
    st.session_state.setdefault("chat_tools", {})
    st.session_state.setdefault("chat_last_results", [])
    st.session_state.setdefault("chat_id", None)
    side, main = st.columns([1, 3.6], gap="medium")
    with side, st.container(key="cc_side"):
        _sidebar(conn)
    with main, st.container(key="cc_main"):
        _conversation(conn, scores)


def _conversation(conn, scores: dict) -> None:
    models = [m for m in llm.available_models()]
    if not models:
        st.warning("The assistant runs on Ollama, which isn't running. Open the Ollama app (or run "
                   "`ollama serve`), then reload this page. Everything else in Sōsuke still works.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    cid = st.session_state.chat_id
    title = next((c["title"] for c in db.list_chats(conn) if c["id"] == cid), "") if cid else ""
    with st.container(key="cc_head"):
        h1, h2, h3 = st.columns([5, 1.6, .5], vertical_alignment="center")
        h1.markdown(f'<div class="cc-title">{html.escape(title)}</div>', unsafe_allow_html=True)
        model = h2.selectbox("Model", models, index=models.index(default), key="chat_model",
                             label_visibility="collapsed",
                             help="Runs on this computer. qwen3:8b is smarter with tools; llama3.2:3b is faster.")
        if cid:
            with h3.popover("", icon=":material/more_horiz:"):
                new = st.text_input("Rename", title, key=f"cc_rn_{cid}")
                if new != title:
                    db.rename_chat(conn, cid, new)
                    st.rerun()
                if st.button("Delete chat", key=f"cc_del_{cid}", type="primary"):
                    db.delete_chat(conn, cid)
                    _open(None)
                    st.rerun()

    prompt = st.session_state.pop("cc_pending", None)  # e.g. from a card's Tailor button

    for i, m in enumerate(st.session_state.messages):
        with st.chat_message(m["role"]):
            if m["role"] == "assistant" and st.session_state.chat_tools.get(i):
                st.markdown(_tool_lines(st.session_state.chat_tools[i]), unsafe_allow_html=True)
            st.markdown(m["content"])
            if m["role"] == "assistant":
                _extras(conn, i, scores)

    typed = st.chat_input("Ask Sōsuke anything…", key="chat_in")
    if not st.session_state.messages:
        with st.container(key="cc_examples"):
            for ex in EXAMPLES:
                if st.button(ex, key=f"ex_{ex}", type="tertiary"):
                    prompt = ex
    st.markdown('<div class="cc-hint">Runs on this computer and only uses your real jobs and resume.</div>',
                unsafe_allow_html=True)
    prompt = typed or prompt
    if not prompt:
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    ctx = agent.Context.build(conn, prefs(), resume.load_text(), st.session_state.chat_last_results, model,
                              st.session_state.get("chat_last_job", ""))
    turn = agent.Turn()
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        steps = st.empty()
        steps.markdown(_tool_lines([], "Thinking…"), unsafe_allow_html=True)

        def status(label: str) -> None:
            steps.markdown(_tool_lines(turn.tools_used[:-1], label), unsafe_allow_html=True)

        def stream():
            first = True
            for piece in agent.respond(ctx, st.session_state.messages, status=status, turn=turn):
                if first:
                    steps.markdown(_tool_lines(turn.tools_used), unsafe_allow_html=True)
                    first = False
                yield piece
        try:
            reply = st.write_stream(stream())
        except Exception as e:  # noqa: BLE001 (Ollama errors vary; show them, never crash the page)
            reply = f"Sorry, the model ran into a problem: {e}"
            st.error(reply)
    reply = reply if isinstance(reply, str) else "".join(map(str, reply))
    st.session_state.messages.append({"role": "assistant", "content": reply.strip() or "(no reply)"})
    n = len(st.session_state.messages) - 1
    st.session_state.chat_extras[n] = ctx.attachments
    st.session_state.chat_tools[n] = list(turn.tools_used)
    st.session_state.chat_last_results = ctx.last_results
    st.session_state.chat_last_job = ctx.last_job
    try:
        _save(conn)  # every conversation is kept in Recents (data/sosuke.db, on this computer)
    except Exception:  # noqa: BLE001 (e.g. a job refresh is holding the database): keep chatting, save next turn
        st.toast("Couldn't save this chat to Recents yet; it will save after your next message.")
    st.rerun()  # redraw the reply with its job cards and documents
