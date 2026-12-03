"""Resume and Cover letter tabs, following KTProject's flow, tied to Sōsuke's jobs."""
from __future__ import annotations

import base64
import html

import streamlit as st

from .. import ats, db, descriptions, resume
from .. import coverletter as cl
from .. import resumetailor as rt

CL_EXAMPLE = """{date}

Dear {hiring_manager},

I'm excited to apply for the {role} position at {company}. [Why this company interests you.]

[A paragraph about your most relevant experience.] I've built strong skills in {skills}, which line up with what your team is looking for.

[A closing line about what you'd bring and your availability.]

Thank you for your time and consideration.

Sincerely,
[Your name]"""


# ---------------------------------------------------------------- shared
def _local_models() -> list[dict]:
    """On-device Ollama models only: your resume never leaves this computer."""
    return [m for m in cl.ollama_models() if not m["cloud"]]


def _model_pick(conn, key: str) -> str | None:
    models = _local_models()
    if not models:
        st.caption("To write with AI, open Ollama (free, ollama.com), then reload this page.")
        return None
    names = [m["name"] for m in models]
    saved = db.get_setting(conn, "doc_model", "")
    default = saved if saved in names else ("qwen3:8b" if "qwen3:8b" in names else names[0])
    sizes = {m["name"]: f"{m['size_gb']} GB, on this computer" for m in models}
    model = st.selectbox("Model", names, names.index(default), key=key, format_func=lambda n: f"{n} · {sizes[n]}",
                         help="Bigger models write better; smaller ones are faster.")
    if model != saved:
        db.set_setting(conn, "doc_model", model)
    return model


def job_picker(conn, jobs: list, scores: dict, key: str):
    """Pick one of your jobs (tracked first, then best fit). Returns (job, description)."""
    tracked = db.statuses(conn)
    order = sorted(jobs, key=lambda j: (j.id not in tracked, -(scores[j.id].score if j.id in scores else 0)))
    for jid in tracked:  # tracked jobs that no longer pass the feed filters
        if all(j.id != jid for j in order):
            j = db.get_job(conn, jid)
            if j:
                order.insert(0, j)
    ids = [None] + [j.id for j in order]
    by_id = {j.id: j for j in order}

    def label(i):
        if i is None:
            return "— Paste a posting instead —"
        j = by_id[i]
        tag = f" [{tracked[i]['status']}]" if i in tracked else ""
        sc = f"{scores[i].score} · " if i in scores else ""
        return f"{sc}{j.company} — {j.title}{tag}"

    if st.session_state.get(key, ids[0]) not in ids:  # job no longer listed
        st.session_state.pop(key)
    if key not in st.session_state:
        want = st.session_state.get("doc_job")
        st.session_state[key] = want if want in ids else (ids[1] if len(ids) > 1 else None)
    pick = st.selectbox("Job", ids, format_func=label, key=key)
    st.session_state["doc_job"] = pick
    if pick is None:
        return None, st.text_area("Job description", height=200, key=f"{key}_jd",
                                  placeholder="Paste any job posting here.")
    job = by_id[pick]
    desc = (job.description or "").strip()
    if not desc:
        with st.spinner("Reading the posting…"):
            desc = descriptions.text_for(job.url)
        if desc:
            conn.execute("UPDATE jobs SET description = ? WHERE id = ?", (desc, job.id))
            conn.commit()
    if not desc:
        st.caption("Couldn't read this posting automatically. Paste the description below.")
    desc = st.text_area("Job description (edit or paste)", desc, height=160, key=f"{key}_jd_{pick}")
    st.caption(f"[Open the posting ↗]({job.apply_url})")
    return job, desc


