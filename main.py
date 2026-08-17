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
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from langgraph.types import Command

from graph.workflow import build_graph
from core.llm_gateway import get_llm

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
        print(f"\n[{idx}] {draft.get('job_title', 'Unknown')} @ "
              f"{draft.get('company', 'Unknown')}")
        print(f"    To: {recruiter.get('name', 'Unknown')} "
              f"({recruiter.get('email', '')})")
        print("    " + "-" * 62)
        print("    " + (draft.get("message", "") or "").replace("\n", "\n    "))
    print("\n" + "=" * 72)


def _extract_interrupt_value(result: Dict[str, Any]) -> Any:
    """Extract the interrupt payload from an interrupted graph result.

    Args:
        result: The result dict returned by ``graph.ainvoke``.

    Returns:
        The interrupt payload (an ``Interrupt.value`` when available), or
        ``None`` if the result is not an interrupt.
    """
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None

    if isinstance(interrupts, list):
        first = interrupts[0]
        # In current LangGraph, each element is an ``Interrupt`` with a
        # ``.value`` attribute; fall back to the raw element.
        return getattr(first, "value", first)
    return interrupts


def _ask_decision() -> Dict[str, Any]:
    """Prompt the user for an approval decision.

    Returns:
        A dict with ``decision`` and ``note`` keys suitable for resuming the
        graph via ``Command(resume=...)``.
    """
    print("\nDecision options: APPROVE | EDIT | REJECT")
    raw = input("Your decision: ").strip().upper()
    decision = raw if raw in ("APPROVE", "EDIT", "REJECT") else "APPROVE"

    note = ""
    if decision == "EDIT":
        note = input(
            "Revision note (optional, press Enter to simply regenerate): "
        ).strip()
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
        thread_id = f"cli-{thread_counter}"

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