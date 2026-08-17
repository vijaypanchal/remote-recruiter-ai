# Development guide

## Project layout

```
core/        Provider-agnostic LLM gateway (llm_gateway.py)
graph/       LangGraph state, nodes, and workflow compilation
skills/      Reusable capabilities (parse/search/score/find/draft)
prompts/     LLM prompt templates
memory/      Runtime JSON memory (git-ignored contents)
logs/        Runtime logs (git-ignored contents)
main.py      CLI entry point
remote_recruiter_ai.py   `python -m` dispatcher (diagnose subcommand)
scripts/     Helper scripts (install_providers.sh)
```

## Environment

Requires Python 3.12+. Use `uv sync` to install dependencies and
`uv run main.py` to execute.

## Coding conventions

- All public functions carry docstrings (Google-style).
- Type hints use `typing` (`Dict`, `List`, `Optional`, `Any`).
- Skills use `from __future__ import annotations`.
- Log via module-level `logger = logging.getLogger(__name__)`.
- Never log secrets or full raw CV text.

## Adding a node

1. Add a key to `AgentState` in `graph/state.py` if the node introduces new
   state.
2. Write an async node in `graph/nodes.py`:

   ```python
   async def my_node(state: AgentState) -> Dict[str, Any]:
       ...
       return {"some_key": value}
   ```

3. Register it and wire edges in `graph/workflow.py`.

## Adding a skill

1. Create `skills/my_skill.py` with a public function.
2. Export it from `skills/__init__.py`.
3. Call it from the relevant node.

Return structures are dict-based (not Pydantic models) to keep the mock
fallbacks and JSON prompts simple.

## Using the LLM in a node

Nodes do **not** accept credentials or `RunnableConfig`. Call the
provider-agnostic gateway directly and pass the returned model into the skill:

```python
from core.llm_gateway import get_llm
from skills.job_scorer import score_jobs

scored = score_jobs(profile, jobs, llm=get_llm(temperature=0.1, model_size="small"))
```

`get_llm()` auto-discovers an available provider from the environment and
returns a cached singleton keyed by `(provider, model, temperature)`. Skills
take an explicit `llm` argument so they stay testable with a stub/mock model
or their deterministic equivalents (e.g. `score_jobs_heuristic`,
`draft_messages_template`).

## Adding a provider to the gateway

1. Add a `PROVIDER_REGISTRY` entry (or an item in `_LONG_TAIL`) in
   `core/llm_gateway.py` with its `class`, `package`, `env_keys`, and
   `default_model`.
2. Add a dedicated handler to `_HANDLERS` if the constructor signature is
   non-standard (otherwise the generic pydantic/introspection path is used).
3. Document the new key(s) in `.env.example`, and optionally add the package
   to `scripts/install_providers.sh`.

Run `python -m remote_recruiter_ai diagnose` to validate the new provider.

## Prompts

LLM-backed skills load prompts from `prompts/*.txt` at runtime. Keep those
files human-readable and versioned; the system prompt lives in
`prompts/orchestrator_prompt.txt`.

## Swapping mocks for real integrations

Find `TODO(integration)` markers:

- `skills/job_searcher.py` — real job-board scraper
- `skills/recruiter_finder.py` — Playwright recruiter discovery
- `skills/profile_parser.py` — LinkedIn profile scraping

Replace the body while keeping the function signature and return shape, so
the graph and CLI need no changes.

## Running checks

```bash
uv run python -c "from graph.workflow import build_graph; build_graph(); print('OK')"
uv run python -c "from skills.profile_parser import parse_profile; print(parse_profile('')['name'])"
```

## Logging

`main.py:setup_logging()` writes to `logs/agent.log` and echoes to stdout.
Set `LOG_LEVEL` in `.env` to control verbosity.