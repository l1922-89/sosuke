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
/* Minimal two-pane chat: Recents on the left, the conversation on the right. */
.st-key-cc_side { border-right: 1px solid var(--border); padding-right: .6rem; min-height: 72vh; }
.st-key-cc_side [data-testid="stVerticalBlock"] { gap: 0; }
.st-key-cc_side button { justify-content: flex-start; text-align: left; width: 100%; padding: .3rem .5rem;
  min-height: 0; border-radius: 6px; color: var(--text-secondary); font-size: .84rem; }
.st-key-cc_side button p { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: .84rem; }
.st-key-cc_side button:hover { background: var(--surface-muted); color: var(--text-primary); }
.st-key-cc_side [class*="st-key-cc_cur_"] button { background: var(--surface-muted); color: var(--text-primary); }
.st-key-cc_new button p { color: var(--text-primary); font-weight: 500; }
.cc-label { font-size: .7rem; letter-spacing: .04em; text-transform: uppercase; color: var(--text-secondary);
  margin: .9rem 0 .2rem .5rem; }

.st-key-cc_main { max-width: 760px; margin: 0 auto; width: 100%; min-height: calc(100vh - 230px); }
.st-key-cc_main [data-testid="stVerticalBlock"] { gap: .5rem; }
.st-key-cc_head { align-items: flex-end; }
.st-key-cc_head [data-testid="stPopover"] { margin-left: auto; width: fit-content; }
.st-key-cc_head [data-testid="stPopover"] button { border: none; background: transparent; min-height: 0;
  padding: .2rem .35rem; color: var(--text-secondary); }
