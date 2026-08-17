# Usage

Run the agent from the project root:

```bash
uv run main.py          # uv
# or
python main.py          # pip/venv
```

## CLI walkthrough

### 1. Startup

```
=====================================================
 Welcome to RemoteRecruiterAI
=====================================================
 Enter a LinkedIn URL, a path to a CV/PDF, or leave
 empty to use the built-in sample profile.
 Type 'exit' or 'quit' at the prompt to stop.
=====================================================

LinkedIn URL or CV path:
```

### 2. Provide input

- **Enter** (empty) → uses the built-in sample profile (`Alex Morgan`)
- `https://www.linkedin.com/in/...` → returns the deterministic mock profile
  (real LinkedIn scraping is a `TODO(integration)`)
- `/path/to/cv.pdf` → extracts text with PyPDF2 + regex
- `/path/to/cv.txt` → plain-text extraction
- `exit` / `quit` → stop the agent

```
LinkedIn URL or CV path:
No input provided; using the built-in sample profile.
```

### 3. Approval interrupt

The pipeline runs and pauses at the approval node, printing the drafts:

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
Your decision:
```

### 4. Decision paths

| Input | Result |
|-------|--------|
| `APPROVE` | Finalises and prints the Markdown report |
| `EDIT`    | Prompts for an optional revision note, regenerates drafts, re-presents |
| `REJECT`  | Discards drafts and prints a rejection notice |
| anything else | Treated as `APPROVE` (safe default) |

Example EDIT with a revision note:

```
Your decision: EDIT
Revision note (optional, press Enter to simply regenerate): Make it more concise and less formal
```

The revised drafts are re-presented as a **new** interrupt, repeating until
you `APPROVE` or `REJECT`.

### 5. Final output

```
########################################################################
FINAL OUTPUT
########################################################################
# RemoteRecruiterAI — Shortlist for Alex Morgan

**Approval status:** APPROVED

## Top Jobs

1. **Senior AI Engineer** — NovaMind (score: 100)
   ...
########################################################################
```

The same summary is logged to `logs/agent.log`.

## Interacting programmatically

The graph can be driven without the CLI:

```python
import asyncio
from langgraph.types import Command
from graph.workflow import build_graph

async def demo():
    graph = build_graph()
    config = {"configurable": {"thread_id": "demo-1"}}
    state = {"user_input": ""}  # sample profile

    result = await graph.ainvoke(state, config=config)

    # Resolve the approval interrupt.
    if result.get("__interrupt__"):
        result = await graph.ainvoke(
            Command(resume={"decision": "APPROVE", "note": ""}),
            config=config,
        )
    print(result["final_output"])

asyncio.run(demo())
```

## Notes

- The LLM is resolved inside the nodes via `core.llm_gateway.get_llm()`, which
  auto-selects a provider from your `.env` keys (see `docs/architecture.md`).
  Set `LLM_PROVIDER` to override the provider, or `LLM_MODEL_SIZE` /
  `LLM_TEMPERATURE` to tune model selection — no code changes required.
- Run `python -m remote_recruiter_ai diagnose` for a live provider status table.
- Logs are written to `logs/agent.log` and mirrored to the console at the
  level set by `LOG_LEVEL`.
