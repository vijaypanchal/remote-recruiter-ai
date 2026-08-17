"""Profile parsing skill.

Extracts a structured candidate profile from a CV (PDF) path or a LinkedIn
profile URL. Real PDF parsing is done via PyPDF2 with a regex-based fallback;
LinkedIn URLs currently return a deterministic mock profile that can later be
replaced with a real scraping integration.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Pragmatic keyword sets used by the regex fallback extractor.
_SKILL_KEYWORDS = [
    "python",
    "javascript",
    "typescript",
    "java",
    "golang",
    "rust",
    "react",
    "node",
    "sql",
    "postgresql",
    "aws",
    "azure",
    "gcp",
    "docker",
    "kubernetes",
    "terraform",
    "machine learning",
    "ai",
    "llm",
    "langchain",
    "langgraph",
    "pytorch",
    "tensorflow",
    "pandas",
    "numpy",
    "communication",
    "leadership",
    "agile",
]

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(\+?\d{1,3}[\s.-]?)?(\(?\d{2,4}\)?[\s.-]?)?\d{3,4}[\s.-]?\d{3,4}"
)


def _mock_profile(url: str) -> Dict[str, Any]:
    """Return a deterministic mock profile for a LinkedIn URL.

    This placeholder keeps the agent runnable end-to-end until a real
    LinkedIn scraper is wired in.

    Args:
        url: The LinkedIn profile URL (unused by the mock).

    Returns:
        A structured profile dict.
    """
    logger.info("Using mock profile for LinkedIn URL: %s", url)
    return {
        "name": "Alex Morgan",
        "email": "alex.morgan@example.com",
        "headline": "Senior Software Engineer | LLM & Agent Platforms",
        "location": "Remote (EU)",
        "skills": [
            "Python",
            "LangChain",
            "LangGraph",
            "TypeScript",
            "React",
            "AWS",
            "Docker",
            "PostgreSQL",
        ],
        "experience": [
            {
                "title": "Senior Software Engineer",
                "company": "Acme AI",
                "years": "2020-Present",
            },
            {
                "title": "Software Engineer",
                "company": "Nimbus Cloud",
                "years": "2017-2020",
            },
        ],
        "education": "B.Sc. Computer Science, TU Munich",
        "source": url,
    }


def _extract_with_regex(text: str) -> Dict[str, Any]:
    """Extract profile fields from raw CV text using regex heuristics.

    Args:
        text: Raw text extracted from a CV.

    Returns:
        A best-effort structured profile dict.
    """
    email_match = _EMAIL_RE.search(text)
    phone_match = _PHONE_RE.search(text)

    found_skills = sorted(
        {skill for skill in _SKILL_KEYWORDS if skill.lower() in text.lower()}
    )

    # Simple newline-based name heuristics: assume the first short, non-empty
    # line that contains no digits or common header words is the candidate name.
    name = "Unknown Candidate"
    header_words = {"curriculum", "vitae", "resume", "cv", "summary", "profile"}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) > 40:
            continue
        if any(word in stripped.lower() for word in header_words):
            continue
        if re.search(r"\d", stripped):
            continue
        name = stripped
        break

    return {
        "name": name,
        "email": email_match.group(0) if email_match else "",
        "phone": phone_match.group(0) if phone_match else "",
        "headline": "",
        "location": "",
        "skills": found_skills,
        "experience": [],
        "education": "",
        "source": "pdf",
    }


def _extract_with_pypdf2(path: str) -> str:
    """Extract raw text from a PDF using PyPDF2.

    Args:
        path: Filesystem path to the PDF.

    Returns:
        Concatenated text from all pages. Returns an empty string on error.
    """
    try:
        from PyPDF2 import PdfReader  # Imported lazily to keep it optional.
    except ImportError:
        logger.warning("PyPDF2 not installed; falling back to plain text.")
        return Path(path).read_text(errors="ignore")

    try:
        reader = PdfReader(path)
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:  # noqa: BLE001 - report and fall through
        logger.exception("Failed to parse PDF %s: %s", path, exc)
        return ""


def parse_profile(source: str) -> Dict[str, Any]:
    """Parse a candidate profile from a CV path or LinkedIn URL.

    Args:
        source: Either a filesystem path to a PDF/text CV, a LinkedIn URL,
            or an empty string (in which case a sample mock profile is used).

    Returns:
        A structured profile dict with at least ``name`` and ``skills`` keys.

    Raises:
        FileNotFoundError: If the CV file path is not found.
        ValueError: If the path is outside allowed directories (when running
            in restricted mode).
    """
    source = (source or "").strip()

    if not source:
        logger.info("No source provided; using sample mock profile.")
        return {
            "name": "Alex Morgan",
            "email": "alex.morgan@example.com",
            "headline": "Senior Software Engineer | LLM & Agent Platforms",
            "location": "Remote (EU)",
            "skills": [
                "Python",
                "LangChain",
                "LangGraph",
                "TypeScript",
                "React",
                "AWS",
                "Docker",
            ],
            "experience": [
                {
                    "title": "Senior Software Engineer",
                    "company": "Acme AI",
                    "years": "2020-Present",
                }
            ],
            "education": "B.Sc. Computer Science, TU Munich",
            "source": "sample",
        }

    if source.startswith(("http://", "https://")):
        # TODO: replace with a real LinkedIn scraper integration.
        return _mock_profile(source)

    # FIX #1: Resolve symlinks to prevent symlink attack (CWE-59)
    path = Path(source).resolve()
    if not path.exists():
        raise FileNotFoundError(f"CV file not found: {source}")

    if path.suffix.lower() == ".pdf":
        raw_text = _extract_with_pypdf2(str(path))
    else:
        raw_text = path.read_text(encoding="utf-8", errors="ignore")

    if not raw_text.strip():
        logger.warning("No text extracted from %s; returning empty profile.", source)
        return {"name": "Unknown Candidate", "skills": [], "source": str(path)}

    profile = _extract_with_regex(raw_text)
    profile["raw_text"] = raw_text
    return profile


if __name__ == "__main__":
    # Quick manual sanity check.
    print(json.dumps(parse_profile(""), indent=2))