def _resume_source(conn, key: str) -> str:
    base = resume.load_text()
    versions = db.documents(conn, "resume")
    if versions:
        opts = [None] + [v["id"] for v in versions]
        names = {v["id"]: v["name"] for v in versions}
        pick = st.selectbox("Start from", opts, key=f"{key}_ver",
                            format_func=lambda i: "My uploaded resume" if i is None else f"Saved: {names[i]}")
        if pick is not None:
            base = next(v["body"] for v in versions if v["id"] == pick)
    if not base.strip():
        st.info("Upload your resume on the Profile tab first.")
    elif not versions:
        first = next((ln.strip() for ln in base.splitlines() if ln.strip()), "")
        st.caption(f"Using your uploaded resume ({html.escape(first[:40])}, {len(base.split())} words). "
                   "Upload a different one on the Profile tab.")
    return base


# ---------------------------------------------------------------- resume tab
def resume_tab(conn, jobs, scores) -> None:
    st.caption("Make a version of your resume for one job. Sōsuke keeps your sections, titles, dates and "
               "numbers exactly as written, rewords bullets with the posting's words and puts your most "
               "relevant experience first. It never adds anything you haven't done.")
    st.subheader("1. The job")
    job, jd = job_picker(conn, jobs, scores, "rt_job")
    st.subheader("2. Your resume")
    base = _resume_source(conn, "rt")
    if base.strip() and not jd.strip():
        st.caption("Pick a job or paste a posting above to continue.")
    if not base.strip() or not jd.strip():
        return
    try:
        res = ats.analyze_text(base, jd)
    except ValueError as e:
        st.caption(str(e))
        return
    st.markdown(f'<div class="fit-reason"><b>Resume match for this posting: {res["overall_score"]:.0f}</b> '
                f'· keyword coverage {res["keyword_coverage_score"]:.0f}%</div>', unsafe_allow_html=True)

    st.subheader("3. Tailor it")
    model = _model_pick(conn, "rt_model")
    if not model:
        return
    missing = [kw["keyword"] for kw in res["missing_keywords"]]
    confirmed = st.multiselect("Missing keywords you really do have (only these get added)", missing,
                               key=f"rt_conf_{st.session_state.get('doc_job')}",
                               help="Leave a keyword out if you can't back it up in an interview.") if missing else []
    request = st.text_area("Anything else to change? (optional)", key="rt_req", height=80,
                           placeholder="e.g. Lead with my product internship, shorten to one page, stronger verbs")
    dkey = f"rt_draft_{st.session_state.get('doc_job')}"
    draft = st.session_state.get(dkey, "")
    b1, b2, _ = st.columns([1, 1, 2])
    go = b1.button("Rewrite my resume" if not draft else "Start over", type="primary", key="rt_go", width="stretch")
    again = draft and b2.button("Revise this draft", key="rt_rev", width="stretch", disabled=not request.strip())
    if go or again:
        with st.spinner(f"Rewriting with {model}… this can take a minute or two."):
            try:
                st.session_state[dkey] = rt.tailor_resume(model, base, jd, confirmed, request,
                                                          current=draft if again else "")
            except RuntimeError as e:
                st.error(f"Ollama couldn't rewrite it: {e}")
            else:
                st.session_state.pop(f"{dkey}_edit", None)
                st.rerun()
    if not draft:
        return

    st.subheader("4. Review and download")
    text = st.text_area("Tailored resume (edit anything)", value=draft, height=420, key=f"{dkey}_edit")
    extra = rt.added_claims(text, base, jd, confirmed)
    if extra:
        st.warning("Check before using: this mentions " + ", ".join(extra)
                   + ", which isn't on your original resume. Remove it unless it's true.")
    try:
        new = ats.analyze_text(text, jd)
        st.caption(f"Match score: {res['overall_score']:.0f} before → **{new['overall_score']:.0f}** after")
        before = {k["keyword"] for k in res["matched_keywords"]}
        gained = [k["keyword"] for k in new["matched_keywords"] if k["keyword"] not in before]
        still = [k["keyword"] for k in new["missing_keywords"]]
        if gained:
            st.caption("Posting keywords now on your resume: " + ", ".join(gained))
        if still:
            st.caption("Still missing (add only if true, using the box above): " + ", ".join(still[:12]))
    except ValueError:
        pass
    co = job.company if job else "job"
    fname = cl.file_name(co, job.title if job else "").replace("Cover_Letter_", "Resume_").replace(".pdf", "")
    d1, d2, d3, _ = st.columns([1, 1, 1.3, 1])
    d1.download_button("Download Word", rt.to_docx(text), f"{fname}.docx",
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       key="rt_docx", width="stretch")
    d2.download_button("Download text", text.encode(), f"{fname}.txt", "text/plain", key="rt_txt", width="stretch")
    if d3.button("Save version" + (" for this job" if job else ""), key="rt_save", width="stretch"):
        name = f"{job.company} — {job.title}" if job else "Tailored resume"
        db.save_document(conn, "resume", name, text, job.id if job else None)
        if job and job.id not in db.statuses(conn):
            db.set_status(conn, job.id, "Saved")
        st.toast(f"Saved “{name}”. Find it under Start from, and on your Saved and Applied tabs.")
        st.rerun()


