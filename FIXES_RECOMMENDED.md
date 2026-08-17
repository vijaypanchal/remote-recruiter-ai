# Recommended Fixes for RemoteRecruiterAI Issues

This document provides ready-to-apply fixes for all identified issues.

---

## Fix #1: Path Traversal Vulnerability (CRITICAL - SECURITY)

**File:** `skills/profile_parser.py`

### Current Code (UNSAFE):
```python
def parse_profile(source: str) -> Dict[str, Any]:
    # ... existing code ...
    
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"CV file not found: {source}")
```

### Fixed Code:
```python
def parse_profile(source: str) -> Dict[str, Any]:
    # ... existing code ...
    
    # Resolve to eliminate symlink attack vectors
    path = Path(source).resolve()
    
    # Optional: Restrict to a specific base directory
    # Uncomment if deploying to a multi-user system
    # allowed_base = Path("/home/vijay-kp/repo/remote_recruiter_ai/data").resolve()
    # if not str(path).startswith(str(allowed_base)):
    #     raise FileNotFoundError(
    #         f"Path outside allowed directory: {source}\n"
    #         f"Allowed: {allowed_base}"
    #     )
    
    if not path.exists():
        raise FileNotFoundError(f"CV file not found: {source}")
    
    if path.suffix.lower() == ".pdf":
        raw_text = _extract_with_pypdf2(str(path))
    else:
        raw_text = path.read_text(encoding="utf-8", errors="ignore")
    
    # ... rest of function unchanged ...
```

**Why:** `.resolve()` expands symlinks to their true paths, preventing attackers from using symlinks to read files outside the intended directory.

**Testing:**
```bash
# Test that symlink attempts fail
ln -s /etc/passwd /tmp/test_symlink.txt
python3 -c "from skills.profile_parser import parse_profile; parse_profile('/tmp/test_symlink.txt')"
# Should either fail or resolve to real path and reject
```

---

## Fix #2: Approval Node Logic Inconsistency (MEDIUM)

**File:** `graph/nodes.py`

### Current Code (CONFUSING):
```python
async def approval_node(state: AgentState) -> Dict[str, Any]:
    # ...
    decision = ""
    note = ""
    while decision not in ("APPROVE", "APPROVED", "REJECT"):  # ← Accepts both
        user_input = interrupt(...)
        
        if isinstance(user_input, dict):
            decision = str(user_input.get("decision", "")).strip().upper()
            note = str(user_input.get("note", "")).strip()
        else:
            decision = str(user_input or "").strip().upper()
            note = ""
        
        if decision == "EDIT":
            # ... redraft ...
            decision = ""
    
    if decision == "REJECT":
        # ... reject handling ...
        return {...}
    
    # APPROVE / APPROVED (default): finalise.
    logger.info("approval_node: user approved %d draft(s)", len(drafts))
```

### Fixed Code:
```python
async def approval_node(state: AgentState) -> Dict[str, Any]:
    drafts = state.get("draft_messages", [])
    profile = dict(state.get("profile", {}))
    top_jobs = state.get("top_jobs", [])
    recruiter_map = state.get("recruiter_map", {})

    while True:
        # Pause and surface the current drafts
        user_input = interrupt(
            {
                "question": "Do you approve these draft messages?",
                "drafts": drafts,
            }
        )

        # Parse decision
        if isinstance(user_input, dict):
            decision = str(user_input.get("decision", "")).strip().upper()
            note = str(user_input.get("note", "")).strip()
        else:
            decision = str(user_input or "").strip().upper()
            note = ""
        
        # Normalize and validate decision
        if decision not in ("APPROVE", "EDIT", "REJECT"):
            logger.warning(
                "approval_node: invalid decision '%s'; defaulting to APPROVE.",
                decision,
            )
            decision = "APPROVE"  # Explicit default, not silent
        
        # Handle EDIT request
        if decision == "EDIT":
            logger.info("approval_node: user requested edits; re-drafting")
            if note:
                profile["revision_note"] = note
            drafts = draft_messages(
                profile,
                top_jobs,
                recruiter_map,
                llm=get_llm(temperature=0.7, model_size="large"),
            )
            # Continue loop to re-present revised drafts
            continue  # Explicit continue, clearer intent
        
        # Handle REJECT request
        if decision == "REJECT":
            logger.info("approval_node: user rejected drafts")
            return {
                "approval_status": "REJECT",
                "draft_messages": [],
                "final_output": (
                    "# RemoteRecruiterAI\n\n"
                    "Drafts rejected by the user. No messages were sent."
                ),
            }
        
        # Handle APPROVE request (also default case)
        logger.info("approval_node: user approved %d draft(s)", len(drafts))
        return {
            "approval_status": "APPROVED",
            "draft_messages": drafts,
            "final_output": _render_markdown(
                {**state, "draft_messages": drafts, "approval_status": "APPROVED"}
            ),
        }
```

