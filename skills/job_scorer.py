"""Job scoring skill.

Ranks candidate jobs against a candidate profile using the provider-agnostic
LLM from :mod:`core.llm_gateway`. A deterministic keyword-overlap heuristic is
available via :func:`score_jobs_heuristic` for tests and keyless contexts. In
normal operation an LLM is required; a provider failure is logged and
re-raised (never silently downgraded to heuristics, so a surprise cost is
never incurred by switching providers behind the scenes).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.llm_gateway import get_llm

logger = logging.getLogger(__name__)

# FIX #4: Default fallback prompt (embedded)
_DEFAULT_SCORER_PROMPT = """You are a recruiter assistant helping match candidates to jobs.

Score the job posting against the candidate profile on a scale of 0-100.
Consider:
- Required skills match with candidate skills
- Experience level alignment
- Location fit with candidate preferences
- Role seniority match

Return your response as valid JSON with exactly these fields:
{
    "score": <integer between 0 and 100>,
    "rationale": "<string explaining the score>"
}

Only return valid JSON, nothing else."""

_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "scorer_prompt.txt"


def _load_scorer_prompt() -> str:
    """Load the scorer system prompt from disk, with fallback.

    First attempts to load from prompts/scorer_prompt.txt, then falls back
    to embedded default if file is missing or unreadable.

    Returns:
        The prompt text (never empty).
    """
    try:
        text = _PROMPT_PATH.read_text(encoding="utf-8")
        if text.strip():
            logger.info("Loaded scorer prompt from disk: %s", _PROMPT_PATH)
            return text
    except OSError as exc:
        logger.warning(
            "Could not read scorer prompt from %s: %s. Using embedded default.",
            _PROMPT_PATH,
            exc,
        )

    logger.info("Using embedded default scorer prompt (file not found or empty).")
    return _DEFAULT_SCORER_PROMPT


def _llm_score_job(
    profile: Dict[str, Any],
    job: Dict[str, Any],
    llm: Any,
) -> Dict[str, Any]:
    """Score a single job using the configured LLM.

    Args:
        profile: Candidate profile dict.
        job: Job posting dict.
        llm: A LangChain chat model instance.

    Returns:
        A dict with ``score`` and ``rationale`` keys.

    Raises:
        RuntimeError: If the provider call fails, so the caller surfaces the
            error clearly instead of silently downgrading quality.
    """
    prompt = _load_scorer_prompt()
    if not prompt:
        raise RuntimeError(
            "Scorer prompt (prompts/scorer_prompt.txt) is missing or empty; "
            "cannot score jobs with the LLM."
        )

    from langchain_core.messages import HumanMessage, SystemMessage

    payload = json.dumps({"profile": profile, "job": job}, indent=2, default=str)
    messages = [
        SystemMessage(content=prompt),
        HumanMessage(content=payload),
    ]

    try:
        response = llm.invoke(messages)
        content = getattr(response, "content", str(response))
        return _parse_llm_score(content) or {
            "score": 0,
            "rationale": "LLM returned an unparseable score.",
        }
    except Exception as exc:  # noqa: BLE001 - re-raise with context
        logger.exception("LLM scoring failed for job %s: %s", job.get("id"), exc)
        raise RuntimeError(
            f"LLM scoring failed for job {job.get('id')}: {exc}"
        ) from exc


def _parse_llm_score(content: str) -> Optional[Dict[str, Any]]:
    """Parse an LLM score payload from JSON or ``score: N`` text formats.

    Args:
        content: Raw LLM output.

    Returns:
        A dict with ``score`` and ``rationale`` keys, or ``None``.
    """
    text = content.strip()

    # Prefer a JSON object.
    json_match = re.search(r"\{.*\}", text, re.DOTALL)
    if json_match:
        try:
            data = json.loads(json_match.group(0))
            score = data.get("score")
            if score is not None:
                return {
                    "score": _coerce_score(score),
                    "rationale": str(data.get("rationale", "")),
                }
        except json.JSONDecodeError:
            pass

    # Fallback: look for "score: 82" style output.
    score_match = re.search(
        r"\b(?:score|rating)\b[^\d]{0,20}?(\d{1,3})", text, re.IGNORECASE
    )
    if score_match:
        return {
            "score": _coerce_score(score_match.group(1)),
            "rationale": text,
        }

    return None


def _coerce_score(value: Any) -> int:
    """Clamp a raw score into the 0-100 integer range.

    Args:
        value: Raw numeric or string score.

    Returns:
        Integer score between 0 and 100 (inclusive).
    """
    try:
        score = int(float(value))
    except (TypeError, ValueError):
        return 0
    return max(0, min(100, score))


def _heuristic_score(profile: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    """Score a job via keyword-overlap heuristics.

    Args:
        profile: Candidate profile dict.
        job: Job posting dict.

    Returns:
        A dict with ``score`` and ``rationale`` keys.
    """
    candidate_skills = {str(s).strip().lower() for s in profile.get("skills", []) if s}
    required_skills = {
        str(s).strip().lower() for s in job.get("skills_required", []) if s
    }

    if not required_skills:
        score = 50
        rationale = "No explicit skill requirements; assigned a neutral score."
    else:
        matched = candidate_skills & required_skills
        ratio = len(matched) / len(required_skills)
        score = int(round(ratio * 100))
        rationale = (
            f"Matched {len(matched)}/{len(required_skills)} required skills: "
            f"{', '.join(sorted(matched)) if matched else 'none'}."
        )

    return {"score": score, "rationale": rationale}


def score_jobs(
    profile: Dict[str, Any],
    jobs: List[Dict[str, Any]],
    llm: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Score and rank jobs against a candidate profile.

    Each job is annotated with a ``score`` (0-100) and ``rationale`` field.
    When ``llm`` is ``None`` (the default), the provider-agnostic model from
    :func:`core.llm_gateway.get_llm` is used. For the deterministic
    keyword-overlap heuristic without any LLM, use
    :func:`score_jobs_heuristic` instead.

    Results are sorted descending by score.

    Args:
        profile: Candidate profile dict.
        jobs: List of job posting dicts.
        llm: Optional LangChain chat model for LLM-based scoring. ``None``
            (default) auto-builds one via the factory.

    Returns:
        A score-sorted list of job dicts with ``score`` and ``rationale``.
    """
    if llm is None:
        factory_llm = get_llm()
    else:
        factory_llm = llm

    scored: List[Dict[str, Any]] = []
    for job in jobs:
        result = _llm_score_job(profile, job, factory_llm)
        annotated = dict(job)
        annotated["score"] = result["score"]
        annotated["rationale"] = result["rationale"]
        scored.append(annotated)

    scored.sort(key=lambda j: j.get("score", 0), reverse=True)
    logger.info(
        "Scored %d jobs (top score: %d).",
        len(scored),
        scored[0]["score"] if scored else 0,
    )
    return scored


def score_jobs_heuristic(
    profile: Dict[str, Any],
    jobs: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Score and rank jobs using only the deterministic keyword heuristic.

    Kept for tests and for keyless local/non-LLM contexts. In normal agent
    operation :func:`score_jobs` is used and requires an LLM.

    Args:
        profile: Candidate profile dict.
        jobs: List of job posting dicts.

    Returns:
        A score-sorted list of job dicts with ``score`` and ``rationale``.
    """
    scored: List[Dict[str, Any]] = []
    for job in jobs:
        result = _heuristic_score(profile, job)
        annotated = dict(job)
        annotated["score"] = result["score"]
        annotated["rationale"] = result["rationale"]
        scored.append(annotated)

    scored.sort(key=lambda j: j.get("score", 0), reverse=True)
    return scored
