"""Outreach message drafting skill.

Generates professional InMail messages for each top-scoring job, addressed to
the matched recruiter and personalised for the candidate profile. The LLM comes
from the provider-agnostic :mod:`core.llm_gateway`, selected by the API keys present
in ``.env``. A deterministic template fallback is available via
:func:`draft_messages_template` for tests and keyless contexts; in normal agent
operation an LLM is required and a provider failure is logged and re-raised
(never silently downgraded).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.llm_gateway import get_llm

logger = logging.getLogger(__name__)

# FIX #4: Default fallback prompt (embedded)
_DEFAULT_DRAFTER_PROMPT = """You are a professional recruiter writing personalized outreach.

Compose a concise, warm InMail message to the recruiter for this job opportunity.
- Address the recruiter by name
- Reference the specific role and company
- Highlight 2-3 matching skills from the candidate's background
- Express genuine interest
- Keep it under 150 words
- Professional but personable tone

Return only the message text, nothing else."""

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "drafter_prompt.txt"


def _load_drafter_prompt() -> str:
    """Load the drafter prompt template from disk, with fallback.

    First attempts to load from prompts/drafter_prompt.txt, then falls back
    to embedded default if file is missing or unreadable.

    Returns:
        The prompt template text (never empty).
    """
    try:
        text = _PROMPT_PATH.read_text(encoding="utf-8")
        if text.strip():
            logger.info("Loaded drafter prompt from disk: %s", _PROMPT_PATH)
            return text
    except OSError as exc:
        logger.warning(
            "Could not read drafter prompt from %s: %s. Using embedded default.",
            _PROMPT_PATH,
            exc,
        )

    logger.info("Using embedded default drafter prompt (file not found or empty).")
    return _DEFAULT_DRAFTER_PROMPT


def _draft_with_llm(
    profile: Dict[str, Any],
    jobs: List[Dict[str, Any]],
    recruiter_map: Dict[str, Any],
    llm: Any,
) -> List[Dict[str, Any]]:
    """Draft messages via the configured LLM.

    Args:
        profile: Candidate profile dict.
        jobs: Top job posting dicts.
        recruiter_map: Mapping of ``job_id`` to recruiter details.
        llm: LangChain chat model instance.

    Returns:
        A list of message dicts, each with ``job_id``, ``recruiter`` and
        ``message`` keys.

    Raises:
        RuntimeError: If the prompt is missing or the provider call fails, so
            the caller surfaces the error instead of silently downgrading.
    """
    prompt_text = _load_drafter_prompt()
    if not prompt_text:
        raise RuntimeError(
            "Drafter prompt (prompts/drafter_prompt.txt) is missing or empty; "
            "cannot draft messages with the LLM."
        )

    from langchain_core.messages import HumanMessage, SystemMessage

    results: List[Dict[str, Any]] = []
    for job in jobs:
        recruiter = recruiter_map.get(job.get("id"), {})
        context = json.dumps(
            {"profile": profile, "job": job, "recruiter": recruiter},
            indent=2,
            default=str,
        )

        messages = [
            SystemMessage(content=prompt_text),
            HumanMessage(content=context),
        ]

        try:
            response = llm.invoke(messages)
            body = getattr(response, "content", str(response))
        except Exception as exc:  # noqa: BLE001 - re-raise with context
            logger.exception("LLM drafting failed for job %s: %s", job.get("id"), exc)
            raise RuntimeError(
                f"LLM drafting failed for job {job.get('id')}: {exc}"
            ) from exc

        results.append(
            {
                "job_id": job.get("id"),
                "job_title": job.get("title"),
                "company": job.get("company"),
                "recruiter": recruiter,
                "message": body.strip(),
            }
        )

    return results


def _draft_with_template(
    profile: Dict[str, Any],
    jobs: List[Dict[str, Any]],
    recruiter_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Draft messages using a deterministic template (no LLM needed).

    Args:
        profile: Candidate profile dict.
        jobs: Top job posting dicts.
        recruiter_map: Mapping of ``job_id`` to recruiter details.

    Returns:
        A list of message dicts, each with ``job_id``, ``recruiter`` and
        ``message`` keys.
    """
    name = profile.get("name") or "there"
    headline = profile.get("headline") or "a professional in this field"
    top_skills = ", ".join(profile.get("skills", [])[:4]) or "relevant skills"

    results: List[Dict[str, Any]] = []
    for job in jobs:
        recruiter = recruiter_map.get(job.get("id"), {})
        recruiter_name = recruiter.get("name") or "Hiring Team"
        company = job.get("company") or "your company"
        title = job.get("title") or "the open role"

        body = (
            f"Hi {recruiter_name},\n\n"
            f"I'm {name}, {headline}. I came across the {title} role at "
            f"{company} and would love to connect. My background in "
            f"{top_skills} aligns closely with the position, and I'm excited "
            f"about the opportunity to contribute to your team.\n\n"
            f"I'd welcome the chance to discuss how my experience can add "
            f"value. Looking forward to hearing from you.\n\n"
            f"Best regards,\n{name}"
        )

        results.append(
            {
                "job_id": job.get("id"),
                "job_title": title,
                "company": company,
                "recruiter": recruiter,
                "message": body,
            }
        )

    return results


def draft_messages(
    profile: Dict[str, Any],
    top_jobs: List[Dict[str, Any]],
    recruiter_map: Dict[str, Any],
    llm: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Draft outreach messages for each top job.

    When ``llm`` is ``None`` (the default), the provider-agnostic model from
    :func:`core.llm_gateway.get_llm` is used with the creative temperature
    (0.7).
    For the deterministic template fallback (no LLM), use
    :func:`draft_messages_template` instead.

    Args:
        profile: Candidate profile dict.
        top_jobs: Top job posting dicts.
        recruiter_map: Mapping of ``job_id`` to recruiter details.
        llm: Optional LangChain chat model for LLM-based drafting. ``None``
            (default) auto-builds one via the factory.

    Returns:
        A list of message dicts, each with ``job_id``, ``recruiter`` and
        ``message`` keys.
    """
    if not top_jobs:
        logger.info("No top jobs to draft messages for.")
        return []

    factory_llm = llm if llm is not None else get_llm(temperature=0.7)
    drafts = _draft_with_llm(profile, top_jobs, recruiter_map, factory_llm)
    logger.info("Drafted %d messages with LLM.", len(drafts))
    return drafts


def draft_messages_template(
    profile: Dict[str, Any],
    top_jobs: List[Dict[str, Any]],
    recruiter_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Draft messages using the deterministic template (no LLM required).

    Kept for tests and keyless local/non-LLM contexts. In normal agent
    operation :func:`draft_messages` is used and requires an LLM.

    Args:
        profile: Candidate profile dict.
        top_jobs: Top job posting dicts.
        recruiter_map: Mapping of ``job_id`` to recruiter details.

    Returns:
        A list of message dicts, each with ``job_id``, ``recruiter`` and
        ``message`` keys.
    """
    if not top_jobs:
        logger.info("No top jobs to draft messages for.")
        return []

    return _draft_with_template(profile, top_jobs, recruiter_map)