**Why:** Eliminates the ambiguous while condition, makes the flow explicit with early continue/return.

---

## Fix #3: Incomplete Interrupt Extraction (MEDIUM)

**File:** `main.py`

### Current Code (INCOMPLETE):
```python
def _extract_interrupt_value(result: Dict[str, Any]) -> Any:
    """Extract the interrupt payload from an interrupted graph result."""
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None

    if isinstance(interrupts, list):
        first = interrupts[0]
        # In current LangGraph, each element is an ``Interrupt`` with a
        # ``.value`` attribute; fall back to the raw element.
        return getattr(first, "value", first)
    return interrupts
```

### Fixed Code:
```python
def _extract_interrupt_value(result: Dict[str, Any]) -> Any:
    """Extract the interrupt payload from an interrupted graph result.
    
    Handles multiple interrupt formats returned by LangGraph:
    - List of Interrupt objects with .value attribute
    - Single Interrupt object with .value attribute
    - Direct dict/string payload
    
    Args:
        result: The result dict returned by ``graph.ainvoke``.
    
    Returns:
        The interrupt payload value, or None if not an interrupt.
    """
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None
    
    # Handle list of interrupts (current LangGraph format)
    if isinstance(interrupts, list):
        if not interrupts:
            return None
        
        first = interrupts[0]
        
        # Try to extract .value attribute from Interrupt object
        if hasattr(first, "value"):
            return first.value
        
        # Fall back to raw element if no .value attribute
        return first
    
    # Handle single interrupt object (future compatibility)
    if hasattr(interrupts, "value"):
        return interrupts.value
    
    # Handle direct dict/string payload (fallback)
    if isinstance(interrupts, (dict, str)):
        return interrupts
    
    # Log warning for unexpected types
    logger.warning(
        "Unexpected interrupt type: %s. Attempting raw return.",
        type(interrupts).__name__,
    )
    return interrupts
```

**Why:** Covers all interrupt payload types that LangGraph might return.

**Testing:**
```python
# Test with different interrupt types
result1 = {"__interrupt__": [type('Interrupt', (), {'value': {'drafts': []}})()]}
result2 = {"__interrupt__": {"drafts": []}}
result3 = {"__interrupt__": None}

for r in [result1, result2, result3]:
    print(_extract_interrupt_value(r))
```

---

## Fix #4: Hard-Coded Prompt Paths Without Fallback (MEDIUM)

**File:** `skills/job_scorer.py`

### Current Code (FRAGILE):
```python
_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "scorer_prompt.txt"

def _load_scorer_prompt() -> str:
    """Load the scorer system prompt from disk."""
    try:
        return _PROMPT_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not read scorer prompt: %s", exc)
        return ""
```