# ---------------------------------------------------------------- cover letter tab
def letter_tab(conn, jobs, scores, your_name: str = "") -> None:
    st.caption("Your template and writing sample stay on this computer, so you only enter them once.")
    st.subheader("1. The job")
    job, jd = job_picker(conn, jobs, scores, "cl_job")
    j1, j2, j3 = st.columns(3)
    jid = job.id if job else "paste"
    company = j1.text_input("Company", job.company if job else "", key=f"cl_co_{jid}")
    role = j2.text_input("Role", job.title if job else "", key=f"cl_ro_{jid}")
    manager = j3.text_input("Hiring manager (optional)", key=f"cl_hm_{jid}")

    st.subheader("2. Your resume")
    resume_text = _resume_source(conn, "cl")

    st.subheader("3. Your template")
    up = st.file_uploader("Upload your template (Word, PDF or text file)", type=cl.TEMPLATE_TYPES, key="cl_tpl_file")
    if up is not None and st.session_state.get("cl_tpl_seen") != up.file_id:
        st.session_state["cl_tpl_seen"] = up.file_id
        try:
            tpl = cl.template_from_file(up.name, up.getvalue())
            db.set_setting(conn, "cl_template", tpl)
            db.set_setting(conn, "cl_template_docx", base64.b64encode(up.getvalue()).decode()
                           if up.name.lower().endswith(".docx") else "")
            st.session_state["cl_template_text"] = tpl
            st.success(f"Loaded your template from {up.name}. You can edit it below.")
        except ValueError as e:
            st.error(str(e))
    st.markdown('<div class="cl-placeholders">' + "".join(
        f"<span><code>{html.escape(k)}</code> {html.escape(v)}</span>" for k, v in cl.PLACEHOLDERS.items())
        + "</div>", unsafe_allow_html=True)
    template = st.text_area("Template (or type / paste it here)",
                            db.get_setting(conn, "cl_template", "") or CL_EXAMPLE, height=240, key="cl_template_text")
    if template != db.get_setting(conn, "cl_template", ""):
        db.set_setting(conn, "cl_template", template)

    st.subheader("4. Write the letter")
    models = _local_models()
    ways = (["Write with AI (Ollama)"] if models else []) + ["Fill my template (no AI)"]
    way = st.radio("How", ways, horizontal=True, key="cl_way")
    use_ai = way.startswith("Write with AI")
    model = _model_pick(conn, "cl_model") if use_ai else None
    voice = db.get_setting(conn, "cl_voice", "")
    if use_ai:
        with st.expander("Make it sound like me" + (" · sample saved" if voice.strip() else "")):
            st.caption("Paste something you wrote yourself: an old cover letter, an essay, a LinkedIn post. "
                       "The AI copies your tone and wording, not the facts.")
            v = st.text_area("Your writing sample", voice, height=160, key="cl_voice_in", label_visibility="collapsed")
            if v != voice:
                db.set_setting(conn, "cl_voice", v)
                voice = v
        terms = cl.shared_skills(resume_text, jd, limit=10)
        if terms:
            st.caption("Posting keywords it will work in (you have these): " + ", ".join(terms))

    dkey = f"cl_draft_{jid}"
    if st.button("Write cover letter", type="primary", key="cl_go"):
        missing = [n for n, v in [("job description", jd), ("company", company), ("role", role)] if not v.strip()]
        if use_ai and not resume_text.strip():
            missing.append("resume")
        if missing:
            st.error("Add the " + ", ".join(missing) + " first.")
        else:
            if use_ai:
                with st.spinner(f"Writing with {model}… this can take a minute or two."):
                    try:
                        st.session_state[dkey] = cl.write_letter_from_template(
                            model, resume_text, jd, template, company, role, manager, voice)
                    except RuntimeError as e:
                        st.error(f"Ollama couldn't write the letter: {e}")
            else:
                st.session_state[dkey] = cl.fill_template(
                    template, cl.fields_for(company, role, manager, cl.shared_skills(resume_text, jd)))
            st.session_state.pop(f"{dkey}_edit", None)
            st.rerun()

    if not st.session_state.get(dkey):
        return
    st.subheader("5. Review and download")
    draft = st.text_area("Your letter (edit anything before downloading)", st.session_state[dkey],
                         height=380, key=f"{dkey}_edit")
    if "{" in draft and "}" in draft:
        st.caption("Heads up: the letter still has a {placeholder} in it.")
    unbacked = cl.unbacked_skills(draft, resume_text, jd)
    if unbacked:
        st.warning("Check before sending: the letter mentions " + ", ".join(unbacked) + ", which "
                   + ("isn't" if len(unbacked) == 1 else "aren't")
                   + " on your resume. Remove it or add it to your resume if it's true.")
    if models:
        with st.expander("Ask the AI to make it stronger"):
            req = st.text_area("What should change?", key="cl_req", height=90,
                               placeholder="e.g. Make the opening less generic, mention my data project first, "
                                           "cut it to 250 words, sound more confident")
            r1, r2 = st.columns(2)
            if r1.button("Revise letter", key="cl_rev", disabled=not req.strip(), width="stretch"):
                m = model or models[0]["name"]
                with st.spinner(f"Revising with {m}…"):
                    try:
                        new = cl.revise_letter(m, draft, req, resume_text, jd, voice)
                    except RuntimeError as e:
                        st.error(f"Ollama couldn't revise it: {e}")
                    else:
                        st.session_state[f"{dkey}_prev"] = draft
                        st.session_state[dkey] = new
                        st.session_state.pop(f"{dkey}_edit", None)
                        st.rerun()
            if st.session_state.get(f"{dkey}_prev") and r2.button("Undo last revision", key="cl_undo",
                                                                  width="stretch"):
                st.session_state[dkey] = st.session_state.pop(f"{dkey}_prev")
                st.session_state.pop(f"{dkey}_edit", None)
                st.rerun()
    tpl_docx = db.get_setting(conn, "cl_template_docx", "")
    d1, d2, d3 = st.columns(3)
    d1.download_button("Download PDF", cl.to_pdf(draft, title=f"Cover letter — {company}"),
                       cl.file_name(company, role), "application/pdf", key="cl_dl", width="stretch")
    d2.download_button("Download Word", cl.to_docx(draft, base64.b64decode(tpl_docx) if tpl_docx else None),
                       cl.file_name(company, role).replace(".pdf", ".docx"),
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       key="cl_dlw", width="stretch",
                       help="Uses your Word template's fonts and layout" if tpl_docx else None)
    if d3.button("Save to this job" if job else "Save letter", key="cl_save", width="stretch"):
        db.save_document(conn, "letter", f"{company} — {role}", draft, job.id if job else None)
        if job and job.id not in db.statuses(conn):
            db.set_status(conn, job.id, "Saved")
        st.toast("Saved. It's listed on your Saved and Applied tabs.")
        st.rerun()
