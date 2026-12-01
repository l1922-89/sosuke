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
    st.session_state.chat_tools = {}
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


DONE = {
    "search_jobs": "Searched your jobs", "explain_score": "Read the fit score", "save_job": "Saved the job",
    "mark_applied": "Moved it to Applied", "tailor_resume": "Tailored your resume",
    "write_cover_letter": "Wrote a cover letter", "interview_prep": "Wrote an interview prep sheet",
    "upcoming_dates": "Checked your dates", "skill_gaps": "Compared skills across your jobs",
}

CSS = """<style>
.st-key-cc { max-width: 860px; margin: 0 auto; }
.st-key-cc [data-testid="stChatMessageAvatarUser"],
.st-key-cc [data-testid="stChatMessageAvatarAssistant"],
.st-key-cc [data-testid="stChatMessageAvatarCustom"] { display: none !important; }
.st-key-cc [data-testid="stChatMessage"] { background: transparent; padding: .35rem 0; gap: 0; }
.st-key-cc [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--surface-muted); border: 1px solid var(--border); border-radius: 12px;
  padding: .6rem .95rem; margin: 1.1rem 0 .4rem auto; max-width: 85%; width: fit-content; }
.st-key-cc [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) p { margin: 0; }
.st-key-cc [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) * { overflow: visible;
  min-height: 0; }
.cc-head { display: flex; align-items: center; gap: .55rem; font-family: ui-monospace, SFMono-Regular, Menlo,
  monospace; font-size: .86rem; color: var(--text-secondary); }
.cc-head b { color: var(--text-primary); font-weight: 600; }
.cc-spark { width: .62rem; height: .62rem; border-radius: 2px; background: var(--accent); transform: rotate(45deg); }
.cc-welcome { border: 1px solid var(--accent); border-radius: 12px; padding: 1rem 1.15rem; margin: .8rem 0 1rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .85rem; color: var(--text-secondary); }
.cc-welcome b { color: var(--text-primary); font-size: .95rem; }
.cc-welcome ul { margin: .5rem 0 0 1rem; padding: 0; } .cc-welcome li { margin: .15rem 0; }
.cc-tool { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .82rem;
  color: var(--text-secondary); margin: .1rem 0 .15rem; display: flex; align-items: center; gap: .5rem; }
.cc-tool::before { content: ""; width: .5rem; height: .5rem; border-radius: 50%; background: var(--accent);
  flex: none; }
.cc-tool.cc-run::before { animation: ccpulse 1s ease-in-out infinite; }
.cc-tool b { color: var(--text-primary); font-weight: 600; }
@keyframes ccpulse { 50% { opacity: .25; } }
.st-key-cc [data-testid="stChatInput"] { border-radius: 14px; border: 1px solid var(--border);
  background: var(--surface); box-shadow: 0 1px 6px rgba(0,0,0,.05); }
.st-key-cc [data-testid="stChatInput"] textarea { font-size: .95rem; }
.st-key-cc .st-key-cc_examples button { justify-content: flex-start; font-family: ui-monospace, SFMono-Regular,
  Menlo, monospace; font-size: .82rem; color: var(--text-secondary); padding: .15rem 0; min-height: 0; }
.st-key-cc .st-key-cc_examples button:hover { color: var(--text-primary); }
.cc-hint { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .75rem;
  color: var(--text-secondary); margin-top: .3rem; }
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


def render(scores: dict) -> None:
    with st.container(key="cc"):
        _render(scores)


def _render(scores: dict) -> None:
    conn = get_conn()
    st.markdown(CSS, unsafe_allow_html=True)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("chat_extras", {})
    st.session_state.setdefault("chat_tools", {})
    st.session_state.setdefault("chat_last_results", [])

    models = [m for m in llm.available_models()]
    if not models:
        st.warning("The assistant runs on Ollama, which isn't running. Open the Ollama app (or run "
                   "`ollama serve`), then reload this page. Everything else in Sōsuke still works.")
        return
    default = llm.DEFAULT_MODEL if llm.DEFAULT_MODEL in models else models[0]
    model = st.session_state.get("chat_model", default)
    c1, c2, c3 = st.columns([5, 2, 1.2], vertical_alignment="center")
    c1.markdown(f'<div class="cc-head"><span class="cc-spark"></span><b>Sōsuke</b> assistant · '
                f'{html.escape(model)} · runs on this computer</div>', unsafe_allow_html=True)
    c2.selectbox("Model", models, index=models.index(default), key="chat_model", label_visibility="collapsed",
                 help="qwen3:8b is smarter with tools; llama3.2:3b is faster.")
    c3.button("New chat", width="stretch", on_click=_reset)

    prompt = None
    if not st.session_state.messages:
        name = (prefs().name or "").split(" ")[0]
        st.markdown(
            f'<div class="cc-welcome"><b>Welcome{", " + html.escape(name) if name else ""}.</b><br>'
            "I'm your internship assistant. I can see your job feed, fit scores, tracker and resume, "
            "and I can act on them:<ul><li>find and explain internships</li><li>save jobs or mark them "
            "applied</li><li>tailor your resume and write cover letters</li><li>prep you for interviews"
            "</li></ul></div>", unsafe_allow_html=True)
        with st.container(key="cc_examples", gap=None):
            for ex in EXAMPLES:
                if st.button(f"› {ex}", key=f"ex_{ex}", type="tertiary"):
                    prompt = ex

    for i, m in enumerate(st.session_state.messages):
        with st.chat_message(m["role"]):
            if m["role"] == "assistant" and st.session_state.chat_tools.get(i):
                st.markdown(_tool_lines(st.session_state.chat_tools[i]), unsafe_allow_html=True)
            st.markdown(m["content"])
            if m["role"] == "assistant":
                _extras(conn, i, scores)

    typed = st.chat_input("Ask Sōsuke anything about your internships…", key="chat_in")
    st.markdown('<div class="cc-hint">Uses only your real jobs and resume · nothing is sent anywhere</div>',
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
    st.rerun()  # redraw the reply with its job cards and documents