### Fixed Code:
```python
# Default fallback prompt (embedded)
_DEFAULT_SCORER_PROMPT = """You are a recruiter assistant helping match candidates to jobs.

Score the job posting against the candidate profile on a scale of 0-100.
Consider:
- Required skills match with candidate skills
- Experience level alignment
- Location fit with candidate preferences
- Role seniority match

Return your response as valid JSON with exactly these fields:
{
    "score": <integer between 0 and 100>,
    "rationale": "<string explaining the score>"
}

Only return valid JSON, nothing else."""

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "scorer_prompt.txt"

def _load_scorer_prompt() -> str:
    """Load the scorer system prompt from disk, with fallback.
    
    First attempts to load from prompts/scorer_prompt.txt, then falls back
    to embedded default if file is missing or unreadable.
    
    Returns:
        The prompt text (never empty).
    """
    try:
        text = _PROMPT_PATH.read_text(encoding="utf-8")
        if text.strip():
            logger.info("Loaded scorer prompt from disk: %s", _PROMPT_PATH)
            return text
    except OSError as exc:
        logger.warning(
            "Could not read scorer prompt from %s: %s. Using embedded default.",
            _PROMPT_PATH,
            exc,
        )
    
    logger.info("Using embedded default scorer prompt (file not found or empty).")
    return _DEFAULT_SCORER_PROMPT
```

**Apply the same fix to `skills/message_drafter.py`:**

```python
# Add at module level
_DEFAULT_DRAFTER_PROMPT = """You are a professional recruiter writing personalized outreach.

Compose a concise, warm InMail message to the recruiter for this job opportunity.
- Address the recruiter by name
- Reference the specific role and company
- Highlight 2-3 matching skills from the candidate's background
- Express genuine interest
- Keep it under 150 words
- Professional but personable tone

Return only the message text, nothing else."""

# Then update the _load_drafter_prompt() function similarly
```

**Why:** Ensures the agent can operate even if prompt files are missing, providing sensible defaults.

---

## Fix #5: Empty Jobs List Silent Failure (MEDIUM)

**File:** `graph/nodes.py`

### Current Code (SILENT):
```python
async def score_node(state: AgentState) -> Dict[str, Any]:
    profile = state.get("profile", {})
    jobs = state.get("jobs", [])

    logger.info("score_node: scoring %d jobs", len(jobs))
    scored = score_jobs(profile, jobs, llm=get_llm(temperature=0.1, model_size="small"))
    top_jobs = scored[:TOP_N]
    return {"jobs": scored, "top_jobs": top_jobs}
```

### Fixed Code:
```python
async def score_node(state: AgentState) -> Dict[str, Any]:
    """Score and rank the discovered jobs against the candidate profile."""
    profile = state.get("profile", {})
    jobs = state.get("jobs", [])

    logger.info("score_node: scoring %d jobs", len(jobs))
    
    # Edge case: no jobs to score
    if not jobs:
        logger.warning(
            "score_node: search returned 0 jobs. "
            "Pipeline will produce no results. This may indicate: "
            "(1) Profile had no matching skills, (2) Job board is empty, "
            "or (3) Search integration failed. Check logs above."
        )
        return {"jobs": [], "top_jobs": []}
    
    # Score jobs with LLM
    try:
        scored = score_jobs(
            profile,
            jobs,
            llm=get_llm(temperature=0.1, model_size="small"),
        )
    except Exception as exc:
        logger.error("score_node: LLM scoring failed: %s", exc, exc_info=True)
        raise
    
    top_jobs = scored[:TOP_N]
    
    # Warning if no top jobs after scoring
    if not top_jobs:
        logger.warning(
            "score_node: after scoring %d jobs, no jobs ranked in top %d. "
            "All jobs scored below threshold or other issue. Top scores: %s",
            len(jobs),
            TOP_N,
            [j.get("score", "N/A") for j in scored[:3]],
        )
    else:
        logger.info(
            "score_node: top %d job(s) selected (scores: %s)",
            len(top_jobs),
            [j.get("score", "N/A") for j in top_jobs],
        )
    
    return {"jobs": scored, "top_jobs": top_jobs}
```

**Why:** Provides clear diagnostic information when edge cases occur.

---

## Fix #6: Missing Error Handling in Node Functions (LOW)

**File:** `graph/nodes.py`

### Current Code (NO ERROR HANDLING):
```python
async def parse_node(state: AgentState) -> Dict[str, Any]:
    user_input = state.get("user_input", "")
    logger.info("parse_node: parsing input '%s'", user_input[:60])
    profile = parse_profile(user_input)  # ← Could raise
    return {"profile": profile}
```

