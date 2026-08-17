"""Core package for RemoteRecruiterAI.

Exposes the provider-agnostic LLM gateway so the rest of the codebase has a
single import point:

    from core.llm_gateway import get_llm, diagnose
"""

from core.llm_gateway import (
    PROVIDER_REGISTRY,
    LLMGatewayError,
    clear_cache,
    diagnose,
    discover_available_providers,
    get_llm,
    get_openai_compatible_llm,
)

__all__ = [
    "PROVIDER_REGISTRY",
    "LLMGatewayError",
    "discover_available_providers",
    "get_llm",
    "get_openai_compatible_llm",
    "diagnose",
    "clear_cache",
]
