#!/usr/bin/env python3
"""RemoteRecruiterAI — command-line entry point.

Loads environment configuration, sets up file logging, initialises the
compiled LangGraph workflow, and runs an interactive CLI. The CLI handles
LangGraph interrupts (the approval step) by showing drafts and resuming the
graph with an APPROVE / EDIT / REJECT decision.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from langgraph.types import Command

from core.llm_gateway import get_llm
from graph.workflow import build_graph

logger = logging.getLogger(__name__)

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_FILE = LOG_DIR / "agent.log"


def setup_logging() -> None:
    """Configure logging to write to ``./logs/agent.log`` and the console."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    handlers: List[logging.Handler] = [
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ]

    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
    logger.info("Logging initialised at level %s -> %s", level_name, LOG_FILE)


def _print_drafts(drafts: List[Dict[str, Any]]) -> None:
    """Pretty-print the drafted messages to the console.

    Args:
        drafts: List of message dicts (``job_title``, ``company``,
            ``recruiter``, ``message``).
    """
    print("\n" + "=" * 72)
    print("DRAFT INMAIL MESSAGES")
    print("=" * 72)
    for idx, draft in enumerate(drafts, start=1):
        recruiter = draft.get("recruiter", {})
        print(
            f"\n[{idx}] {draft.get('job_title', 'Unknown')} @ "
            f"{draft.get('company', 'Unknown')}"
        )
        print(
            f"    To: {recruiter.get('name', 'Unknown')} "
            f"({recruiter.get('email', '')})"
        )
        print("    " + "-" * 62)
        print("    " + (draft.get("message", "") or "").replace("\n", "\n    "))
    print("\n" + "=" * 72)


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

    # FIX #3: Handle list of interrupts (current LangGraph format)
    if isinstance(interrupts, list):
        if not interrupts:
            return None

        first = interrupts[0]

        # Try to extract .value attribute from Interrupt object
        if hasattr(first, "value"):
            return first.value

        # Fall back to raw element if no .value attribute
        return first

    # FIX #3: Handle single interrupt object (future compatibility)
    if hasattr(interrupts, "value"):
        return interrupts.value

    # FIX #3: Handle direct dict/string payload (fallback)
    if isinstance(interrupts, (dict, str)):
        return interrupts

    # Log warning for unexpected types
    logger.warning(
        "Unexpected interrupt type: %s. Attempting raw return.",
        type(interrupts).__name__,
    )
    return interrupts


def _ask_decision() -> Dict[str, Any]:
    """Prompt the user for an approval decision with validation.

    Validates input and re-prompts if invalid. Never silently defaults.

    Returns:
        A dict with ``decision`` (APPROVE/EDIT/REJECT) and optional ``note``
        keys suitable for resuming the graph via ``Command(resume=...)``.
    """
    valid_decisions = ("APPROVE", "EDIT", "REJECT")

    # FIX #9: Validate input with loop until valid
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

    logger.info(
        "User decision: %s%s",
        decision,
        f" (note: {note[:50]}...)" if note else "",
    )
    return {"decision": decision, "note": note}


async def run_pipeline(
    graph: Any,
    user_input: str,
    thread_id: str,
) -> Dict[str, Any]:
    """Execute the graph for a single user input, handling interrupts.

    The LLM is resolved inside the graph nodes via :func:`core.llm_gateway.get_llm`,
    so no model instance is passed here.

    Args:
        graph: The compiled LangGraph workflow.
        user_input: The candidate's LinkedIn URL or CV path.
        thread_id: Checkpointer thread identifier for this run.

    Returns:
        The final graph state (containing ``final_output`` Markdown).
    """
    config = {"configurable": {"thread_id": thread_id}}
    initial_state: Dict[str, Any] = {"user_input": user_input}

    result = await graph.ainvoke(initial_state, config=config)

    # Keep resolving interrupts until the graph completes (an EDIT loop can
    # interrupt multiple times before final approval/rejection).
    while True:
        payload = _extract_interrupt_value(result)
        if payload is None:
            break

        if isinstance(payload, dict):
            drafts = payload.get("drafts", [])
        else:
            drafts = result.get("draft_messages", [])

        _print_drafts(drafts)
        decision = _ask_decision()
        logger.info("Resuming graph with decision: %s", decision["decision"])

        result = await graph.ainvoke(Command(resume=decision), config=config)

    return result


async def main() -> None:
    """Run the interactive RemoteRecruiterAI CLI loop."""
    load_dotenv()
    setup_logging()

    graph = build_graph()

    # Fail fast at startup: resolve the provider-agnostic LLM once so a
    # missing API key (or missing provider package) surfaces immediately with
    # a clear error, and the singleton is warmed before the CLI loop starts.
    get_llm()

    print("\n=====================================================")
    print(" Welcome to RemoteRecruiterAI")
    print("=====================================================")
    print(" Enter a LinkedIn URL, a path to a CV/PDF, or leave")
    print(" empty to use the built-in sample profile.")
    print(" Type 'exit' or 'quit' at the prompt to stop.")
    print("=====================================================")

    # FIX #7: Generate unique session ID (survives CLI restarts)
    session_id = str(uuid.uuid4())[:8]
    session_start = datetime.now().isoformat()
    logger.info("CLI session started: %s (session_id: %s)", session_start, session_id)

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
        # FIX #7: Use session ID + counter + timestamp for guaranteed uniqueness
        thread_id = (
            f"cli-{session_id}-{thread_counter}-{int(datetime.now().timestamp())}"
        )

        logger.info("Starting run %s with input: %s", thread_id, user_input[:60])
        try:
            result = await run_pipeline(graph, user_input, thread_id)
        except Exception as exc:  # noqa: BLE001 - surface any pipeline failure
            logger.exception("Pipeline failed for run %s", thread_id)
            print(f"\n[ERROR] Pipeline failed: {exc}")
            continue

        final_output = result.get("final_output", "")
        print("\n" + "#" * 72)
        print("FINAL OUTPUT")
        print("#" * 72)
        print(final_output or "_No output produced._")
        print("#" * 72)

        logger.info(
            "Run %s finished with status %s.",
            thread_id,
            result.get("approval_status", "UNKNOWN"),
        )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted. Goodbye.")
