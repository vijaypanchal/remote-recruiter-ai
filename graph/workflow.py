"""LangGraph workflow compilation for RemoteRecruiterAI.

Builds and compiles the agent as a linear ``StateGraph`` over
:class:`AgentState`:

    parse -> search -> score -> find_recruiter -> draft -> present -> approval

The compiled graph uses a ``MemorySaver`` checkpointer for state persistence
and to power the ``interrupt()`` used in the approval step.
"""

from __future__ import annotations

import logging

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


def build_graph():
    """Build and compile the RemoteRecruiterAI LangGraph workflow.

    Returns:
        A compiled LangGraph runnable with an in-memory checkpointer.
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

    # In-memory checkpointer provides state persistence and enables interrupts.
    memory = MemorySaver()
    logger.info("Compiling RemoteRecruiterAI graph with MemorySaver checkpointer.")
    return workflow.compile(checkpointer=memory)