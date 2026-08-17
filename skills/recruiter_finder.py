"""Recruiter / HR discovery skill.

Maps top-scoring jobs to recruiter or HR contacts. The real implementation
is intended to use Playwright for LinkedIn/company-site automation; for now a
deterministic mock fallback keeps the agent runnable end-to-end.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Deterministic HR contacts keyed by company name. Extend freely when a real
# lookup is implemented.
_MOCK_RECRUITERS: Dict[str, Dict[str, Any]] = {
    "NovaMind": {
        "name": "Jordan Lee",
        "title": "Senior Technical Recruiter",
        "email": "jordan.lee@novamind.example",
        "linkedin": "https://www.linkedin.com/in/jordan-lee-recruiting",
    },
    "CloudPeak": {
        "name": "Priya Shah",
        "title": "Talent Acquisition Partner",
        "email": "priya.shah@cloudpeak.example",
        "linkedin": "https://www.linkedin.com/in/priya-shah-ta",
    },
    "BrightLoop": {
        "name": "Sam Rivera",
        "title": "People Operations Lead",
        "email": "sam.rivera@brightloop.example",
        "linkedin": "https://www.linkedin.com/in/sam-rivera-people",
    },
    "DeepSignal": {
        "name": "Casey Nguyen",
        "title": "Head of Talent",
        "email": "casey.nguyen@deepsignal.example",
        "linkedin": "https://www.linkedin.com/in/casey-nguyen",
    },
    "IronRidge": {
        "name": "Morgan Patel",
        "title": "Recruiting Manager",
        "email": "morgan.patel@ironridge.example",
        "linkedin": "https://www.linkedin.com/in/morgan-patel-recruiting",
    },
}


async def _find_with_playwright(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Discover recruiters via Playwright browser automation.

    This is the integration point for real recruiter discovery. It currently
    defers to the mock fallback.

    Args:
        jobs: List of top job posting dicts.

    Returns:
        A mapping of ``job_id`` to recruiter contact details.
    """
    # TODO(integration): launch Playwright, visit job/company pages, and
    # extract recruiter/HR contact info. For now, return empty to signal
    # the caller to use the mock fallback.
    logger.info("Playwright recruiter discovery not yet implemented.")
    return {}


def _mock_recruiter_map(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build a deterministic recruiter map for the given jobs.

    Args:
        jobs: List of top job posting dicts.

    Returns:
        A mapping of ``job_id`` to recruiter contact details.
    """
    recruiter_map: Dict[str, Any] = {}
    for job in jobs:
        company = str(job.get("company", ""))
        contact = _MOCK_RECRUITERS.get(company)
        if contact is None:
            contact = {
                "name": "Alex Recruiter",
                "title": "Talent Partner",
                "email": f"talent@{company.lower().replace(' ', '')}.example",
                "linkedin": "https://www.linkedin.com/in/example",
            }
        recruiter_map[job["id"]] = contact
    return recruiter_map


async def find_recruiters(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Find recruiter or HR contacts for a list of top jobs.

    Uses a real Playwright integration when available and falls back to
    deterministic mock data otherwise.

    Args:
        jobs: List of top job posting dicts.

    Returns:
        A mapping of ``job_id`` to recruiter contact details.
    """
    if not jobs:
        logger.info("No jobs to find recruiters for.")
        return {}

    live_map = await _find_with_playwright(jobs)
    if live_map:
        return live_map

    logger.info(
        "Using mock recruiter data for %d job(s).", len(jobs)
    )
    return _mock_recruiter_map(jobs)