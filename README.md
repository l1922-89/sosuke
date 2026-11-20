# Sōsuke

**A local AI career agent that finds internships for you, explains how well each one fits, and writes tailored resumes and cover letters, all running on your own computer.**

> **Status:** week 1 in progress. The job feed (Greenhouse, Lever, Remotive, optional Adzuna), preferences page and a basic local chat run today. Sections marked *(planned)* are not built yet.

---

## Table of contents
1. [Why Sōsuke](#why-sōsuke)
2. [What it does](#what-it-does)
3. [How it works](#how-it-works)
4. [Where the jobs come from](#where-the-jobs-come-from)
5. [Location rules and the relocation filter](#location-rules-and-the-relocation-filter)
6. [Matching: how Sōsuke scores a job](#matching-how-sōsuke-scores-a-job)
7. [Resumes and cover letters](#resumes-and-cover-letters)
8. [The chat agent](#the-chat-agent)
9. [Privacy and data](#privacy-and-data)
10. [Tech stack](#tech-stack)
11. [Project structure](#project-structure)
12. [Setup](#setup-planned)
13. [Roadmap](#roadmap)
14. [Course requirements](#course-requirements)
15. [Design decisions](#design-decisions)
16. [Known limits and risks](#known-limits-and-risks)
17. [Open questions](#open-questions)

---

## Why Sōsuke

Searching for internships means checking the same job boards every day, guessing which postings are worth the time, and rewriting a resume and cover letter for each one. The usual shortcut is pasting everything into ChatGPT or Claude, which means uploading your resume to someone else's servers, starting from scratch every time, and still finding the jobs yourself.

Sōsuke flips that around:

- **It finds the jobs.** It checks free job APIs on a schedule and saves new internships automatically.
- **It knows you.** You upload your resume once; it builds a profile and scores every job against it.
- **It does the writing.** Tailored resumes and cover letters in your own voice, revised by chatting.
- **It runs on your computer.** The AI model runs locally through [Ollama](https://ollama.com). It's free, private, and needs no AI subscription.

---

## What it does

| Feature | What you get |
|---|---|
| **Profile** | Upload your resume once. Sōsuke pulls out your skills, experience, education and preferences into a profile you can edit. |
| **Job discovery** | New internships pulled from free job APIs every 1 to 3 hours, de-duplicated and saved locally. A "Check now" button runs it on demand. |
| **Relocation filter** | Jobs outside your home areas are only shown if the posting offers relocation help, with the quote that proves it. |
| **Fit scores** | Every job gets a 0 to 100 score and a one-line reason: why it fits, and what's missing. |
| **Ranked feed** | Your best matches first, filterable by location, remote, date posted and score. |
| **Resume tailoring** | Rewords your resume toward a specific posting using its keywords, without inventing anything. |
| **Cover letters** | Generated in your writing voice, then revised by telling the AI what to change. |
| **Chat agent** | One chat that can search jobs, explain scores, and write documents for you. |
| **Alerts** *(stretch)* | A notification when a new job scores above your threshold. |

---

## How it works

```
 Free job APIs ──(every 15 minutes)──►  Local database (SQLite)
 (Adzuna, Greenhouse,                         │
  Lever, USAJOBS…)                            │
                                              ▼
 Your resume ──► Profile ──────────►  Matcher (local embeddings + rules)
                                              │
                                              ▼
                                       Ranked job feed
                                              │
                                              ▼
                     Chat agent (local model via Ollama)
                     ├─ "Find me remote analyst internships"
                     ├─ "Why is this job an 88?"
                     ├─ Tailored resume
                     └─ Cover letter
```

1. **Fetch:** a background job calls each job source, normalizes the results (title, company, location, description, link, date) and stores new ones in SQLite.
2. **Filter:** location rules and the relocation check decide which jobs you see.
3. **Match:** each new job is scored against your profile once and the result is cached, so the feed loads instantly.
4. **Act:** you browse the feed or ask the chat agent, which can look up jobs and generate documents.

---

## Where the jobs come from

Only official, free APIs and public job boards. No scraping of sites that forbid it.

| Source | What it covers | Key needed? | Why it's included |
|---|---|---|---|
| **[SimplifyJobs Summer 2027 list](https://github.com/SimplifyJobs/Summer2027-Internships)** | Community-maintained list of thousands of internships, big and small companies, updated many times a day, each linking to the application | No | Catches small companies the day they post, with a direct Apply link. |
| **[Adzuna API](https://developer.adzuna.com/)** | Millions of U.S. postings aggregated from many job boards | Free key | Broadest coverage, supports location and keyword search. |
| **Greenhouse job boards** | Postings straight from thousands of companies' own career pages | No | Fresh postings, often before the big boards. You can "follow" companies. |
| **Lever job boards** | Same idea as Greenhouse, different set of companies | No | More company coverage. |
| **[USAJOBS API](https://developer.usajobs.gov/)** | All U.S. federal jobs and internships | Free key | Government internships, many remote or with relocation. |
| **The Muse / Remotive** | Curated and remote jobs | No | Extra remote coverage. |

**Not used:** LinkedIn and Indeed. Their terms of service forbid scraping, so Sōsuke doesn't touch them.

**Why every 1 to 3 hours and not every minute:** postings don't change that fast, and free APIs limit how often you can call them (Adzuna's free tier allows roughly 250 calls per day). Checking every 1 to 3 hours catches new postings the same day while staying within the limits.

---

## Location rules and the relocation filter

Sōsuke sorts every internship into one of three groups:

| Group | Rule | Shown? |
|---|---|---|
| **Home areas** | Denver, Boulder, or the Austin area | Always |
| **Remote** | Can be done from anywhere in the U.S. | Always |
| **Everywhere else** | Only if the posting offers relocation assistance, housing, or a stipend | Only with proof |

No job API has a "relocation assistance" filter, so Sōsuke reads the posting itself:

1. **Fast pass:** looks for phrases like *relocation assistance*, *housing stipend*, *corporate housing*, *travel reimbursement*.
2. **AI pass:** when it's unclear, the local model reads the benefits section and answers **yes**, **no**, or **not mentioned**, quoting the exact line.
3. **On the job card:** a **Relocation help ✓** tag with that quote, so you can verify it.

Postings that don't mention relocation are hidden by default, with an "include not mentioned" toggle, since many companies only discuss relocation after an offer.

---

## Matching: how Sōsuke scores a job

The score combines three signals:

| Signal | Weight (starting point) | What it measures |
|---|---|---|
| **Meaning match** | ~60% | Embeddings compare the *meaning* of your profile and the posting, so "data analysis" matches "analytics" even with different wording. Computed locally. |
| **Must-have check** | ~25% | Does the posting require something you clearly don't have (a specific degree, year, or skill)? |
| **Preferences** | ~15% | Location group, remote, role type, and how recent the posting is. |

Every score comes with a short explanation, for example:

> **88 · Strong fit.** Matches your Excel modeling and data-analysis experience. Missing: SQL (listed as preferred, not required).

The weights will be tuned by checking the scores against jobs I'd actually apply to.

---

## Resumes and cover letters

Both are built from your profile and run on the local model.

**Resume tailoring**
- Keeps your sections, layout, job titles, companies, dates and numbers exactly as written.
- Rewords bullets using the posting's own keywords, and puts your most relevant experience first.
- **Honesty checks:** a rewritten bullet is rejected if it drops a number, adds a skill you haven't confirmed, or inflates a claim (words like "expert" or "led" that weren't there).
- Shows which posting keywords you gained and which are still missing.
- Downloads as Word or plain text.

**Cover letters**
- Written in your voice from a writing sample you provide once.
- Uses the posting's keywords you actually have, and avoids cliches.
- Revise by chatting: "Make the opening specific," "Cut it to 250 words."
- Flags any skill the letter mentions that isn't on your resume.

---

## The chat agent

The center of the app. You talk to it like a career coach that can see your profile and job feed.

Examples:
- "Find remote data analyst internships posted this week."
- "Why did the Denver role score 92?"
- "What one skill would open up the most jobs for me?"
- "Tailor my resume for the second job."
- "Write a cover letter for it, and keep it under 300 words."

**How it's built**
- `st.chat_input` takes your message; `st.chat_message` shows your messages and the agent's differently.
- The conversation is stored in `st.session_state` as a list of `{"role": ..., "content": ...}` dictionaries, so it survives Streamlit reruns.
- Each turn sends a system prompt (the agent's instructions plus a summary of your profile and top matches) and the conversation to the local model. Replies stream in as they're written.
- **New chat** clears the history.

---

## Privacy and data

- **Your data stays on your computer.** Your profile, resume, saved jobs and documents live in a local SQLite file (`data/sosuke.db`) that is never committed to Git.
- **The AI runs locally.** Your resume is never sent to an AI company.
- **What leaves your computer:** only the job searches themselves (keywords and locations) sent to the job APIs.
- **Keys stay out of the code.** API keys go in `.streamlit/secrets.toml`, which is git-ignored.

---

## Tech stack

| Layer | Tool | Role |
|---|---|---|
| Interface | **Streamlit** | The web app, chat, feed and forms |
| Language model | **Ollama** with `qwen3:8b` (or `llama3.2:3b` for speed) | Chat, writing, relocation check |
| Embeddings | **Ollama** with a small embedding model (e.g. `nomic-embed-text`) | Meaning-based matching |
| Data | **SQLite** + **pandas** | Storage and analysis |
| Job APIs | **requests** | Calling Adzuna, Greenhouse, Lever, USAJOBS |
| Scheduling | **APScheduler** (or a simple background loop) | Fetching new jobs every 1 to 3 hours |
| Documents | **pypdf**, **python-docx**, **fpdf2** | Reading resumes, writing Word and PDF files |
| Tests | **pytest** | Checking matching, filters and parsing |

Everything is free and open source.

---

## Project structure *(planned)*

```
sosuke/
├── app.py                  # Streamlit app: pages, feed, chat
├── sosuke/
│   ├── db.py               # SQLite tables, saving and loading
│   ├── profile.py          # Resume → profile extraction
│   ├── sources/            # One file per job API
│   │   ├── adzuna.py
│   │   ├── greenhouse.py
│   │   ├── lever.py
│   │   └── usajobs.py
│   ├── fetcher.py          # Scheduled fetching and de-duplication
│   ├── location.py         # Home / remote / relocation rules
│   ├── matcher.py          # Embeddings + scoring + explanations
│   ├── llm.py              # Talking to Ollama (chat, streaming, JSON)
│   ├── agent.py            # Chat agent: system prompt and tools
│   ├── resume.py           # Resume tailoring with honesty checks
│   └── coverletter.py      # Cover letter writing and revision
├── tests/
├── .streamlit/
│   ├── config.toml
│   └── secrets.toml        # Your API keys (git-ignored)
├── requirements.txt
└── README.md
```

---

## Setup *(planned)*

1. **Install Ollama** from [ollama.com](https://ollama.com), then download the models:
   ```bash
   ollama pull qwen3:8b
   ollama pull nomic-embed-text
   ```
2. **Get free API keys** from [Adzuna](https://developer.adzuna.com/) and [USAJOBS](https://developer.usajobs.gov/), and put them in `.streamlit/secrets.toml`:
   ```toml
   ADZUNA_APP_ID = "your-id"
   ADZUNA_APP_KEY = "your-key"
   USAJOBS_API_KEY = "your-key"
   USAJOBS_EMAIL = "you@example.com"
   ```
3. **Install and run:**
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python -m streamlit run app.py
   ```

---

## Roadmap

### Week 1: working core
- [ ] **Day 1:** project structure, secrets setup, README
- [ ] **Days 2–3:** chat agent on Ollama with history and New chat
- [x] **Days 4–5:** resume upload → profile; job fetching into SQLite

### Week 2: what makes it useful
- [x] **Days 6–7:** matching with explanations (TF-IDF + skills + role fit; embeddings later); ranked job feed
- [ ] **Day 8:** resume tailoring and cover letters
- [ ] **Day 9:** scheduled fetching, Greenhouse/Lever company following, relocation filter
- [ ] **Day 10:** connect the chat agent to jobs and documents
- [ ] **Days 11–12:** tests, README screenshots, demo GIF
- [ ] **Days 13–14:** buffer, polish, final screenshot

### Later
- [ ] Alerts for high-scoring jobs
- [ ] USAJOBS and more sources
- [ ] "What skill would unlock the most jobs" analysis
- [ ] Interview prep for a saved job

---

## Course requirements

Sōsuke is also my final project for a Streamlit chatbot assignment. Here's where each requirement is met:

| Requirement | Where |
|---|---|
| Runs with `python -m streamlit run app.py` with no errors | `app.py` |
| Chat interface with `st.chat_input` and `st.chat_message` | The chat agent page |
| History in `st.session_state` as `{"role", "content"}` dictionaries | `agent.py` / `app.py` |
| Sends the conversation to a language model | `llm.py` (local model through Ollama) |
| API key kept out of the code | Job API keys in `st.secrets` |
| Clear chat button and a clear purpose | New chat button, title, description and system prompt |
| Clean, commented code and a README | Throughout, and this file |

---

## Design decisions

- **Local model instead of a cloud AI:** free, private, works offline, and no API bill. The tradeoff is speed, handled by scoring jobs in the background and caching results.
- **Embeddings instead of keyword matching:** catches jobs that describe your skills in different words. Keywords are still used for the resume tailoring, since screening software looks for exact words.
- **Official APIs only:** reliable and within each site's terms. LinkedIn and Indeed are deliberately excluded.
- **Every 1 to 3 hours, not every minute:** fresh enough for job searching, and stays within free-tier limits.
- **Honesty checks on every AI rewrite:** small local models sometimes invent details. Sōsuke checks every rewritten line and falls back to the original when something doesn't hold up.

---

## Known limits and risks

| Limit | Plan |
|---|---|
| Local models take 15–30 seconds for long replies | Score jobs in the background, cache results, stream chat replies |
| Job checks only run while the app is open | Fine for a personal tool; noted in the setup steps |
| No live public demo, since the model runs locally | Screenshots and a demo GIF in this README |
| Relocation info is often missing from postings | "Not mentioned" toggle instead of hiding jobs silently |
| Free API limits | Fetch every 1 to 3 hours and cache results |
| Scope for two weeks | Core first (chat, profile, jobs, matching); alerts and extra sources are stretch goals |

---

## Open questions

- [ ] Which fields of work to search for (for example product management, data/business analyst, finance, tech)
- [ ] Summer 2027 internships only, or school-year and part-time internships too
- [ ] Confirm with my instructor: a local model through Ollama, with free job-API keys in `st.secrets`
