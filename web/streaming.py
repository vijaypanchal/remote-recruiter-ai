"""Streaming bridge between the LangGraph pipeline and the WebSocket chat.

The compiled graph is a linear state machine:

    parse -> search -> score -> find_recruiter -> draft -> present -> approval

``stream_mode="updates"`` yields a chunk per completed node, which lets the web
layer translate each stage into a human-readable progress event. The
``approval`` node uses LangGraph's ``interrupt()``, so the stream stops there
and a ``drafts`` event is emitted; the caller resumes the graph later with a
``Command(resume=<decision>)``, which re-streams and may interrupt again on an
EDIT loop.

Events emitted (as plain dicts suitable for JSON-over-WebSocket):

    {"type": "status", "stage": "parse", "label": "Parsing profile..."}
    {"type": "drafts", "drafts": [...]}
    {"type": "done",   "final_output": "..."}
    {"type": "error",  "message": "..."}
"""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional

from langgraph.types import Command

logger = logging.getLogger(__name__)

# Human-readable labels for each pipeline stage, in execution order.
STAGE_LABELS: Dict[str, str] = {
    "parse": "Parsing profile...",
    "search": "Searching remote jobs...",
    "score": "Scoring job matches...",
    "find_recruiter": "Finding recruiters...",
    "draft": "Drafting InMail messages...",
    "present": "Rendering your shortlist...",
    "approval": "Finalising result...",
}

# The stages shown to the user as a progress stepper (approval is handled
# separately because it pauses for a decision).
PROGRESS_STAGES: List[str] = [
    "parse",
    "search",
    "score",
    "find_recruiter",
    "draft",
    "present",
]


def _interrupt_payload(chunk: Mapping[str, Any]) -> Optional[Any]:
    """Extract the ``interrupt()`` payload from a stream chunk, if present.

    LangGraph emits interrupts under the ``__interrupt__`` key. The value is
    typically a tuple/list of ``Interrupt`` objects in current releases, but
    older or direct formats may return a single object or a raw dict/string.
    Mirrors the logic in ``main._extract_interrupt_value``.

    Args:
        chunk: A single chunk yielded by ``astream``.

    Returns:
        The interrupt payload (e.g. ``{"question": ..., "drafts": [...]}``),
        or ``None`` if the chunk is not an interrupt.
    """
    raw = chunk.get("__interrupt__")
    if raw is None:
        return None

    if isinstance(raw, (list, tuple)):
        for item in raw:
            if hasattr(item, "value"):
                return item.value
        return raw[0] if raw else None

    if hasattr(raw, "value"):
        return raw.value

    return raw


def _drafts_from_payload(payload: Any) -> List[Dict[str, Any]]:
    """Return the draft-message list carried by an interrupt payload.

    Args:
        payload: The interrupt payload value.

    Returns:
        A list of draft message dicts (possibly empty).
    """
    if isinstance(payload, dict):
        return payload.get("drafts", []) or []
    return []


async def _stream_events(
    graph: Any,
    input_payload: Any,
    thread_id: str,
) -> AsyncIterator[Dict[str, Any]]:
    """Stream a single graph invocation into progress/done/error events.

    Runs until the graph either interrupts (yielding a ``drafts`` event) or
    completes (yielding a ``done`` event with the final Markdown output).

    Args:
        graph: The compiled LangGraph runnable.
        input_payload: Either an initial-state dict (first run) or a
            :class:`langgraph.types.Command` (a resume request).
        thread_id: Checkpointer thread identifier for this conversation.

    Yields:
        Event dicts as described in the module docstring.
    """
    config = {"configurable": {"thread_id": thread_id}}
    final_output = ""

    try:
        async for chunk in graph.astream(
            input_payload,
            config=config,
            stream_mode="updates",
        ):
            payload = _interrupt_payload(chunk)
            if payload is not None:
                drafts = _drafts_from_payload(payload)
                logger.info("Pipeline interrupted with %d draft(s).", len(drafts))
                yield {"type": "drafts", "drafts": drafts}
                return

            for node, update in chunk.items():
                if node == "__interrupt__":
                    continue
                if isinstance(update, dict) and update.get("final_output"):
                    final_output = update["final_output"]
                label = STAGE_LABELS.get(node)
                if label:
                    yield {"type": "status", "stage": node, "label": label}

        # Stream finished without an interrupt: the graph completed.
        yield {"type": "done", "final_output": final_output}
    except Exception as exc:  # noqa: BLE001 - surface any pipeline failure to the UI
        logger.exception("Pipeline stream failed for thread %s", thread_id)
        yield {"type": "error", "message": str(exc)}


async def stream_initial(
    graph: Any,
    user_input: str,
    thread_id: str,
) -> AsyncIterator[Dict[str, Any]]:
    """Stream the first pass of the pipeline from a fresh initial state.

    Args:
        graph: The compiled LangGraph runnable.
        user_input: The candidate's LinkedIn URL, CV path, or empty string
            (which selects the built-in sample profile).
        thread_id: Checkpointer thread identifier.

    Yields:
        Event dicts (status -> drafts/done/error).
    """
    initial_state: Dict[str, Any] = {"user_input": user_input}
    async for event in _stream_events(graph, initial_state, thread_id):
        yield event


async def stream_resume(
    graph: Any,
    decision: Mapping[str, Any],
    thread_id: str,
) -> AsyncIterator[Dict[str, Any]]:
    """Resume an interrupted pipeline with an approval decision.

    Args:
        graph: The compiled LangGraph runnable.
        decision: A mapping with ``decision`` (APPROVE/EDIT/REJECT) and an
            optional ``note`` (for EDIT).
        thread_id: Checkpointer thread identifier.

    Yields:
        Event dicts (status -> drafts/done/error). On an EDIT the graph
        re-interrupts, so another ``drafts`` event is emitted and the caller
        should ask the user again.
    """
    async for event in _stream_events(graph, Command(resume=decision), thread_id):
        yield event
