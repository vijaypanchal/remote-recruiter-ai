"""LangGraph node functions for the RemoteRecruiterAI agent.

Each function receives the current :class:`AgentState` and returns a partial
state update. The orchestration flow is:

    parse -> search -> score -> find_recruiter -> draft -> present -> approval

The ``approval_node`` pauses the graph with ``interrupt()`` so the CLI can
surface drafts to the user and resume with an APPROVE / EDIT / REJECT decision.

The LLM instance is obtained from :func:`core.llm_gateway.get_llm`, which
auto-detects the provider from the API keys present in ``.env`` and returns a
cached (singleton) model per temperature. Scoring uses a low temperature
(0.1) and a small/fast model; drafting uses a higher temperature (0.7) and a
large model. Node functions therefore do not accept credentials or
RunnableConfig bindings — provider selection lives entirely in the gateway.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from langgraph.types import interrupt

from core.llm_gateway import get_llm
from graph.state import AgentState
from skills.message_drafter import draft_messages
from skills.job_scorer import score_jobs
from skills.job_searcher import search_jobs
from skills.profile_parser import parse_profile
from skills.recruiter_finder import find_recruiters

# ``interrupt`` is exported from ``langgraph.types`` in current LangGraph
# releases. Older examples referenced ``langgraph.checkpoint``, but that
# module only exposes checkpointer classes (e.g. ``MemorySaver``).

logger = logging.getLogger(__name__)

# How many top-scored jobs advance to recruiter lookup and drafting.
TOP_N = 3


async def parse_node(state: AgentState) -> Dict[str, Any]:
    """Parse the user's LinkedIn URL or CV path into a profile.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the parsed ``profile``.
    """
    user_input = state.get("user_input", "")
    logger.info("parse_node: parsing input '%s'", user_input[:60])
    profile = parse_profile(user_input)
    return {"profile": profile}


async def search_node(state: AgentState) -> Dict[str, Any]:
    """Search for remote job postings matching the parsed profile.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the discovered ``jobs``.
    """
    profile = state.get("profile", {})
    logger.info(
        "search_node: searching jobs for %s", profile.get("name", "unknown")
    )
    jobs = search_jobs(profile)
    return {"jobs": jobs}


async def score_node(state: AgentState) -> Dict[str, Any]:
    """Score and rank the discovered jobs against the candidate profile.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the sorted ``top_jobs`` and the full
        annotated ``jobs`` list.
    """
    profile = state.get("profile", {})
    jobs = state.get("jobs", [])

    logger.info("score_node: scoring %d jobs", len(jobs))
    # Deterministic scoring: low temperature, small/fast model.
    scored = score_jobs(profile, jobs, llm=get_llm(temperature=0.1, model_size="small"))
    top_jobs = scored[:TOP_N]
    return {"jobs": scored, "top_jobs": top_jobs}


async def find_recruiter_node(state: AgentState) -> Dict[str, Any]:
    """Find recruiter or HR contacts for the top-scored jobs.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the ``recruiter_map``.
    """
    top_jobs = state.get("top_jobs", [])
    logger.info(
        "find_recruiter_node: finding contacts for %d top jobs", len(top_jobs)
    )
    recruiter_map = await find_recruiters(top_jobs)
    return {"recruiter_map": recruiter_map}


async def draft_node(state: AgentState) -> Dict[str, Any]:
    """Draft personalised InMail messages for each top job.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the ``draft_messages`` list.
    """
    profile = state.get("profile", {})
    top_jobs = state.get("top_jobs", [])
    recruiter_map = state.get("recruiter_map", {})

    logger.info("draft_node: drafting %d messages", len(top_jobs))
    # Creative drafting: higher temperature, large model.
    drafts = draft_messages(
        profile, top_jobs, recruiter_map, llm=get_llm(temperature=0.7, model_size="large")
    )
    return {"draft_messages": drafts}


def _render_markdown(state: AgentState) -> str:
    """Render the shortlist and drafts as Markdown.

    Args:
        state: Current agent state.

    Returns:
        A Markdown-formatted summary of top jobs, recruiters, and drafts.
    """
    profile = state.get("profile", {})
    top_jobs = state.get("top_jobs", [])
    recruiter_map = state.get("recruiter_map", {})
    drafts = state.get("draft_messages", [])
    approval = state.get("approval_status", "PENDING")

    name = profile.get("name", "Candidate")
    lines: List[str] = [
        f"# RemoteRecruiterAI — Shortlist for {name}",
        "",
        f"**Approval status:** {approval}",
        "",
        "## Top Jobs",
        "",
    ]

    if not top_jobs:
        lines.append("_No jobs matched._")
    else:
        for idx, job in enumerate(top_jobs, start=1):
            score = job.get("score", "N/A")
            rationale = job.get("rationale", "")
            lines.append(
                f"{idx}. **{job.get('title', 'Untitled')}** — "
                f"{job.get('company', 'Unknown')} "
                f"(score: {score})"
            )
            lines.append(f"   - Location: {job.get('location', 'N/A')}")
            lines.append(f"   - {rationale}")

    lines.append("")
    lines.append("## Matched Recruiters")
    lines.append("")
    for job_id, recruiter in recruiter_map.items():
        lines.append(
            f"- **{job_id}**: {recruiter.get('name', 'Unknown')} — "
            f"{recruiter.get('title', '')} "
            f"(`{recruiter.get('email', '')}`)"
        )

    lines.append("")
    lines.append("## Draft Messages")
    lines.append("")
    for draft in drafts:
        lines.append(
            f"### {draft.get('job_title', 'Job')} @ "
            f"{draft.get('company', 'Company')}"
        )
        lines.append("")
        lines.append(draft.get("message", ""))
        lines.append("")

    return "\n".join(lines)


async def present_node(state: AgentState) -> Dict[str, Any]:
    """Render the Markdown summary of top jobs, recruiters, and drafts.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the ``final_output`` Markdown string.
    """
    logger.info("present_node: rendering final output")
    return {"final_output": _render_markdown(state)}


async def approval_node(state: AgentState) -> Dict[str, Any]:
    """Pause the graph and wait for human approval of the drafted messages.

    Uses :func:`interrupt` to surface the drafts to the caller, then resumes
    when the graph is re-invoked with ``Command(resume=<decision>)``. The
    decision is one of ``APPROVE``, ``EDIT``, or ``REJECT``. On ``EDIT`` the
    drafts are regenerated with the provided revision note and the user is
    prompted again via a second interrupt, looping until they approve or
    reject.

    Args:
        state: Current agent state.

    Returns:
        Partial state update with the final ``approval_status``,
        ``draft_messages`` and ``final_output``.
    """
    drafts = state.get("draft_messages", [])
    profile = dict(state.get("profile", {}))
    top_jobs = state.get("top_jobs", [])
    recruiter_map = state.get("recruiter_map", {})

    decision = ""
    note = ""
    while decision not in ("APPROVE", "APPROVED", "REJECT"):
        # Pause and surface the current drafts. The CLI resolves this and
        # resumes the graph with a string or a {"decision": ..., "note": ...}
        # mapping.
        user_input = interrupt(
            {
                "question": "Do you approve these draft messages?",
                "drafts": drafts,
            }
        )

        if isinstance(user_input, dict):
            decision = str(user_input.get("decision", "")).strip().upper()
            note = str(user_input.get("note", "")).strip()
        else:
            decision = str(user_input or "").strip().upper()
            note = ""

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
            # Continue looping to re-present the revised drafts.
            decision = ""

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

    # APPROVE / APPROVED (default): finalise.
    logger.info("approval_node: user approved %d draft(s)", len(drafts))
    return {
        "approval_status": "APPROVED",
        "draft_messages": drafts,
        "final_output": _render_markdown(
            {**state, "draft_messages": drafts, "approval_status": "APPROVED"}
        ),
    }