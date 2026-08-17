# Development guide

## Project layout

```
graph/       LangGraph state, nodes, and workflow compilation
skills/      Reusable capabilities (parse/search/score/find/draft)
prompts/     LLM prompt templates
memory/      Runtime JSON memory (git-ignored contents)
logs/        Runtime logs (git-ignored contents)
main.py      CLI entry point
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

Accept a `RunnableConfig` and read the model:

```python
def _get_llm(config: RunnableConfig):
    if config and isinstance(config, dict):
        return (config.get("configurable") or {}).get("llm")
    return None
```

Always handle `None` with a deterministic fallback.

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