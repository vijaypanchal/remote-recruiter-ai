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
from skills.job_scorer import score_jobs
from skills.job_searcher import search_jobs
from skills.message_drafter import draft_messages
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

    Raises:
        ValueError: If the profile cannot be parsed.
    """
    user_input = state.get("user_input", "")
    logger.info("parse_node: parsing input '%s'", user_input[:60])

    # FIX #6: Add error handling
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
        raise RuntimeError(f"Failed to parse profile from {user_input}: {exc}") from exc

    logger.info(
        "parse_node: successfully parsed profile for %s",
        profile.get("name", "Unknown"),
    )
    return {"profile": profile}


async def search_node(state: AgentState) -> Dict[str, Any]:
    """Search for remote job postings matching the parsed profile.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the discovered ``jobs``.

    Raises:
        RuntimeError: If job search fails.
    """
    profile = state.get("profile", {})
    logger.info("search_node: searching jobs for %s", profile.get("name", "unknown"))

    # FIX #6: Add error handling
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


async def score_node(state: AgentState) -> Dict[str, Any]:
    """Score and rank the discovered jobs against the candidate profile.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the sorted ``top_jobs`` and the full
        annotated ``jobs`` list.

    Raises:
        RuntimeError: If LLM scoring fails.
    """
    profile = state.get("profile", {})
    jobs = state.get("jobs", [])

    logger.info("score_node: scoring %d jobs", len(jobs))

    # FIX #5: Add explicit handling for empty jobs list
    if not jobs:
        logger.warning(
            "score_node: search returned 0 jobs. "
            "Pipeline will produce no results. This may indicate: "
            "(1) Profile had no matching skills, (2) Job board is empty, "
            "or (3) Search integration failed. Check logs above."
        )
        return {"jobs": [], "top_jobs": []}

    # Deterministic scoring: low temperature, small/fast model.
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

    # FIX #5: Warning if no top jobs after scoring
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


async def find_recruiter_node(state: AgentState) -> Dict[str, Any]:
    """Find recruiter or HR contacts for the top-scored jobs.

    Args:
        state: Current agent state.

    Returns:
        Partial state update containing the ``recruiter_map``.

    Raises:
        RuntimeError: If recruiter lookup fails.
    """
    top_jobs = state.get("top_jobs", [])
    logger.info("find_recruiter_node: finding contacts for %d top jobs", len(top_jobs))

    # FIX #6: Add error handling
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
        profile,
        top_jobs,
        recruiter_map,
        llm=get_llm(temperature=0.7, model_size="large"),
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

    # FIX #2: Clearer approval node logic - use explicit while True with early returns
    while True:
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

        # FIX #2: Normalize and validate decision
        if decision not in ("APPROVE", "EDIT", "REJECT"):
            logger.warning(
                "approval_node: invalid decision '%s'; defaulting to APPROVE.",
                decision,
            )
            decision = "APPROVE"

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
            continue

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
