# Installation

This project supports both `uv` (recommended) and `pip`.

## Prerequisites

- **Python 3.12+** (see `.python-version`)
- `uv` (optional but recommended) or `pip` / `venv`

## Option A — uv (recommended)

`uv` reads `pyproject.toml`, resolves the full dependency tree, and installs
everything (including the compiled `pydantic-core` package) into `.venv`:

```bash
uv sync
```

To run:

```bash
uv run main.py
```

## Option B — pip + venv

```bash
python -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

## Playwright browsers (optional)

Live recruiter discovery is a stub; the default path uses mock contacts and
does **not** need a browser. When you later implement Playwright automation,
install browser binaries:

```bash
playwright install
```

## Environment configuration

Copy the template and edit values:

```bash
cp .env.example .env
```

| Variable              | Required | Description                              |
|-----------------------|----------|------------------------------------------|
| `LLM_PROVIDER`        | No       | `anthropic` or `openai`                  |
| `ANTHROPIC_API_KEY`   | No       | Anthropic API key                         |
| `OPENAI_API_KEY`      | No       | OpenAI API key                            |
| `ANTHROPIC_MODEL`     | No       | Anthropic model override                  |
| `OPENAI_MODEL`        | No       | OpenAI model override                     |
| `LOG_LEVEL`           | No       | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |

No keys are required: unconfigured LLM paths fall back to deterministic
heuristics and message templates.

## Verifying the install

```bash
uv run python -c "from graph.workflow import build_graph; build_graph(); print('OK')"
```

Expected output:

```
OK
```

## Troubleshooting

### `No module named 'pydantic_core'`

`pydantic` is installed but its compiled companion `pydantic-core` is missing:

```
ImportError: module 'langchain_core._api'.'deprecation' not found
  (No module named 'pydantic_core')
```

Fix:

```bash
uv sync
# or, for pip environments:
python -m pip install --upgrade --force-reinstall pydantic pydantic-core
```

### Key must be set if LLM_PROVIDER is configured

The entry point only constructs an LLM when the matching key is present and
is not the placeholder `your_key_here`. Otherwise it logs

```
No LLM configured; nodes will use deterministic fallbacks.
```

which is expected for keyless testing.