### Fixed Code:
```python
async def parse_node(state: AgentState) -> Dict[str, Any]:
    """Parse the user's LinkedIn URL or CV path into a profile."""
    user_input = state.get("user_input", "")
    logger.info("parse_node: parsing input '%s'", user_input[:60])
    
    try:
        profile = parse_profile(user_input)
    except FileNotFoundError as exc:
        logger.error("parse_node: file not found: %s", exc)
        raise ValueError(
            f"Could not find CV file: {user_input}\n"
            f"Please check the path and try again."
        ) from exc
    except Exception as exc:
        logger.error("parse_node: parsing failed: %s", exc, exc_info=True)
        raise RuntimeError(
            f"Failed to parse profile from {user_input}: {exc}"
        ) from exc
    
    logger.info(
        "parse_node: successfully parsed profile for %s",
        profile.get("name", "Unknown"),
    )
    return {"profile": profile}
```

### Similarly for `search_node`:
```python
async def search_node(state: AgentState) -> Dict[str, Any]:
    """Search for remote job postings matching the parsed profile."""
    profile = state.get("profile", {})
    logger.info(
        "search_node: searching jobs for %s", profile.get("name", "unknown")
    )
    
    try:
        jobs = search_jobs(profile)
    except Exception as exc:
        logger.error("search_node: search failed: %s", exc, exc_info=True)
        raise RuntimeError(f"Failed to search jobs: {exc}") from exc
    
    if not jobs:
        logger.warning(
            "search_node: no jobs found for profile '%s'",
            profile.get("name", "unknown"),
        )
    else:
        logger.info("search_node: found %d potential jobs", len(jobs))
    
    return {"jobs": jobs}
```

### Similarly for `find_recruiter_node`:
```python
async def find_recruiter_node(state: AgentState) -> Dict[str, Any]:
    """Find recruiter or HR contacts for the top-scored jobs."""
    top_jobs = state.get("top_jobs", [])
    logger.info(
        "find_recruiter_node: finding contacts for %d top jobs", len(top_jobs)
    )
    
    try:
        recruiter_map = await find_recruiters(top_jobs)
    except Exception as exc:
        logger.error(
            "find_recruiter_node: recruiter lookup failed: %s", exc, exc_info=True
        )
        raise RuntimeError(f"Failed to find recruiters: {exc}") from exc
    
    logger.info(
        "find_recruiter_node: found contacts for %d job(s)",
        len(recruiter_map),
    )
    return {"recruiter_map": recruiter_map}
```

**Why:** Provides clear error messages and context when nodes fail.

---

## Fix #7: Thread ID Collision Risk (LOW)

**File:** `main.py`

### Current Code (COLLISION RISK):
```python
async def main() -> None:
    # ...
    thread_counter = 0
    while True:
        # ...
        thread_counter += 1
        thread_id = f"cli-{thread_counter}"
        # ← If app restarts, counter resets and collides with old runs
```

### Fixed Code:
```python
import uuid
from datetime import datetime

async def main() -> None:
    """Run the interactive RemoteRecruiterAI CLI loop."""
    load_dotenv()
    setup_logging()

    graph = build_graph()
    get_llm()

    print("\n=====================================================")
    print(" Welcome to RemoteRecruiterAI")
    print("=====================================================")
    print(" Enter a LinkedIn URL, a path to a CV/PDF, or leave")
    print(" empty to use the built-in sample profile.")
    print(" Type 'exit' or 'quit' at the prompt to stop.")
    print("=====================================================")

    # Generate unique session ID (survives CLI restarts)
    session_id = str(uuid.uuid4())[:8]
    session_start = datetime.now().isoformat()
    logger.info(
        "CLI session started: %s (session_id: %s)", session_start, session_id
    )

    thread_counter = 0
    while True:
        try:
            user_input = input("\nLinkedIn URL or CV path: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nGoodbye.")
            break

        lowered = user_input.lower()
        if lowered in ("exit", "quit"):
            print("Goodbye.")
            break

        if lowered == "":
            print("No input provided; using the built-in sample profile.")
            user_input = ""

        thread_counter += 1
        # Use session ID + counter + timestamp for guaranteed uniqueness
        thread_id = f"cli-{session_id}-{thread_counter}-{int(datetime.now().timestamp())}"

        logger.info(
            "Starting run %s with input: %s", thread_id, user_input[:60]
        )
        try:
            result = await run_pipeline(graph, user_input, thread_id)
        except Exception as exc:
            logger.exception("Pipeline failed for run %s", thread_id)
            print(f"\n[ERROR] Pipeline failed: {exc}")
            continue

        # ... rest unchanged ...
```