.st-key-cc_main p, .st-key-cc_main li { font-size: .93rem; line-height: 1.6; }
.st-key-cc_main [data-testid="stChatMessageAvatarUser"],
.st-key-cc_main [data-testid="stChatMessageAvatarAssistant"],
.st-key-cc_main [data-testid="stChatMessageAvatarCustom"] { display: none !important; }
.st-key-cc_main [data-testid="stChatMessage"] { background: transparent; padding: .15rem 0; gap: 0; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--surface-muted); border-radius: 12px; padding: .45rem .85rem;
  margin: 1rem 0 .25rem auto; max-width: 80%; width: fit-content; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) p { margin: 0; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"])
  [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
.st-key-cc_main [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) * {
  overflow: visible; min-height: 0; }
.cc-tool { font-size: .78rem; color: var(--text-secondary); margin: .05rem 0 .2rem; display: flex;
  align-items: center; gap: .45rem; }
.cc-tool::before { content: ""; width: .4rem; height: .4rem; border-radius: 50%; background: var(--accent);
  flex: none; }
.cc-tool.cc-run::before { animation: ccpulse 1s ease-in-out infinite; }
@keyframes ccpulse { 50% { opacity: .25; } }

.st-key-cc_main [class*="st-key-cc_job_"] { padding: .5rem .7rem .6rem; border-radius: 10px; }
.cc-job { display: flex; gap: .6rem; align-items: flex-start; }
.cc-num { color: var(--text-secondary); font-size: .75rem; min-width: .9rem; padding-top: .15rem; }
.cc-job-top { font-size: .86rem; line-height: 1.35; }
.cc-job-top a { color: var(--text-primary); text-decoration: none; } .cc-job-top a:hover { text-decoration: underline; }
.cc-job-meta, .cc-job-why { color: var(--text-secondary); font-size: .76rem; margin-top: .1rem; }
.st-key-cc_main [class*="st-key-cc_job_"] button, .st-key-cc_main [class*="st-key-cc_job_"] .apply-btn {
  min-height: 0; padding: .2rem .35rem; font-size: .76rem; }
.st-key-cc_main [class*="st-key-cc_job_"] button p { font-size: .76rem; }

/* Input pinned to the bottom of the window */
/* Streamlit wraps each container in a stLayoutWrapper, so position the wrappers. */
.st-key-cc_main > [data-testid="stLayoutWrapper"]:has(> .st-key-cc_input) {
  position: sticky; bottom: 0; z-index: 4; margin-top: auto; }
.st-key-cc_main > [data-testid="stLayoutWrapper"]:has(> .st-key-cc_examples) { margin-top: auto; }
.st-key-cc_main > [data-testid="stLayoutWrapper"]:has(> .st-key-cc_examples)
  + [data-testid="stLayoutWrapper"]:has(> .st-key-cc_input) { margin-top: 0; }
.st-key-cc_input { background: var(--page-bg); padding: .6rem 0 .9rem; }
.st-key-cc_main [data-testid="stChatInput"] { border-radius: 14px; border: 1px solid var(--border);
  background: var(--surface); box-shadow: 0 1px 8px rgba(0,0,0,.05); }
.st-key-cc_main [data-testid="stChatInput"] > div { background: transparent; border: none; }
.st-key-cc_main [data-testid="stChatInput"] textarea { font-size: .92rem; background: transparent; }
.st-key-cc_examples { display: flex; flex-flow: row wrap; gap: .4rem; justify-content: center; }
.st-key-cc_examples > div { width: auto !important; flex: 0 0 auto; }
.st-key-cc_examples button { border: 1px solid var(--border); border-radius: 999px; padding: .18rem .7rem;
  min-height: 0; background: transparent; }
.st-key-cc_examples button p { font-size: .78rem; color: var(--text-secondary); }
.st-key-cc_examples button:hover { border-color: var(--accent); }
[class*="st-key-cc_act_"] button { min-height: 0; padding: .1rem .3rem; }
[class*="st-key-cc_act_"] button p { font-size: .74rem; color: var(--text-secondary); }
.st-key-cc_stop button { min-height: 0; padding: 0 .2rem; }
.st-key-cc_stop button p { font-size: .76rem; color: var(--text-secondary); }
.cc-hint { text-align: center; font-size: .7rem; color: var(--text-secondary); margin-top: .1rem; }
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
    _remember(chat_id)
    data = db.load_chat(get_conn(), chat_id) if chat_id else None
    if data:
        st.session_state.messages = data.get("messages", [])
        st.session_state.chat_extras = {int(k): v for k, v in data.get("extras", {}).items()}
        st.session_state.chat_tools = {int(k): v for k, v in data.get("tools", {}).items()}


def _remember(chat_id: int | None) -> None:
    """Keep the open chat in the address bar, so a reload (e.g. switching light/dark) reopens it."""
    if chat_id:
        st.query_params["chat"] = str(chat_id)
    else:
        st.query_params.pop("chat", None)


def _save(conn) -> None:
    data = {"messages": st.session_state.messages, "extras": st.session_state.chat_extras,
            "tools": st.session_state.chat_tools}
    first = next((m["content"] for m in st.session_state.messages if m["role"] == "user"), "New chat")
    st.session_state.chat_id = db.save_chat(conn, st.session_state.get("chat_id"), _title(first), data)
    _remember(st.session_state.chat_id)


def _sidebar(conn) -> None:
    with st.container(key="cc_new"):
        st.button("New chat", key="cc_new_btn", on_click=_open, args=(None,), icon=":material/edit_square:",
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
    if not st.session_state.get("cc_restored"):  # first run after a reload: reopen the chat in the URL
        st.session_state.cc_restored = True
        want = st.query_params.get("chat", "")
        if want.isdigit() and db.load_chat(conn, int(want)) is not None:
            _open(int(want))
    _finish_stopped(conn)
    side, main = st.columns([1, 4.6], gap="medium")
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
    if st.session_state.get("chat_model") not in models:
        st.session_state.chat_model = default
    _options(conn, models)
    model = st.session_state.chat_model

    prompt = st.session_state.pop("cc_pending", None)  # e.g. from a card's Tailor button
    for i, m in enumerate(st.session_state.messages):
        with st.chat_message(m["role"]):
            if m["role"] == "assistant" and st.session_state.chat_tools.get(i):
                st.markdown(_tool_lines(st.session_state.chat_tools[i]), unsafe_allow_html=True)
            st.markdown(m["content"])
            if m["role"] == "assistant":
                _extras(conn, i, scores)
                _actions(i, m["content"], last=i == len(st.session_state.messages) - 1)
    live = st.container()  # the new turn streams here, above the input

    # Suggestions sit above the box, and only on an empty chat that isn't already sending something.
    # A fixed slot, emptied (not just skipped) once the chat starts, so no faded copies linger.
    slot = st.empty()
    if st.session_state.messages or prompt or st.session_state.get("chat_in"):
        slot.empty()
    else:
        with slot.container(key="cc_examples"):
            for ex in EXAMPLES:
                if st.button(ex, key=f"ex_{ex}", type="tertiary"):
                    st.session_state.cc_pending = ex  # rerun first, so the suggestions disappear at once
                    st.rerun()
    with st.container(key="cc_input"):
        typed = st.chat_input("Ask Sōsuke anything…", key="chat_in", disabled=bool(prompt))
        st.markdown(f'<div class="cc-hint">{html.escape(model)} · runs on this computer</div>',
                    unsafe_allow_html=True)
    prompt = typed or prompt
    if not prompt:
        return
    with live:
        _turn(conn, prompt, model)


def _actions(i: int, text: str, last: bool) -> None:
    """Small Copy (and, on the latest answer, Retry) under a reply."""
    with st.container(key=f"cc_act_{i}", horizontal=True, gap="small"):
        with st.popover("Copy", icon=":material/content_copy:", type="tertiary"):
            st.caption("Use the copy icon at the top right of the box.")
            st.code(text, language=None, wrap_lines=True)
        if last and i > 0 and st.button("Retry", key=f"cc_retry_{i}", icon=":material/refresh:", type="tertiary"):
            question = st.session_state.messages[i - 1]["content"]
            del st.session_state.messages[i - 1:]
            st.session_state.chat_extras.pop(i, None)
            st.session_state.chat_tools.pop(i, None)
            st.session_state.cc_pending = question
            st.rerun()


def _finish_stopped(conn) -> None:
    """If the last answer was stopped (Stop clicked mid-reply), keep what had arrived."""
    run = st.session_state.pop("cc_inflight", None)
    if not run:
        return
    text = run["text"].strip()
    st.session_state.messages.append({"role": "assistant",
                                      "content": (text + "\n\n" if text else "") + "*Stopped.*"})
    n = len(st.session_state.messages) - 1
    st.session_state.chat_extras[n] = run["attachments"]
    st.session_state.chat_tools[n] = run["tools"]
    try:
        _save(conn)
    except Exception:  # noqa: BLE001
        pass


def _options(conn, models: list[str]) -> None:
    """One small menu, top right: model, and rename/delete for a saved chat."""
    cid = st.session_state.chat_id
    with st.container(key="cc_head"):
        with st.popover("", icon=":material/tune:", help="Chat options"):
            pick = st.selectbox("Model", models, index=models.index(st.session_state.chat_model), key="cc_model_pick",
                                help="Runs on this computer. qwen3:8b is smarter with tools; llama3.2:3b is faster.")
            st.session_state.chat_model = pick
            if cid:
                title = next((c["title"] for c in db.list_chats(conn) if c["id"] == cid), "")
                new = st.text_input("Chat name", title, key=f"cc_rn_{cid}")
                if new != title:
                    db.rename_chat(conn, cid, new)
                    st.rerun()
                if st.button("Delete this chat", key=f"cc_del_{cid}", type="tertiary"):
                    db.delete_chat(conn, cid)
                    _open(None)
                    st.rerun()


def _turn(conn, prompt: str, model: str) -> None:
    """Send one message, stream the answer, save the conversation."""
    st.session_state.messages.append({"role": "user", "content": prompt})
    ctx = agent.Context.build(conn, prefs(), resume.load_text(), st.session_state.chat_last_results, model,
                              st.session_state.get("chat_last_job", ""))
    turn = agent.Turn()
    llm.mark_chatting()  # background job reading waits while you chat
    run = st.session_state.cc_inflight = {"text": "", "tools": turn.tools_used, "attachments": ctx.attachments}
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        steps = st.empty()
        steps.markdown(_tool_lines([], "Thinking…"), unsafe_allow_html=True)
        body = st.container()
        st.button("Stop", key="cc_stop", icon=":material/stop_circle:", type="tertiary",
                  help="Stop this answer and keep what's written so far")

        def status(label: str) -> None:
            steps.markdown(_tool_lines(turn.tools_used[:-1], label), unsafe_allow_html=True)

        def stream():
            first = True
            for piece in agent.respond(ctx, st.session_state.messages, status=status, turn=turn):
                if first:
                    steps.markdown(_tool_lines(turn.tools_used), unsafe_allow_html=True)
                    first = False
                run["text"] += piece
                yield piece
        try:
            with body:
                reply = st.write_stream(stream())
        except Exception as e:  # noqa: BLE001 (Ollama errors vary; show them, never crash the page)
            reply = f"Sorry, the model ran into a problem: {e}"
            body.error(reply)
    st.session_state.pop("cc_inflight", None)
    llm.mark_chatting()
    reply = reply if isinstance(reply, str) else "".join(map(str, reply))
    st.session_state.messages.append({"role": "assistant", "content": agent.clean_reply(reply) or "(no reply)"})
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
