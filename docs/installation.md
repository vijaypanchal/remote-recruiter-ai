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

The **provider-agnostic LLM gateway** (`core/llm_gateway.py`) auto-discovers a
provider from the keys you set. At least one provider is required for the
LLM-backed scoring and drafting steps, though the rest of the pipeline runs
without keys. Key variables:

| Variable              | Required | Description |
|-----------------------|----------|-------------|
| `LLM_PROVIDER`        | No       | Explicit provider override (`auto` if unset) |
| `LLM_MODEL_SIZE`      | No       | `large` / `small` / `reasoning` / `fast` (default `large`) |
| `MODEL_NAME`          | No       | Global model-name override |
| `LLM_TEMPERATURE`     | No       | Global temperature override (default `0.3`) |
| `OPENAI_API_KEY`      | No       | OpenAI key |
| `ANTHROPIC_API_KEY`   | No       | Anthropic key |
| `GOOGLE_API_KEY`      | No       | Google Gemini key |
| `GROQ_API_KEY`        | No       | Groq key |
| `OPENROUTER_API_KEY`  | No       | OpenRouter router key |
| `OLLAMA_BASE_URL`     | No       | Keyless local Ollama endpoint |
| `OPENAI_COMPATIBLE_BASE_URL` | No | Any OpenAI-compatible endpoint |
| `LOG_LEVEL`           | No       | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |

Provider-specific model overrides are also honoured (e.g. `OPENAI_MODEL`,
`ANTHROPIC_MODEL`, `GOOGLE_MODEL`, `GROQ_MODEL`, `OLLAMA_MODEL`). See
`.env.example` for the full list.

### Installing optional providers

The default install ships OpenAI, Anthropic, Google, and Groq. Every other
provider (50+ total) is optional and can be installed together with:

```bash
bash scripts/install_providers.sh
```

The gateway skips, with a warning, any provider whose key is set but whose
LangChain package is not installed.

## Verifying the install

```bash
uv run python -c "from graph.workflow import build_graph; build_graph(); print('OK')"
uv run python -m remote_recruiter_ai diagnose
```

Expected output:

```
OK
🔍 LLM Provider Diagnostics
...
📊 Auto-selected: <provider> (<model>) [priority: N]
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

### No LLM providers available

`main.py` resolves the LLM once at startup and raises
`LLMGatewayError("No LLM providers available. Please set at least one API key
or install Ollama locally.")` if nothing is configured. Set at least one key in
`.env`, run Ollama, or point `OPENAI_COMPATIBLE_BASE_URL` at a local endpoint.

Run `python -m remote_recruiter_ai diagnose` to see exactly which provider is
missing a credential versus missing a package.
