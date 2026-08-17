"""Skills package for RemoteRecruiterAI.

Each module in this package implements a discrete capability of the agent:
profile parsing, job searching, job scoring, recruiter discovery, and
outreach message drafting. The modules are designed so that the mock
fallbacks used for testing can later be replaced with real integrations
(LinkedIn scraping, Playwright automation, etc.) without changing the
function signatures.
"""

from skills.job_scorer import score_jobs
from skills.job_searcher import search_jobs
from skills.message_drafter import draft_messages
from skills.profile_parser import parse_profile
from skills.recruiter_finder import find_recruiters

__all__ = [
    "parse_profile",
    "search_jobs",
    "score_jobs",
    "find_recruiters",
    "draft_messages",
]