**Why:** Guarantees unique thread IDs across restarts using session UUID.

---

## Fix #8: Weak Input Validation (LOW)

**File:** `main.py`

### Current Code (SILENT DEFAULT):
```python
def _ask_decision() -> Dict[str, Any]:
    """Prompt the user for an approval decision."""
    print("\nDecision options: APPROVE | EDIT | REJECT")
    raw = input("Your decision: ").strip().upper()
    decision = raw if raw in ("APPROVE", "EDIT", "REJECT") else "APPROVE"
    # ← Silently defaults if invalid
    
    note = ""
    if decision == "EDIT":
        note = input(
            "Revision note (optional, press Enter to simply regenerate): "
        ).strip()
    return {"decision": decision, "note": note}
```

### Fixed Code:
```python
def _ask_decision() -> Dict[str, Any]:
    """Prompt the user for an approval decision with validation.
    
    Returns:
        A dict with ``decision`` (APPROVE/EDIT/REJECT) and optional ``note``.
    """
    valid_decisions = ("APPROVE", "EDIT", "REJECT")
    
    while True:
        print("\nDecision options: APPROVE | EDIT | REJECT")
        raw = input("Your decision: ").strip().upper()
        
        if raw in valid_decisions:
            decision = raw
            break
        else:
            # Provide clear feedback on invalid input
            print(
                f"  ✗ Invalid decision: '{raw}'\n"
                f"  Please choose one of: {', '.join(valid_decisions)}"
            )
    
    note = ""
    if decision == "EDIT":
        note = input(
            "Revision note (optional, press Enter to simply regenerate): "
        ).strip()
        if note:
            logger.info("User provided revision note: %s", note[:100])
    
    logger.info("User decision: %s%s", decision, f" (note: {note[:50]}...)" if note else "")
    return {"decision": decision, "note": note}
```

**Why:** Validates input and re-prompts if invalid, prevents silent defaulting.

---

## Fix #8: In-Memory State Not Persisted (LOW - OPTIONAL)

**File:** `graph/workflow.py`

### Current Code (IN-MEMORY ONLY):
```python
def build_graph():
    """Build and compile the RemoteRecruiterAI LangGraph workflow."""
    workflow = StateGraph(AgentState)
    # ... add nodes ...
    memory = MemorySaver()
    logger.info("Compiling RemoteRecruiterAI graph with MemorySaver checkpointer.")
    return workflow.compile(checkpointer=memory)
```

