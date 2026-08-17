"""Job searching skill.

Searches for remote job postings matching a candidate profile. This module
currently returns a hard-coded list of sample remote jobs so the agent can be
tested end-to-end without external network access. The ``search_jobs``
signature is designed so a real scraper (e.g. a LinkedIn jobs scraper) can be
dropped in without changing the callers.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# Deterministic sample remote roles used as the default "search" result.
_SAMPLE_JOBS: List[Dict[str, Any]] = [
    {
        "id": "job-001",
        "title": "Senior AI Engineer",
        "company": "NovaMind",
        "location": "Remote (Global)",
        "url": "https://example.com/jobs/novamind-senior-ai-engineer",
        "description": (
            "Build production LLM agents with LangChain and LangGraph. "
            "Strong Python, prompt engineering, and vector-database experience."
        ),
        "skills_required": ["Python", "LangChain", "LangGraph", "LLM", "AWS"],
        "salary": "$160k - $200k",
    },
    {
        "id": "job-002",
        "title": "Backend Engineer (Python)",
        "company": "CloudPeak",
        "location": "Remote (EU)",
        "url": "https://example.com/jobs/cloudpeak-backend-engineer",
        "description": (
            "Design scalable APIs and data pipelines. Python, PostgreSQL, "
            "Docker, and Kubernetes experience required."
        ),
        "skills_required": ["Python", "PostgreSQL", "Docker", "Kubernetes"],
        "salary": "$120k - $150k",
    },
    {
        "id": "job-003",
        "title": "Full-Stack Engineer",
        "company": "BrightLoop",
        "location": "Remote (US)",
        "url": "https://example.com/jobs/brightloop-fullstack-engineer",
        "description": (
            "Own features end-to-end using TypeScript, React, and Node.js. "
            "Experience with serverless AWS a plus."
        ),
        "skills_required": ["TypeScript", "React", "Node", "AWS"],
        "salary": "$130k - $160k",
    },
    {
        "id": "job-004",
        "title": "Machine Learning Engineer",
        "company": "DeepSignal",
        "location": "Remote (Americas)",
        "url": "https://example.com/jobs/deepsignal-ml-engineer",
        "description": (
            "Train and deploy ML models; familiarity with PyTorch, TensorFlow, "
            "and MLOps tooling required."
        ),
        "skills_required": ["Python", "PyTorch", "TensorFlow", "Machine Learning"],
        "salary": "$150k - $190k",
    },
    {
        "id": "job-005",
        "title": "Platform Engineer",
        "company": "IronRidge",
        "location": "Remote (Worldwide)",
        "url": "https://example.com/jobs/ironridge-platform-engineer",
        "description": (
            "Improve developer platform reliability with Go, Terraform, and "
            "Kubernetes across multi-cloud environments."
        ),
        "skills_required": ["Go", "Terraform", "Kubernetes", "AWS"],
        "salary": "$140k - $175k",
    },
]


def search_jobs(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return remote job postings relevant to a candidate profile.

    This implementation ignores the profile and returns a fixed sample list.
    Replace the body with a real job-board/scraper integration (e.g. a
    LinkedIn jobs scraper) while keeping the same signature.

    Args:
        profile: Structured candidate profile (from ``parse_profile``).

    Returns:
        A list of job posting dicts.
    """
    logger.info(
        "Searching remote jobs for profile '%s' (mock data returned).",
        profile.get("name", "Unknown"),
    )
    # TODO: replace with a real scraper once credentials/Playwright are wired.
    return [_SAMPLE_JOBS[i].copy() for i in range(len(_SAMPLE_JOBS))]
