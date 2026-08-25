# RemoteRecruiterAI

An open-source, autonomous AI recruiting agent built with **LangChain + LangGraph**. It turns a single candidate input — a LinkedIn profile URL or a CV/PDF — into a curated shortlist of well-matched remote jobs, identifies the right recruiter or HR contact for each, and drafts personalised InMail messages for human approval.

> All external integrations (LinkedIn scraping, Playwright recruiter discovery, real PDF parsing) have clean function signatures with mock fallbacks, so the pipeline is end-to-end testable. The LLM-backed scoring and drafting steps use the provider-agnostic gateway in `core/llm_gateway.py` and require at least one API key (or a local Ollama / OpenAI-compatible endpoint).

---

## Features

- **Parse** a LinkedIn URL or CV/PDF into a structured profile (PyPDF2 + regex fallback)
- **Search** for remote job postings (mock job board included out of the box)
- **Score** each job 0–100 against the profile via the provider-agnostic LLM gateway
- **Find** the best recruiter/HR contact per job (Playwright stub + mock contacts)
- **Draft** professional InMail messages via the provider-agnostic LLM gateway
- **Auto-discover** any of 50+ LLM providers from your `.env` keys (no code changes)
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
├── remote_recruiter_ai.py    # `python -m` dispatcher (diagnose subcommand)
├── core/
│   ├── __init__.py
│   └── llm_gateway.py        # Provider-agnostic LLM factory + diagnostics
├── graph/
│   ├── __init__.py
│   ├── state.py              # AgentState TypedDict
│   ├── nodes.py              # 7 async node functions
│   └── workflow.py           # StateGraph compilation + MemorySaver
├── skills/
│   ├── __init__.py
│   ├── profile_parser.py     # PyPDF2 + regex profile extraction
│   ├── job_searcher.py       # Mock remote job search (scraper hook)
│   ├── job_scorer.py         # Provider-agnostic LLM scoring (+ heuristic)
│   ├── recruiter_finder.py   # Playwright stub + mock HR contacts
│   └── message_drafter.py    # Provider-agnostic LLM drafting (+ template)
├── prompts/
│   ├── scorer_prompt.txt
│   ├── drafter_prompt.txt
│   └── orchestrator_prompt.txt
├── scripts/
│   └── install_providers.sh  # Install optional provider packages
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

The **provider-agnostic LLM gateway** (`core/llm_gateway.py`) auto-discovers
available providers from the keys you set, verifies the matching LangChain
package is installed (probing Ollama reachability for local models), and selects
the best model by priority: OpenRouter → LiteLLM → OpenAI → Anthropic → Google →
Groq → Mistral → DeepSeek → Cohere → Bedrock → Azure → Ollama →
OpenAI-compatible → (remaining registry order). Switching providers is a
pure `.env` change.

| Variable | Description | Default |
|----------|-------------|---------|
| `LLM_PROVIDER` | Explicit provider override (`auto` if unset) | `auto` |
| `LLM_MODEL_SIZE` | Model tier: `large` / `small` / `reasoning` / `fast` | `large` |
| `MODEL_NAME` | Global model-name override (provider-specific keys also honoured) | provider default |
| `LLM_TEMPERATURE` | Global temperature override | `0.3` |
| `OPENAI_API_KEY` | OpenAI key | — |
| `ANTHROPIC_API_KEY` | Anthropic key | — |
| `GOOGLE_API_KEY` | Google Gemini key | — |
| `GROQ_API_KEY` | Groq key | — |
| `OPENROUTER_API_KEY` | OpenRouter router key (unlocks 100+ models) | — |
| `OLLAMA_BASE_URL` | Local Ollama endpoint (keyless) | `http://localhost:11434` |
| `OPENAI_COMPATIBLE_BASE_URL` | Any OpenAI-compatible endpoint (vLLM, LocalAI, …) | — |
| `LOG_LEVEL` | Logging verbosity (`DEBUG`…`CRITICAL`) | `INFO` |

Model tiers used by the agent nodes:

| Node | `model_size` | `temperature` |
|------|--------------|---------------|
| `score_node` | `small` | `0.1` |
| `draft_node` / re-draft | `large` | `0.7` |

The scorer and drafter **require an LLM**; a provider failure is surfaced as an
error rather than silently downgrading quality. Deterministic equivalents
(`score_jobs_heuristic`, `draft_messages_template`) remain available for tests.

### Provider diagnostics

```bash
uv run python -m remote_recruiter_ai diagnose
```

Prints a per-provider ✅/⚠️/❌ table of credentials, package availability, and the
auto-selected provider.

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

## Web UI (chat)

RemoteRecruiterAI also ships a web-based chat interface built with FastAPI.
Upload a CV/PDF or paste a LinkedIn/profile link, watch each pipeline stage
stream in as a live progress stepper, then approve / edit / reject the drafted
InMail messages.

```bash
# uv
uv run python -m web.app

# or, direct
python -m web.app
```

The server reads `WEB_HOST` (default `0.0.0.0`) and `WEB_PORT` (default `8080`)
from your `.env`. Port `8000` is intentionally not used as a default because it
is frequently occupied by other services; override it if needed:

```bash
WEB_PORT=8080 uv run python -m web.app
# or, run uvicorn directly
uv run uvicorn web.app:app --reload --host 0.0.0.0 --port 8080
```

Then open http://localhost:8080. The chat supports:

- **PDF/text CV upload** via the 📎 button (drag a file in or click it), or
- **profile link** typed into the message box, or
- **empty input** to run the built-in sample profile.

The progress stepper shows `parse → search → score → find_recruiter →
draft → present`, then the drafted InMail messages appear with
**Approve / Edit / Reject** buttons (Edit accepts an optional revision note).
The final Markdown report is streamed back into the chat.

> Uploaded files are stored under `uploads/` with randomised names and a
> `.pdf/.txt/.md` allow-list (10 MB cap). Each chat session runs in its own
> LangGraph `thread_id`, so checkpoints stay isolated per conversation.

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