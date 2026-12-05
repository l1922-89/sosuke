# Sōsuke

**A local AI internship agent. It finds Summer 2027 internships, scores how well each fits your resume, and chats with you to search, explain, tailor resumes, write cover letters and prep interviews. Everything runs on your own computer.**

> **Status:** complete. All features below are built and tested (134 tests).

![Asking the assistant for my best matches](docs/demo.gif)

*Screenshots use a sample resume and demo applications, not real ones.*

---

## Contents
1. [Why Sōsuke](#why-sōsuke)
2. [Course requirements: where each one is met](#course-requirements-where-each-one-is-met)
3. [The chatbot (Assistant tab)](#the-chatbot-assistant-tab)
4. [What else it does](#what-else-it-does)
5. [How it works](#how-it-works)
6. [Setup](#setup)
7. [Project structure](#project-structure)
8. [Design decisions](#design-decisions)
9. [Known limits](#known-limits)

---

## Why Sōsuke

Searching for internships means checking the same boards every day, guessing which postings are worth the time, and rewriting a resume and cover letter for each one. The usual shortcut is pasting everything into a cloud chatbot: your resume goes to someone else's servers, you start from scratch each time, and you still find the jobs yourself.

Sōsuke finds the jobs on a schedule, scores them against your resume, and gives you a chat assistant that can act on them. The language model runs locally through [Ollama](https://ollama.com), so it is free, private and works offline.

---

## Course requirements: where each one is met

| Requirement | Where |
|---|---|
| Runs with `python -m streamlit run app.py` with no errors | [app.py](app.py); a smoke test in [tests/test_app_smoke.py](tests/test_app_smoke.py) loads every tab |
| Chat interface with `st.chat_input` and `st.chat_message` | [sosuke/ui/chat.py](sosuke/ui/chat.py) (`render`) |
| History in `st.session_state` as `{"role", "content"}` dictionaries | `st.session_state.messages` in [sosuke/ui/chat.py](sosuke/ui/chat.py) |
| Sends the conversation to a language model | `agent.respond` in [sosuke/agent.py](sosuke/agent.py): system prompt + history to a local Ollama model, streamed with `st.write_stream` |
| API keys kept out of the code | The chat model runs locally with Ollama on purpose (free, private, your resume never leaves the computer), so it needs no API key at all. Job API keys read from `.streamlit/secrets.toml` (git-ignored; template in [.streamlit/secrets.example.toml](.streamlit/secrets.example.toml)). The model is local, so it needs no key |
| Clear-chat button | **New chat** button at the top of the Recents sidebar, which resets the history (old chats stay saved under Recents) |
| Clear purpose | Page title and one-line description under it, example prompts shown on an empty chat, the "runs on this computer" note under the input, and the system prompt in `agent.system_prompt` |
| Clean, commented code and a README | Module docstrings throughout, tests in [tests/](tests/), and this file |

---

## The chatbot (Assistant tab)

The assistant is a tool-using agent, not just a chat box. It sees your profile and job feed, and it can act on them.

**Try asking:**
- "Find remote analyst internships posted this week."
- "Why did my top match get that score?"
- "Save the second one." / "I applied to it."
- "Tailor my resume for it." / "Write a cover letter, under 300 words."
- "Prep me for my Cloudflare interview."
- "What one skill would open up the most jobs for me?"
- "What dates do I have coming up?"

**How it works**
1. `st.chat_input` takes your message; `st.chat_message` draws user and assistant turns differently.
2. The conversation is stored in `st.session_state.messages` as `{"role": ..., "content": ...}` dictionaries, so it survives Streamlit reruns.
3. Each turn sends a **system prompt** (instructions, honesty rules, a summary of your profile and top matches) plus the conversation to the local model. Long conversations are trimmed to the most recent turns before sending (`agent.recent`), so they fit a small model; the full history stays on screen.
4. The model can call **tools**: `search_jobs`, `explain_score`, `save_job`, `mark_applied`, `tailor_resume`, `write_cover_letter`, `interview_prep`, `upcoming_dates`, `skill_gaps`. Sōsuke runs the tool, sends the result back, and the model answers using real data.
5. The reply streams in with `st.write_stream`. Job cards and generated documents appear under it, with download and save buttons.
6. It understands follow-ups like "the second one" or "it" by remembering the last results and the last job discussed.
7. **New chat** clears everything.

![A three-question conversation with the assistant](docs/conversation.png)

**Honesty guards.** Small local models sometimes invent things, so the code checks their output: skills the AI says a job needs are kept only if they appear in the posting; relocation quotes must appear word for word; tailored resumes are rejected if a number disappears or a skill is added; interview stories lose any sentence with a number that isn't on your resume.

---

## What else it does

| Tab | What you get |
|---|---|
| **Job feed** | Internships from free APIs, filtered to Denver, Boulder, Austin or U.S. remote (elsewhere only with relocation help), ranked by fit score with a one-line reason |
| **Saved / Applied** | A tracker with apply-by dates, an Applied dashboard (response and interview rates, weekly count), follow-up nudges with a ready-to-copy email, and one-click interview prep |
| **Resume / Cover letter** | Tailored resume (Word download) and cover letter (PDF download) for any job, with honesty checks |
| **Assistant** | The chatbot above |
| **Profile** | Resume upload, skills, preferences, "skills that would unlock more jobs", Mac alerts for strong new matches, hourly background checks, light/dark theme |

![Job feed ranked by fit score](docs/job_feed.png)
![Applied dashboard with follow-up nudges](docs/applied.png)
![Profile: resume and skills](docs/profile.png)

**Job sources** (official APIs and public boards only, no scraping of LinkedIn or Indeed): SimplifyJobs Summer 2027 list, Greenhouse, Lever, Remotive, and with free keys Adzuna and USAJOBS.

**Fit score.** 70% meaning match (local `nomic-embed-text` embeddings) and 30% keyword match, combined with must-have skills and preferences. Without the embedding model it falls back to keywords only.

---

## How it works

```
 Job APIs ──(every 2 min; keyed ones every 2 h)──► SQLite (data/sosuke.db)
                                                        │
 Your resume ─► skills & profile ─────────────► Matcher (embeddings + rules)
                                                        │
                                                 Ranked job feed
                                                        │
                         Assistant (local model + tools) ┴─ resumes, letters, prep
```

---

## Setup

1. **Install Ollama** from [ollama.com](https://ollama.com), open it, and download the models:
   ```bash
   ollama pull qwen3:8b
   ollama pull nomic-embed-text
   ```
   `llama3.2:3b` also works if you want faster, simpler answers.
2. **Install and run** (Python 3.11+):
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python -m streamlit run app.py
   ```
3. **Optional keys.** Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` and add free keys from [Adzuna](https://developer.adzuna.com/) and [USAJOBS](https://developer.usajobs.gov/). Everything else works without keys.
4. **Upload your resume** on the Profile tab.

Run the tests with `python -m pytest`.

---

## Project structure

```
app.py                 # Page layout: header and tabs
sosuke/
├── ui/                # One file per tab (chat.py is the Assistant)
├── agent.py           # Chat agent: system prompt, tools, streaming loop
├── llm.py             # Ollama helpers
├── sources/           # One file per job API
├── fetcher.py         # Fetching and de-duplication; scheduler.py runs it
├── filters.py         # Location, internship and season rules
├── matcher.py         # Fit scores, explanations, skill unlocks
├── enrich.py          # Local AI reads postings: skills, relocation, embeddings
├── resumetailor.py    # Resume tailoring with honesty checks
├── coverletter.py     # Cover letters
├── interview.py       # Interview prep sheets
├── tracking.py        # Applied dashboard and follow-up nudges
├── alerts.py, launchd.py, check.py   # Mac alerts and hourly background checks
└── db.py              # SQLite tables
tests/                 # pytest, no network or real model needed
```

---

## Design decisions

- **Local model instead of a cloud API:** free, private, offline, and the resume never leaves the computer. The tradeoff is speed, handled by streaming replies and scoring jobs in the background.
- **Tools instead of pasting data into the prompt:** the model asks for exactly the jobs it needs, so answers use real postings and the prompt stays small.
- **Code checks every AI output:** the model drafts, but rules decide what's kept.
- **Official APIs only**, checked every 2 minutes (keyed APIs every 2 hours to stay in free limits).

---

## Known limits

| Limit | How it's handled |
|---|---|
| Local models take 15–60 seconds for long writing | Replies stream; job reading runs in the background |
| No public demo, since the model runs locally | Screenshots and a demo GIF in this README |
| Relocation help is often not mentioned | An "include not mentioned" toggle instead of silently hiding jobs |
| Background checks are macOS only (launchd) | Inside the app, checks run every 2 minutes on any OS |
| Small models occasionally skip a tool or misread a request | Example prompts, auto-widening searches, and a 5-step tool limit |
