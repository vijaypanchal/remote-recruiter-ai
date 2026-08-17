"""Shared state schema for the RemoteRecruiterAI LangGraph workflow."""

from typing import Any, Dict, List, TypedDict


class AgentState(TypedDict, total=False):
    """State carried between nodes of the RemoteRecruiterAI graph.

    Attributes:
        user_input: Raw input from the user (LinkedIn URL or CV path).
        profile: Parsed candidate profile as a dict (name, skills, etc.).
        jobs: List of candidate remote job postings as dicts.
        top_jobs: Subset of ``jobs`` scored and ranked highest.
        recruiter_map: Mapping of job/company identifiers to recruiter
            or HR contact details.
        draft_messages: Drafted InMail outreach messages, keyed by job.
        approval_status: User decision from the approval step
            (``"APPROVE"``, ``"EDIT"``, or ``"REJECT"``).
        final_output: Final Markdown summary presented to the user.
    """

    user_input: str
    profile: Dict[str, Any]
    jobs: List[Dict[str, Any]]
    top_jobs: List[Dict[str, Any]]
    recruiter_map: Dict[str, Any]
    draft_messages: List[Dict[str, Any]]
    approval_status: str
    final_output: str
