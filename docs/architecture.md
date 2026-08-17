# Architecture

RemoteRecruiterAI is a linear **LangGraph** state machine. A single
`AgentState` dict flows through seven nodes, with a human-in-the-loop
interrupt at the final approval step.

## High-level data flow

```
user_input ──▶ parse ──▶ search ──▶ score ──▶ find_recruiter ──▶ draft ──▶ present ──▶ approval ──▶ END
                │          │          │           │               │           │             │
             profile      jobs     top_jobs  recruiter_map   draft_messages  final_output  approval_status
```

Each node reads the current state, performs its skill, and returns a **partial
update** dict that LangGraph merges back into the state.

## State schema (`graph/state.py`)

`AgentState` is a `TypedDict(total=False)` with these keys:

| Key               | Type                  | Written by    | Purpose |
|-------------------|-----------------------|---------------|---------|
| `user_input`      | `str`                 | CLI (initial) | LinkedIn URL or CV path |
| `profile`         | `dict`                | `parse_node`  | Structured candidate profile |
| `jobs`            | `list[dict]`          | `search_node` / `score_node` | All discovered jobs, then score-annotated |
| `top_jobs`        | `list[dict]`          | `score_node`  | Top-N scored jobs |
| `recruiter_map`   | `dict`                | `find_recruiter_node` | `job_id -> recruiter contact` |
| `draft_messages`  | `list[dict]`          | `draft_node` / `approval_node` | One message per top job |
| `approval_status` | `str`                 | `approval_node` | `APPROVED` / `REJECT` |
| `final_output`    | `str` (Markdown)      | `present_node` / `approval_node` | Final report |

## Node responsibilities

| Node                 | Function                       | Skill used |
|----------------------|--------------------------------|------------|
| `parse`              | `parse_node`                   | `skills.profile_parser.parse_profile` |
| `search`             | `search_node`                  | `skills.job_searcher.search_jobs` |
| `score`              | `score_node`                   | `skills.job_scorer.score_jobs` |
| `find_recruiter`     | `find_recruiter_node`          | `skills.recruiter_finder.find_recruiters` |
| `draft`              | `draft_node`                   | `skills.message_drafter.draft_messages` |
| `present`            | `present_node`                 | internal `_render_markdown` |
| `approval`           | `approval_node`                | `langgraph.types.interrupt` |

The scorer and drafter nodes accept a LangGraph `RunnableConfig` to obtain the
LLM instance (see below).

## LLM injection via `RunnableConfig`

The LLM is **not** stored in state. It is passed through LangGraph's
`RunnableConfig` under `config["configurable"]["llm"]`:

```python
config = {"configurable": {"thread_id": thread_id, "llm": llm}}
result = await graph.ainvoke(initial_state, config=config)
```

The nodes read it with a small helper:

```python
def _get_llm(config: RunnableConfig):
    if config and isinstance(config, dict):
        configurable = config.get("configurable", {}) or {}
        return configurable.get("llm")
    return None
```

When `llm` is `None`, the scoring and drafting skills transparently fall back
to deterministic heuristics/templates, so the pipeline runs without any API
keys.

## Checkpointing and interrupts

The graph is compiled with an in-memory checkpointer
(`langgraph.checkpoint.memory.MemorySaver`) in `graph/workflow.py`:

```python
workflow.compile(checkpointer=MemorySaver())
```

The checkpointer enables two things:

1. **State persistence** across `ainvoke` calls within a run thread.
2. **Interrupts** — the `approval_node` calls `interrupt(...)`, which pauses
   the graph and returns control to the caller.

> **Import note:** `interrupt` and `Command` live in `langgraph.types`
> (not `langgraph.checkpoint`, which only exposes checkpointer classes) in
> current LangGraph releases.

### Approval interrupt lifecycle

1. `approval_node` calls `interrupt({"question": ..., "drafts": ...})`.
2. The CLI receives the result, detects `result["__interrupt__"]`, and
   extracts the pending drafts.
3. The CLI prompts the user and resumes with:

   ```python
   await graph.ainvoke(Command(resume={"decision": "EDIT", "note": "..."}),
                       config=config)
   ```

4. On `EDIT`, `approval_node` regenerates the drafts (using the revision note)
   and calls `interrupt()` again, looping until `APPROVE` or `REJECT`.

## Thread model

Each CLI run uses a unique `thread_id` (e.g. `cli-1`, `cli-2`) so the
`MemorySaver` keeps separate checkpoints per conversation:

```python
config = {"configurable": {"thread_id": thread_id, "llm": llm}}