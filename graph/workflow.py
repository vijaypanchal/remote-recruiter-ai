"""LangGraph workflow compilation for RemoteRecruiterAI.

Builds and compiles the agent as a linear ``StateGraph`` over
:class:`AgentState`:

    parse -> search -> score -> find_recruiter -> draft -> present -> approval

The compiled graph uses a checkpointer for state persistence and to power the
``interrupt()`` used in the approval step. By default uses in-memory MemorySaver,
but can be configured to use persistent SQLite or PostgreSQL via environment
variables.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from graph.nodes import (
    approval_node,
    draft_node,
    find_recruiter_node,
    parse_node,
    present_node,
    score_node,
    search_node,
)
from graph.state import AgentState

logger = logging.getLogger(__name__)


def _get_sqlite_checkpointer():
    """Get or create SQLite checkpointer.

    Returns:
        A configured SqliteSaver instance.
    """
    from langgraph.checkpoint.sqlite import SqliteSaver

    db_path = Path.home() / ".remoterecruiterai" / "checkpoints.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Compiling RemoteRecruiterAI graph with SQLite checkpointer (%s).",
        db_path,
    )
    return SqliteSaver.from_conn_string(f"sqlite:///{db_path}")


def build_graph():
    """Build and compile the RemoteRecruiterAI LangGraph workflow.

    Uses persistent storage when available, falls back to in-memory.
    For production with multiple workers, configure CHECKPOINT_DB_URL
    environment variable to use PostgreSQL.

    Returns:
        A compiled LangGraph runnable with appropriate checkpointer.
    """
    workflow = StateGraph(AgentState)

    # Register all seven nodes.
    workflow.add_node("parse", parse_node)
    workflow.add_node("search", search_node)
    workflow.add_node("score", score_node)
    workflow.add_node("find_recruiter", find_recruiter_node)
    workflow.add_node("draft", draft_node)
    workflow.add_node("present", present_node)
    workflow.add_node("approval", approval_node)

    # Entry point.
    workflow.set_entry_point("parse")

    # Linear edges as specified: parse -> search -> score -> find_recruiter
    # -> draft -> present -> approval -> END.
    workflow.add_edge("parse", "search")
    workflow.add_edge("search", "score")
    workflow.add_edge("score", "find_recruiter")
    workflow.add_edge("find_recruiter", "draft")
    workflow.add_edge("draft", "present")
    workflow.add_edge("present", "approval")
    workflow.add_edge("approval", END)

    # FIX #8: Select checkpointer based on environment and available packages
    db_url = os.getenv("CHECKPOINT_DB_URL")

    if db_url:
        # Production: Try PostgreSQL if URL provided
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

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
        except ImportError:
            logger.warning(
                "PostgreSQL connector not installed. Falling back to SQLite. "
                "Install langchain-postgres for production use."
            )
            checkpointer = _get_sqlite_checkpointer()
    else:
        # Development: Try SQLite, fall back to in-memory
        try:
            checkpointer = _get_sqlite_checkpointer()
        except ImportError:
            # Fallback: in-memory (warning)
            logger.warning(
                "No persistent checkpointer available. Using in-memory MemorySaver. "
                "Install langchain-sqlite for persistence. "
                "State will be lost on restart."
            )
            checkpointer = MemorySaver()

    return workflow.compile(checkpointer=checkpointer)
