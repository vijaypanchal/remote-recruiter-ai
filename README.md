# RemoteRecruiterAI

An open-source, autonomous AI recruiting agent built with **LangChain + LangGraph**. It turns a single candidate input — a LinkedIn profile URL or a CV/PDF — into a curated shortlist of well-matched remote jobs, identifies the right recruiter or HR contact for each, and drafts personalised InMail messages for human approval.

> All external integrations (LinkedIn scraping, Playwright recruiter discovery, real PDF parsing) have clean function signatures with mock fallbacks, so the full pipeline runs end-to-end immediately for testing — no API keys required.

---

## Features

- **Parse** a LinkedIn URL or CV/PDF into a structured profile (PyPDF2 + regex fallback)
- **Search** for remote job postings (mock job board included out of the box)
- **Score** each job 0–100 against the profile (LLM when configured, deterministic heuristic otherwise)
- **Find** the best recruiter/HR contact per job (Playwright stub + mock contacts)
- **Draft** professional InMail messages (LLM `ChatPromptTemplate` + template fallback)
- **Approve / Edit / Reject** each draft through a human-in-the-loop interrupt before anything is finalised
- File-based logging to `logs/agent.log`

---

## Pipeline

```
┌───────┐   ┌────────┐   ┌───────┐   ┌─────────────┐   ┌───────┐   ┌─────────┐   ┌──────────┐
│ parse │ → │ search │ → │ score │ → │ find_recruiter │ → │ draft │ → │ present │ → │ approval │ → END
└───────┘   └────────┘   └───────┘   └─────────────┘   └───────┘   └─────────┘   └──────────┘
```

The final `approval` node uses LangGraph's `interrupt()` to pause execution and wait for one of three decisions:

| Decision | Behaviour |
|----------|-----------|
| `APPROVE` | Finalise and print the approved Markdown summary |
| `EDIT`    | Regenerate drafts (optionally with your revision note) and re-present |
| `REJECT`  | Discard drafts and end the run (nothing is ever sent automatically) |

---

## Directory structure

```
RemoteRecruiterAI/
├── .env.example              # Environment template (copy to .env)
├── .gitignore
├── pyproject.toml            # Project metadata + dependencies (for uv)
├── requirements.txt          # Pip-style dependency list
├── main.py                   # Entry point: env, logging, graph init, CLI loop
├── graph/
│   ├── __init__.py
│   ├── state.py              # AgentState TypedDict
│   ├── nodes.py              # 7 async node functions
│   └── workflow.py           # StateGraph compilation + MemorySaver
├── skills/
│   ├── __init__.py
│   ├── profile_parser.py     # PyPDF2 + regex profile extraction
│   ├── job_searcher.py       # Mock remote job search (scraper hook)
│   ├── job_scorer.py         # LLM / heuristic 0–100 scoring
│   ├── recruiter_finder.py   # Playwright stub + mock HR contacts
│   └── message_drafter.py    # LLM / template InMail drafting
├── prompts/
│   ├── scorer_prompt.txt
│   ├── drafter_prompt.txt
│   └── orchestrator_prompt.txt
├── memory/
│   ├── profile.json          # Runtime memory (git-ignored contents)
│   └── career_memory.json
└── logs/
    └── agent.log             # Created at runtime
```

---

## Requirements

- **Python 3.12+**
- `pip` (with `requirements.txt`) or `uv` (recommended, with `pyproject.toml`)

---

## Installation

### Option A — uv (recommended)

```bash
uv sync
```

This reads `pyproject.toml`, resolves dependencies, and installs everything
(including the compiled `pydantic-core` package) into `.venv`.

### Option B — pip

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

> **Playwright note:** the recruiter-discovery skill has a Playwright
> integration stub. For live browser automation later, run
> `playwright install` after installing dependencies. The mock fallback does
> **not** require a browser.

---

## Configuration

Copy `.env.example` to `.env` and set your values:

```bash
cp .env.example .env
```

| Variable              | Description                                      | Default |
|-----------------------|--------------------------------------------------|---------|
| `LLM_PROVIDER`        | `anthropic` or `openai`                          | `anthropic` |
| `ANTHROPIC_API_KEY`   | Anthropic API key                                | —       |
| `OPENAI_API_KEY`      | OpenAI API key                                   | —       |
| `ANTHROPIC_MODEL`     | Optional Anthropic model override                | `claude-3-5-sonnet-latest` |
| `OPENAI_MODEL`        | Optional OpenAI model override                   | `gpt-4o-mini` |
| `LOG_LEVEL`           | Logging verbosity (`DEBUG`…`CRITICAL`)           | `INFO`  |

**No API key is required to run the pipeline.** When no LLM is configured,
the scorer falls back to a deterministic skill-overlap heuristic and the
drafter falls back to a professional message template.

---

## Usage

```bash
# uv
uv run main.py

# or, direct
python main.py
```

The CLI prompts for a LinkedIn URL or CV path. Leave it empty (or press
Enter) to use the built-in sample profile, or type `exit`/`quit` to stop.

```
LinkedIn URL or CV path:          ← press Enter for the sample profile
```

The agent runs the pipeline, reaches the approval interrupt, and prints the
drafted InMail messages:

```
============================================================
DRAFT INMAIL MESSAGES
============================================================

[1] Senior AI Engineer @ NovaMind
    To: Jordan Lee (jordan.lee@novamind.example)
    ------------------------------------------------------
    Hi Jordan Lee, ...
============================================================

Decision options: APPROVE | EDIT | REJECT
Your decision: APPROVE
```

After approval, the final Markdown summary (top jobs, scores, matched
recruiters, and approved messages) is printed to the console and logged to
`logs/agent.log`.

---

## Sample output (abridged)

```markdown
# RemoteRecruiterAI — Shortlist for Alex Morgan

**Approval status:** APPROVED

## Top Jobs

1. **Senior AI Engineer** — NovaMind (score: 100)
   - Location: Remote (Global)
   - Matched 5/5 required skills: aws, langchain, langgraph, llm, python.

## Matched Recruiters

- **job-001**: Jordan Lee — Senior Technical Recruiter
  (`jordan.lee@novamind.example`)

## Draft Messages

### Senior AI Engineer @ NovaMind

Hi Jordan Lee,
...
```

---

## Extending with real integrations

The agent is deliberately built so mock data can be swapped for live
integrations without changing callers. The hooks are marked with
`TODO(integration)`:

- **`skills/job_searcher.py`** — replace `search_jobs()` body with a real
  LinkedIn/job-board scraper.
- **`skills/recruiter_finder.py`** — implement `_find_with_playwright()` to
  discover recruiters via Playwright browser automation.
- **`skills/profile_parser.py`** — replace `_mock_profile()` with a real
  LinkedIn scraper for URL inputs.

See [`docs/skills.md`](docs/skills.md) and [`docs/development.md`](docs/development.md) for details.

---

## Troubleshooting

### `ImportError: No module named 'pydantic_core'`

```
ImportError: module 'langchain_core._api'.'deprecation' not found
  (No module named 'pydantic_core')
```

**Cause:** `pydantic` is installed but its compiled companion package
`pydantic-core` is missing from the environment (a broken/partial install).

**Fix:**

```bash
uv sync          # for uv-managed projects
# or
pip install --upgrade --force-reinstall pydantic pydantic-core
```

This project's `pyproject.toml` already lists `pydantic>=2.7.0`, so `uv sync`
resolves and installs the matching `pydantic-core` automatically.

---

## License

[MIT](LICENSE)