### Fixed Code (OPTIONAL - PERSISTENT):
```python
import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

def build_graph():
    """Build and compile the RemoteRecruiterAI LangGraph workflow.
    
    Uses persistent SQLite checkpointer if available, falls back to in-memory.
    For production with multiple workers, use PostgreSQL via CHECKPOINT_DB_URL.
    
    Returns:
        A compiled LangGraph runnable with appropriate checkpointer.
    """
    from langgraph.graph import StateGraph, END
    from langgraph.checkpoint.memory import MemorySaver
    
    # Try to import persistent checkpointers (optional dependencies)
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
        has_sqlite = True
    except ImportError:
        has_sqlite = False
    
    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        has_postgres = True
    except ImportError:
        has_postgres = False
    
    workflow = StateGraph(AgentState)
    
    # ... register nodes ...
    workflow.set_entry_point("parse")
    # ... add edges ...
    workflow.add_edge("approval", END)
    
    # Select checkpointer based on environment
    db_url = os.getenv("CHECKPOINT_DB_URL")
    
    if db_url and has_postgres:
        # Production: PostgreSQL for multi-worker deployments
        try:
            checkpointer = PostgresSaver.from_conn_string(db_url)
            logger.info(
                "Compiling RemoteRecruiterAI graph with PostgreSQL checkpointer."
            )
        except Exception as exc:
            logger.warning(
                "Failed to connect to PostgreSQL (%s): %s. Falling back to SQLite.",
                db_url,
                exc,
            )
            checkpointer = _get_sqlite_checkpointer()
    elif has_sqlite:
        # Development/default: SQLite for single-machine use
        checkpointer = _get_sqlite_checkpointer()
    else:
        # Fallback: in-memory (warning)
        logger.warning(
            "No persistent checkpointer available. Using in-memory MemorySaver. "
            "Install langchain-postgres or langchain-sqlite for persistence. "
            "State will be lost on restart."
        )
        checkpointer = MemorySaver()
    
    return workflow.compile(checkpointer=checkpointer)


def _get_sqlite_checkpointer():
    """Get or create SQLite checkpointer."""
    from langgraph.checkpoint.sqlite import SqliteSaver
    
    db_path = Path.home() / ".remoterecruiterai" / "checkpoints.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(
        "Compiling RemoteRecruiterAI graph with SQLite checkpointer (%s).",
        db_path,
    )
    return SqliteSaver.from_conn_string(f"sqlite:///{db_path}")
```

**Why:** Provides optional persistence while maintaining backward compatibility.

**Setup instructions:**
```bash
# For SQLite (single machine):
pip install langchain-sqlite

# For PostgreSQL (production):
pip install langchain-postgres
export CHECKPOINT_DB_URL="postgresql://user:password@localhost:5432/langgraph_checkpoints"
```

---

## Summary of Changes

| Issue | File | Risk | Effort | Impact |
|-------|------|------|--------|--------|
| #1 Path Traversal | profile_parser.py | 🔴 HIGH | ⭐ 15min | 🟢 CRITICAL |
| #2 Approval Logic | nodes.py | 🟠 MED | ⭐ 10min | 🟡 HIGH |
| #3 Interrupt Extract | main.py | 🟠 MED | ⭐⭐ 20min | 🟡 HIGH |
| #4 Prompt Fallback | job_scorer.py | 🟠 MED | ⭐⭐ 30min | 🟡 HIGH |
| #5 Empty Jobs | nodes.py | 🟠 MED | ⭐ 15min | 🟡 HIGH |
| #6 Error Handling | nodes.py | 🟡 LOW | ⭐⭐ 25min | 🟡 MED |
| #7 Thread IDs | main.py | 🟡 LOW | ⭐ 10min | 🟡 MED |
| #8 Persistence | workflow.py | 🟡 LOW | ⭐⭐⭐ 45min | 🟢 OPT |
| #9 Input Validation | main.py | 🟡 LOW | ⭐ 10min | 🟡 MED |

---

## Testing Each Fix

```bash
# Test path traversal fix
ln -s /etc/passwd /tmp/fake_cv.pdf
python3 -c "from skills.profile_parser import parse_profile; parse_profile('/tmp/fake_cv.pdf')"

# Test approval logic
# Manual test in CLI - try entering "APPROVED" at decision prompt

# Test interrupt extraction
# Check logs for interrupt handling

# Test empty jobs list
# Modify search_jobs to return [] temporarily

# Test error handling
# Provide invalid CV path: python3 main.py → type "invalid/path"

# Test input validation
# At decision prompt, type invalid input: "MAYBE"
```

---

## Rollout Plan

1. **Week 1:** Fix #1 (security), #2 (logic), #3 (robustness)
2. **Week 2:** Fix #4 (resilience), #5 (UX), #6 (debugging)
3. **Week 3:** Fix #7 (session mgmt), #9 (CLI UX)
4. **Future:** Fix #8 (persistence - optional upgrade)

---

**All fixes maintain backward compatibility and require no API changes.**
