"""Provider-agnostic LLM gateway for RemoteRecruiterAI.

This module replaces hard-coded provider wiring with a single, registry-driven
interface. It:

* scans ``.env`` for every supported provider's credentials,
* verifies the required LangChain provider package is installed,
* probes local services (Ollama) for reachability,
* selects the best available model via an explicit override or a strict
  priority order, and
* returns a cached (singleton) :class:`~langchain_core.language_models.BaseChatModel`.

Users only add an API key (or run Ollama / any OpenAI-compatible endpoint) —
no source-code changes are required.

Selection priority (auto-detection):
``openrouter`` -> ``litellm`` -> ``openai`` -> ``anthropic`` -> ``google`` ->
``groq`` -> ``mistral`` -> ``deepseek`` -> ``cohere`` -> ``bedrock`` ->
``azure`` -> ``ollama`` -> ``openai_compatible`` -> (remaining registry order).

Instances are cached keyed by ``(provider, model, temperature)``, so repeated
calls do not re-initialise the model.
"""

from __future__ import annotations

import importlib
import logging
import os
import time
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from langchain_core.language_models import BaseChatModel

from core.log_redaction import install_log_redaction

# Make ``.env`` values available before any provider detection runs.
load_dotenv()

# Defense-in-depth: mask credential-shaped tokens in every log record so a
# secret can never reach disk/console even if a future code path
# accidentally interpolates one into a log message.
install_log_redaction()

logger = logging.getLogger(__name__)

__all__ = [
    "PROVIDER_REGISTRY",
    "LLMGatewayError",
    "discover_available_providers",
    "get_llm",
    "get_openai_compatible_llm",
    "diagnose",
    "clear_cache",
]

DEFAULT_TEMPERATURE = 0.3
MODEL_SIZES = ("large", "small", "reasoning", "fast")

# Auto-detection priority order (first available wins). Routers unlock the
# widest model range, so a single OpenRouter/LiteLLM key outranks a direct key.
_PRIORITY = [
    "openrouter",
    "litellm",
    "openai",
    "anthropic",
    "google",
    "groq",
    "mistral",
    "deepseek",
    "cohere",
    "bedrock",
    "azure",
    "ollama",
    "openai_compatible",
]

# Per-provider model-name override environment variables. A global ``MODEL_NAME``
# env var is also honoured for every provider.
_MODEL_ENV_OVERRIDES = {
    "openai": "OPENAI_MODEL",
    "anthropic": "ANTHROPIC_MODEL",
    "google": "GOOGLE_MODEL",
    "groq": "GROQ_MODEL",
    "mistral": "MISTRAL_MODEL",
    "deepseek": "DEEPSEEK_MODEL",
    "cohere": "COHERE_MODEL",
    "bedrock": "BEDROCK_MODEL_ID",
    "azure": "AZURE_OPENAI_DEPLOYMENT",
    "ollama": "OLLAMA_MODEL",
    "openrouter": "OPENROUTER_MODEL",
    "litellm": "LITELLM_MODEL",
    "openai_compatible": "OPENAI_COMPATIBLE_MODEL",
}

# Recognised placeholder tokens shipped in ``.env.example``. Any value
# containing ``...`` or a leading ``your_``/``changeme`` is treated as unset.
_PLACEHOLDER_WORDS = {
    "sk-...",
    "sk-ant-...",
    "...",
    "your_key_here",
    "changeme",
    "change_me",
    "replace_me",
}


class LLMGatewayError(RuntimeError):
    """Raised when no LLM provider is available or selection fails."""


def _env(name: str) -> str:
    """Read a stripped environment variable (empty string when unset)."""
    return os.getenv(name, "").strip()


def _is_placeholder(value: str) -> bool:
    """Return ``True`` when ``value`` looks like an unfilled placeholder."""
    v = (value or "").strip()
    if not v:
        return True
    low = v.lower()
    if "..." in v:
        return True
    if low in _PLACEHOLDER_WORDS:
        return True
    if low.startswith(("your_", "changeme", "replace_me", "dummy_placeholder")):
        return True
    return False


def _importable(module: str) -> bool:
    """Return ``True`` when ``module`` can be imported."""
    try:
        importlib.import_module(module)
        return True
    except ImportError:
        return False


def _resolve_temperature(temperature: Optional[float]) -> float:
    """Resolve the effective temperature from the argument or ``LLM_TEMPERATURE``."""
    if temperature is not None:
        return float(temperature)

    raw = _env("LLM_TEMPERATURE")
    if not raw:
        return DEFAULT_TEMPERATURE

    try:
        return float(raw)
    except ValueError:
        logger.warning(
            "Invalid LLM_TEMPERATURE '%s'; using %.1f.",
            raw,
            DEFAULT_TEMPERATURE,
        )
        return DEFAULT_TEMPERATURE


def _model_size(size: Optional[str]) -> str:
    """Normalise ``LLM_MODEL_SIZE`` to one of ``large|small|reasoning|fast``."""
    resolved = size or _env("LLM_MODEL_SIZE") or "large"
    resolved = resolved.lower()
    if resolved not in MODEL_SIZES:
        logger.warning(
            "Invalid LLM_MODEL_SIZE '%s'; falling back to 'large'.", resolved
        )
        return "large"
    return resolved


def _resolve_model(provider: str, size: str) -> str:
    """Resolve the model name for a provider, honouring explicit overrides."""
    override = _env(_MODEL_ENV_OVERRIDES.get(provider, "")) or _env("MODEL_NAME")
    if override:
        return override

    config = PROVIDER_REGISTRY[provider]
    return config["models"].get(size) or config["default_model"]


def _primary_credential(provider: str) -> str:
    """Return the first non-placeholder credential value for ``provider``."""
    keys = PROVIDER_REGISTRY[provider].get("env_keys") or []
    for key in keys:
        value = _env(key)
        if not _is_placeholder(value):
            return value
    return ""


def _first_available_key() -> str:
    """Return the first usable provider key in the environment (for LiteLLM)."""
    for name, config in PROVIDER_REGISTRY.items():
        if name == "litellm":
            continue
        keys = config.get("env_keys") or []
        for key in keys:
            value = _env(key)
            if not _is_placeholder(value):
                return value
    return ""


# ---------------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------------

# Direct providers with full model-tier definitions.
PROVIDER_REGISTRY: Dict[str, Dict[str, Any]] = {
    "openai": {
        "class": "ChatOpenAI",
        "package": "langchain_openai",
        "env_keys": ["OPENAI_API_KEY"],
        "env_key": "OPENAI_API_KEY",
        "default_model": "gpt-4o",
        "models": {
            "large": "gpt-4o",
            "small": "gpt-4o-mini",
            "reasoning": "o1-preview",
            "fast": "gpt-4o-mini",
        },
        "is_router": False,
    },
    "anthropic": {
        "class": "ChatAnthropic",
        "package": "langchain_anthropic",
        "env_keys": ["ANTHROPIC_API_KEY"],
        "env_key": "ANTHROPIC_API_KEY",
        "default_model": "claude-3-5-sonnet-20241022",
        "models": {
            "large": "claude-3-5-sonnet-20241022",
            "small": "claude-3-haiku-20240307",
            "reasoning": "claude-3-opus-20240229",
            "fast": "claude-3-haiku-20240307",
        },
        "is_router": False,
    },
    "google": {
        "class": "ChatGoogleGenerativeAI",
        "package": "langchain_google_genai",
        "env_keys": ["GOOGLE_API_KEY"],
        "env_key": "GOOGLE_API_KEY",
        "default_model": "gemini-1.5-pro",
        "models": {
            "large": "gemini-1.5-pro",
            "small": "gemini-1.5-flash",
            "reasoning": "gemini-1.5-pro",
            "fast": "gemini-1.5-flash",
        },
        "is_router": False,
    },
    "groq": {
        "class": "ChatGroq",
        "package": "langchain_groq",
        "env_keys": ["GROQ_API_KEY"],
        "env_key": "GROQ_API_KEY",
        "default_model": "llama3-70b-8192",
        "models": {
            "large": "llama3-70b-8192",
            "small": "llama3-8b-8192",
            "reasoning": "llama3-70b-8192",
            "fast": "llama3-8b-8192",
        },
        "is_router": False,
    },
    "mistral": {
        "class": "ChatMistralAI",
        "package": "langchain_mistralai",
        "env_keys": ["MISTRAL_API_KEY"],
        "env_key": "MISTRAL_API_KEY",
        "default_model": "mistral-large-latest",
        "models": {
            "large": "mistral-large-latest",
            "small": "mistral-small-latest",
            "reasoning": "mistral-large-latest",
            "fast": "mistral-small-latest",
        },
        "is_router": False,
    },
    "deepseek": {
        "class": "ChatDeepSeek",
        "package": "langchain_deepseek",
        "env_keys": ["DEEPSEEK_API_KEY"],
        "env_key": "DEEPSEEK_API_KEY",
        "default_model": "deepseek-chat",
        "models": {
            "large": "deepseek-chat",
            "small": "deepseek-chat",
            "reasoning": "deepseek-reasoner",
            "fast": "deepseek-chat",
        },
        "is_router": False,
    },
    "cohere": {
        "class": "ChatCohere",
        "package": "langchain_cohere",
        "env_keys": ["COHERE_API_KEY"],
        "env_key": "COHERE_API_KEY",
        "default_model": "command-r-plus",
        "models": {
            "large": "command-r-plus",
            "small": "command-r",
            "reasoning": "command-r-plus",
            "fast": "command-r",
        },
        "is_router": False,
    },
    "bedrock": {
        "class": "ChatBedrock",
        "package": "langchain_aws",
        "env_keys": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        "env_key": "AWS_ACCESS_KEY_ID",
        "default_model": "anthropic.claude-3-sonnet-20240229-v1:0",
        "models": {
            "large": "anthropic.claude-3-sonnet-20240229-v1:0",
            "small": "anthropic.claude-3-haiku-20240307-v1:0",
            "reasoning": "anthropic.claude-3-opus-20240229-v1:0",
            "fast": "anthropic.claude-3-haiku-20240307-v1:0",
        },
        "is_router": False,
    },
    "nova": {
        "class": "ChatNova",
        "package": "langchain_aws",
        "env_keys": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        "env_key": "AWS_ACCESS_KEY_ID",
        "default_model": "amazon.nova-lite-v1:0",
        "models": {
            "large": "amazon.nova-pro-v1:0",
            "small": "amazon.nova-lite-v1:0",
            "reasoning": "amazon.nova-pro-v1:0",
            "fast": "amazon.nova-micro-v1:0",
        },
        "is_router": False,
    },
    "azure": {
        "class": "AzureChatOpenAI",
        "package": "langchain_openai",
        "env_keys": [
            "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_ENDPOINT",
            "AZURE_OPENAI_DEPLOYMENT",
        ],
        "env_key": "AZURE_OPENAI_API_KEY",
        "default_model": "gpt-4",
        "models": {
            "large": "gpt-4",
            "small": "gpt-35-turbo",
            "reasoning": "gpt-4",
            "fast": "gpt-35-turbo",
        },
        "is_router": False,
    },
    "ollama": {
        "class": "ChatOllama",
        "package": "langchain_ollama",
        "env_keys": [],
        "env_key": None,
        "default_model": "llama3.2:latest",
        "models": {
            "large": "llama3.2:latest",
            "small": "phi3:latest",
            "reasoning": "llama3.2:latest",
            "fast": "phi3:mini",
        },
        "is_router": False,
    },
    "openrouter": {
        "class": "ChatOpenRouter",
        "package": "langchain_openrouter",
        "env_keys": ["OPENROUTER_API_KEY"],
        "env_key": "OPENROUTER_API_KEY",
        "default_model": "openai/gpt-4o",
        "models": {
            "large": "anthropic/claude-3.5-sonnet",
            "small": "openai/gpt-4o-mini",
            "reasoning": "deepseek/deepseek-r1",
            "fast": "google/gemini-2.0-flash-exp",
        },
        "is_router": True,
        "base_url": "https://openrouter.ai/api/v1",
    },
    "litellm": {
        "class": "ChatLiteLLMRouter",
        "package": "langchain_litellm",
        "env_keys": [],
        "env_key": None,
        "default_model": "gpt-4o",
        "models": {
            "large": "gpt-4o",
            "small": "gpt-4o-mini",
            "reasoning": "claude-3-opus-20240229",
            "fast": "gemini-2.0-flash-exp",
        },
        "is_router": True,
    },
    "openai_compatible": {
        "class": "ChatOpenAI",
        "package": "langchain_openai",
        "env_keys": ["OPENAI_COMPATIBLE_BASE_URL"],
        "env_key": "OPENAI_COMPATIBLE_BASE_URL",
        "default_model": "gpt-4o",
        "models": {
            "large": "gpt-4o",
            "small": "gpt-4o-mini",
            "reasoning": "gpt-4o",
            "fast": "gpt-4o-mini",
        },
        "is_router": False,
    },
}

# Long-tail providers. Best-effort defaults: their tier models are all set to a
# single sensible default, and users can override via ``MODEL_NAME`` or the
# provider-specific ``<PROVIDER>_MODEL``/``<PROVIDER>_API_KEY`` convention.
_LONG_TAIL: Dict[str, Dict[str, Any]] = {
    "abso": {
        "class": "ChatAbso",
        "package": "langchain_abso",
        "env_keys": ["ABSO_API_KEY"],
        "default_model": "abso-chat",
    },
    "ai21": {
        "class": "ChatAI21",
        "package": "langchain_ai21",
        "env_keys": ["AI21_API_KEY"],
        "default_model": "jamba-1.5-large",
    },
    "baseten": {
        "class": "ChatBaseten",
        "package": "langchain_baseten",
        "env_keys": ["BASETEN_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-70B-Instruct",
    },
    "cerebras": {
        "class": "ChatCerebras",
        "package": "langchain_cerebras",
        "env_keys": ["CEREBRAS_API_KEY"],
        "default_model": "llama3.1-8b",
    },
    "cloudflare": {
        "class": "ChatCloudflare",
        "package": "langchain_cloudflare",
        "env_keys": ["CLOUDFLARE_API_TOKEN"],
        "default_model": "@cf/meta/llama-3.1-8b-instruct",
    },
    "contextual": {
        "class": "ChatContextual",
        "package": "langchain_contextual",
        "env_keys": ["CONTEXTUAL_API_KEY"],
        "default_model": "contextual-1",
    },
    "crusoe": {
        "class": "ChatCrusoe",
        "package": "langchain_crusoe",
        "env_keys": ["CRUSOE_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-70B-Instruct",
    },
    "databricks": {
        "class": "ChatDatabricks",
        "package": "langchain_databricks",
        "env_keys": ["DATABRICKS_TOKEN"],
        "default_model": "databricks-dbrx-instruct",
    },
    "featherless": {
        "class": "ChatFeatherless",
        "package": "langchain_featherless",
        "env_keys": ["FEATHERLESS_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
    },
    "fireworks": {
        "class": "ChatFireworks",
        "package": "langchain_fireworks",
        "env_keys": ["FIREWORKS_API_KEY"],
        "default_model": "accounts/fireworks/models/llama-v3p1-70b-instruct",
    },
    "vertex": {
        "class": "ChatVertexAI",
        "package": "langchain_google_vertexai",
        "env_keys": ["GOOGLE_APPLICATION_CREDENTIALS"],
        "default_model": "gemini-1.5-pro",
    },
    "gradient": {
        "class": "ChatGradient",
        "package": "langchain_gradient",
        "env_keys": ["GRADIENT_ACCESS_TOKEN"],
        "default_model": "gradient-chat",
    },
    "greennode": {
        "class": "ChatGreenNode",
        "package": "langchain_greennode",
        "env_keys": ["GREENNODE_API_KEY"],
        "default_model": "GreenNode",
    },
    "huggingface": {
        "class": "ChatHuggingFace",
        "package": "langchain_huggingface",
        "env_keys": ["HUGGINGFACEHUB_API_TOKEN"],
        "default_model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
    },
    "ibm": {
        "class": "ChatWatsonx",
        "package": "langchain_ibm",
        "env_keys": ["WATSONX_API_KEY"],
        "default_model": "ibm/granite-13b-chat-v2",
    },
    "kinetica": {
        "class": "ChatKinetica",
        "package": "langchain_kinetica",
        "env_keys": ["KINETICA_API_KEY"],
        "default_model": "kinetica-chat",
    },
    "modelscope": {
        "class": "ChatModelScope",
        "package": "langchain_modelscope",
        "env_keys": ["MODELSCOPE_API_KEY"],
        "default_model": "qwen/qwen2.5-72b-instruct",
    },
    "naver": {
        "class": "ChatNaver",
        "package": "langchain_naver",
        "env_keys": ["NAVER_API_KEY"],
        "default_model": "hyperclovax",
    },
    "nebius": {
        "class": "ChatNebius",
        "package": "langchain_nebius",
        "env_keys": ["NEBIUS_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-70B-Instruct",
    },
    "netmind": {
        "class": "ChatNetmind",
        "package": "langchain_netmind",
        "env_keys": ["NETMIND_API_KEY"],
        "default_model": "netmind-chat",
    },
    "nvidia": {
        "class": "ChatNVIDIA",
        "package": "langchain_nvidia",
        "env_keys": ["NVIDIA_API_KEY"],
        "default_model": "meta/llama-3.1-70b-instruct",
    },
    "oci": {
        "class": "ChatOCIGenAI",
        "package": "langchain_oci",
        "env_keys": ["OCI_CONFIG_FILE"],
        "default_model": "cohere.command-r-plus",
    },
    "parallel": {
        "class": "ChatParallel",
        "package": "langchain_parallel",
        "env_keys": ["PARALLEL_API_KEY"],
        "default_model": "parallel-chat",
    },
    "pipeshift": {
        "class": "ChatPipeshift",
        "package": "langchain_pipeshift",
        "env_keys": ["PIPESHIFT_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
    },
    "predictionguard": {
        "class": "ChatPredictionGuard",
        "package": "langchain_predictionguard",
        "env_keys": ["PREDICTIONGUARD_API_KEY"],
        "default_model": "PredictionGuard",
    },
    "qwen": {
        "class": "ChatQwen",
        "package": "langchain_qwen",
        "env_keys": ["DASHSCOPE_API_KEY"],
        "default_model": "qwen-plus",
    },
    "runpod": {
        "class": "ChatRunPod",
        "package": "langchain_runpod",
        "env_keys": ["RUNPOD_API_KEY"],
        "default_model": "runpod-vllm",
    },
    "sambanova": {
        "class": "ChatSambaNova",
        "package": "langchain_sambanova",
        "env_keys": ["SAMBANOVA_API_KEY"],
        "default_model": "Meta-Llama-3.1-70B-Instruct",
    },
    "seekrflow": {
        "class": "ChatSeekrFlow",
        "package": "langchain_seekrflow",
        "env_keys": ["SEEKRFLOW_API_KEY"],
        "default_model": "seekr-chat",
    },
    "together": {
        "class": "ChatTogether",
        "package": "langchain_together",
        "env_keys": ["TOGETHER_API_KEY"],
        "default_model": "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
    },
    "upstage": {
        "class": "ChatUpstage",
        "package": "langchain_upstage",
        "env_keys": ["UPSTAGE_API_KEY"],
        "default_model": "solar-pro",
    },
    "vllm": {
        "class": "ChatVLLM",
        "package": "langchain_vllm",
        "env_keys": ["VLLM_BASE_URL"],
        "default_model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
    },
    "writer": {
        "class": "ChatWriter",
        "package": "langchain_writer",
        "env_keys": ["WRITER_API_KEY"],
        "default_model": "palmyra-x-004",
    },
    "xai": {
        "class": "ChatXAI",
        "package": "langchain_xai",
        "env_keys": ["XAI_API_KEY"],
        "default_model": "grok-beta",
    },
    "xinference": {
        "class": "ChatXinference",
        "package": "langchain_xinference",
        "env_keys": ["XINFERENCE_BASE_URL"],
        "default_model": "qwen2.5-instruct",
    },
}

# Expand the long-tail entries into the full registry schema.
for _name, _cfg in _LONG_TAIL.items():
    _model = _cfg["default_model"]
    PROVIDER_REGISTRY[_name] = {
        "class": _cfg["class"],
        "package": _cfg["package"],
        "env_keys": _cfg["env_keys"],
        "env_key": _cfg["env_keys"][0] if _cfg["env_keys"] else None,
        "default_model": _model,
        "models": {
            "large": _model,
            "small": _model,
            "reasoning": _model,
            "fast": _model,
        },
        "is_router": False,
    }

# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

_discovery_cache: Dict[str, Any] = {"ts": 0.0, "data": None}
_DISCOVERY_TTL = 5.0


def _has_credentials(provider: str) -> bool:
    """Return ``True`` when every required credential for ``provider`` is set."""
    config = PROVIDER_REGISTRY[provider]
    keys = config.get("env_keys") or []

    if not keys:
        if provider == "litellm":
            return bool(
                _env("LITELLM_API_KEY")
                or _env("LITELLM_BASE_URL")
                or _first_available_key()
            )
        # Ollama and similar keyless services: deemed present if reachable
        # (the connectivity probe runs separately during discovery).
        return True

    return all(not _is_placeholder(_env(key)) for key in keys)


def _package_available(provider: str) -> bool:
    """Return ``True`` when the provider's backing package is importable."""
    package = PROVIDER_REGISTRY[provider]["package"]
    if _importable(package):
        return True

    # Routers can transparently fall back to the OpenAI-compatible client.
    if provider == "openrouter":
        return _importable("langchain_openai")
    if provider == "litellm":
        return _importable("langchain_openai") and bool(_env("LITELLM_BASE_URL"))
    return False


def _ollama_base_url() -> str:
    return (_env("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")


def _ollama_reachable() -> bool:
    """Probe the Ollama API endpoint (2s timeout)."""
    try:
        import urllib.request

        with urllib.request.urlopen(
            _ollama_base_url() + "/api/tags", timeout=2
        ) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001 - any failure means unreachable
        return False


def _discover(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """Perform the actual provider scan."""
    del force  # retained for interface symmetry
    available: Dict[str, Dict[str, Any]] = {}

    for name, config in PROVIDER_REGISTRY.items():
        env_key = config.get("env_key")

        if not _has_credentials(name):
            continue

        if not _package_available(name):
            # Never log the credential value itself — only that it is set.
            logger.warning(
                "Provider '%s' detected (%s) but its package '%s' is not "
                "installed; skipping.",
                name,
                f"{env_key} is set" if env_key else "keyless credentials detected",
                config["package"],
            )
            continue

        # Ollama is keyless — require the service to actually be running.
        if name == "ollama" and not _ollama_reachable():
            logger.warning(
                "Ollama selected as available but unreachable at %s; skipping.",
                _ollama_base_url(),
            )
            continue

        available[name] = config

    return available


def discover_available_providers(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """Scan the environment and return all usable providers.

    A provider is usable when (1) its required credentials are present,
    (2) its LangChain package is importable, and (3) for keyless local
    services (Ollama), the service is reachable. Results are cached briefly to
    avoid re-probing on every ``get_llm()`` call.

    Args:
        force: If ``True``, bypass the cache and re-scan immediately.

    Returns:
        A mapping of provider name to its registry configuration.
    """
    now = time.monotonic()
    if (
        not force
        and _discovery_cache["data"] is not None
        and (now - _discovery_cache["ts"]) < _DISCOVERY_TTL
    ):
        return dict(_discovery_cache["data"])

    available = _discover(force)
    _discovery_cache["ts"] = time.monotonic()
    _discovery_cache["data"] = dict(available)
    return available


# ---------------------------------------------------------------------------
# Instantiation
# ---------------------------------------------------------------------------

# Cache of built models keyed by (provider, model, temperature).
_instances: Dict[tuple, BaseChatModel] = {}


def _h_openai(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model,
        api_key=_env("OPENAI_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_anthropic(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(
        model=model,
        api_key=_env("ANTHROPIC_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_google(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    # ``google_api_key`` is the stable parameter across langchain-google-genai.
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=_env("GOOGLE_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_groq(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_groq import ChatGroq

    return ChatGroq(
        model=model,
        api_key=_env("GROQ_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_mistral(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_mistralai import ChatMistralAI

    return ChatMistralAI(
        model=model,
        api_key=_env("MISTRAL_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_deepseek(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_deepseek import ChatDeepSeek

    return ChatDeepSeek(
        model=model,
        api_key=_env("DEEPSEEK_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_cohere(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_cohere import ChatCohere

    return ChatCohere(
        model=model,
        cohere_api_key=_env("COHERE_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_bedrock(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_aws import ChatBedrock

    # AWS credentials are read from the standard env vars / boto config.
    return ChatBedrock(
        model_id=model,
        region_name=_env("AWS_REGION") or "us-east-1",
        temperature=temperature,
        **kwargs,
    )


def _h_nova(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_aws import ChatNova

    return ChatNova(
        model=model,
        region_name=_env("AWS_REGION") or "us-east-1",
        temperature=temperature,
        **kwargs,
    )


def _h_azure(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_openai import AzureChatOpenAI

    kwargs.setdefault(
        "api_version",
        _env("AZURE_OPENAI_API_VERSION") or "2024-02-15-preview",
    )
    return AzureChatOpenAI(
        azure_deployment=model,
        azure_endpoint=_env("AZURE_OPENAI_ENDPOINT"),
        api_key=_env("AZURE_OPENAI_API_KEY"),
        temperature=temperature,
        **kwargs,
    )


def _h_ollama(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=model,
        base_url=_ollama_base_url(),
        temperature=temperature,
        **kwargs,
    )


def _h_openrouter(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    api_key = _env("OPENROUTER_API_KEY")
    try:
        from langchain_openrouter import ChatOpenRouter

        return ChatOpenRouter(
            model=model,
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=temperature,
            **kwargs,
        )
    except ImportError:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=temperature,
            default_headers={
                "HTTP-Referer": "https://github.com/remote-recruiter-ai",
                "X-Title": "RemoteRecruiterAI",
            },
            **kwargs,
        )


def _h_litellm(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    api_key = _env("LITELLM_API_KEY") or _first_available_key()
    try:
        from langchain_litellm import ChatLiteLLMRouter

        return ChatLiteLLMRouter(
            model=model,
            api_key=api_key,
            temperature=temperature,
            **kwargs,
        )
    except ImportError:
        base_url = _env("LITELLM_BASE_URL")
        if not base_url:
            raise LLMGatewayError(
                "LiteLLM selected but 'langchain_litellm' is not installed and "
                "LITELLM_BASE_URL is not set."
            )
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            api_key=api_key or "dummy",
            base_url=base_url,
            temperature=temperature,
            **kwargs,
        )


def _h_openai_compatible(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        base_url=_env("OPENAI_COMPATIBLE_BASE_URL"),
        model=model or _env("OPENAI_COMPATIBLE_MODEL") or "gpt-4o",
        api_key=_env("OPENAI_COMPATIBLE_API_KEY") or "dummy",
        temperature=temperature,
        **kwargs,
    )


_HANDLERS = {
    "openai": _h_openai,
    "anthropic": _h_anthropic,
    "google": _h_google,
    "groq": _h_groq,
    "mistral": _h_mistral,
    "deepseek": _h_deepseek,
    "cohere": _h_cohere,
    "bedrock": _h_bedrock,
    "nova": _h_nova,
    "azure": _h_azure,
    "ollama": _h_ollama,
    "openrouter": _h_openrouter,
    "litellm": _h_litellm,
    "openai_compatible": _h_openai_compatible,
}


def _import_class(provider: str) -> type:
    """Dynamically import the chat model class for ``provider``."""
    config = PROVIDER_REGISTRY[provider]
    module = importlib.import_module(config["package"])
    return getattr(module, config["class"])


def _instantiate_generic(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    """Best-effort instantiation for providers without a dedicated handler.

    Uses pydantic field introspection when available to pick the correct
    model/key parameter names, then falls back to common signatures.
    """
    cls = _import_class(provider)
    api_key = _primary_credential(provider)

    model_fields = getattr(cls, "model_fields", None)
    if model_fields:
        params = dict(kwargs)
        model_param = next(
            (p for p in ("model", "model_name", "model_id") if p in model_fields),
            None,
        )
        if model_param and model:
            params[model_param] = model
        if api_key:
            key_param = next((p for p in model_fields if "key" in p.lower()), None)
            if key_param:
                params[key_param] = api_key
        if "temperature" in model_fields:
            params.setdefault("temperature", temperature)
        return cls(**params)

    # No introspection available — try common signatures.
    attempts = [
        {"model": model, "temperature": temperature},
        {"model_name": model, "temperature": temperature},
        {"model_id": model, "temperature": temperature},
        {"model": model},
    ]
    if api_key:
        for attempt in attempts:
            attempt.setdefault("api_key", api_key)
    last_error: Optional[Exception] = None
    for attrs in attempts:
        try:
            return cls(**{**attrs, **kwargs})
        except TypeError as exc:  # noqa: PERF203 - try next signature
            last_error = exc
    raise LLMGatewayError(
        f"Could not instantiate provider '{provider}' (class {cls.__name__}): "
        f"{last_error}"
    )


def _instantiate(
    provider: str, model: str, temperature: float, kwargs: Dict
) -> BaseChatModel:
    """Instantiate the model for ``provider`` via handler or generic fallback."""
    handler = _HANDLERS.get(provider)
    if handler is not None:
        return handler(provider, model, temperature, kwargs)
    return _instantiate_generic(provider, model, temperature, kwargs)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def _select_provider(
    provider: Optional[str], available: Dict[str, Dict[str, Any]]
) -> str:
    """Choose a provider from an explicit override or the priority order.

    Args:
        provider: Explicitly requested provider (or ``None``).
        available: Providers discovered as usable.

    Returns:
        The selected provider name.

    Raises:
        LLMGatewayError: If no provider is available, or the requested provider
            is unknown/unavailable.
    """
    if provider:
        if provider not in PROVIDER_REGISTRY:
            raise LLMGatewayError(
                f"Unknown provider '{provider}'. Supported values: "
                f"{', '.join(PROVIDER_REGISTRY)}."
            )
        if provider not in available:
            raise LLMGatewayError(
                f"Provider '{provider}' not available. Available: "
                f"{list(available) or 'none'}."
            )
        return provider

    if not available:
        raise LLMGatewayError(
            "No LLM providers available. Please set at least one API key "
            "or install Ollama locally."
        )

    # Auto-detect: first candidate in the priority order, then any leftover.
    for candidate in _PRIORITY:
        if candidate in available:
            return candidate

    for candidate in PROVIDER_REGISTRY:
        if candidate in available:
            return candidate

    # Unreachable in practice, but keep a defensive fallback.
    return next(iter(available))


def get_llm(
    provider: Optional[str] = None,
    model_size: Optional[str] = None,
    temperature: Optional[float] = None,
    **kwargs: Any,
) -> BaseChatModel:
    """Return (and cache) the best available LangChain chat model.

    Selection priority:

    1. Explicit ``provider`` argument or ``LLM_PROVIDER`` env var.
    2. Auto-detect from available providers in strict priority order
       (OpenRouter -> LiteLLM -> OpenAI -> Anthropic -> Google -> Groq ->
       Mistral -> DeepSeek -> Cohere -> Bedrock -> Azure -> Ollama ->
       OpenAI-compatible -> remaining registry order).
    3. Raise if nothing is available.

    The returned instance is cached keyed by ``(provider, model, temperature)``
    so repeated calls reuse the same model.

    Args:
        provider: Optional explicit provider name.
        model_size: One of ``large|small|reasoning|fast`` (default from
            ``LLM_MODEL_SIZE`` or ``large``).
        temperature: Optional sampling temperature. When ``None``, the value of
            ``LLM_TEMPERATURE`` (or 0.3) is used.
        **kwargs: Extra keyword arguments forwarded to the model constructor.
            A ``model`` kwarg overrides the resolved model name.

    Returns:
        A configured :class:`BaseChatModel`.

    Raises:
        LLMGatewayError: If no provider is available, the requested provider is
            unavailable, or instantiation fails.
    """
    size = _model_size(model_size)
    resolved_temp = _resolve_temperature(temperature)

    available = discover_available_providers()
    selected = _select_provider(provider, available)

    model_name = kwargs.pop("model", None) or _resolve_model(selected, size)

    cache_key = (selected, model_name, resolved_temp)
    cached = _instances.get(cache_key)
    if cached is not None:
        return cached

    try:
        llm = _instantiate(selected, model_name, resolved_temp, kwargs)
    except LLMGatewayError:
        raise
    except ImportError as exc:
        raise LLMGatewayError(
            f"Provider '{selected}' package is not installed."
        ) from exc

    logger.info(
        "Selected LLM provider '%s' (model '%s', size '%s', temperature=%.2f).",
        selected,
        model_name,
        size,
        resolved_temp,
    )

    _instances[cache_key] = llm
    return llm


def get_openai_compatible_llm(
    base_url: str,
    model: str,
    api_key: str = "dummy",
    temperature: float = 0.3,
    **kwargs: Any,
) -> BaseChatModel:
    """Build a model for any OpenAI-compatible endpoint.

    Works with vLLM, LocalAI, DeepSeek (via proxy), Qwen (via DashScope proxy),
    Together AI, and any other OpenAI API-compatible service.

    Args:
        base_url: The OpenAI-compatible base URL (e.g. ``http://localhost:8000/v1``).
        model: The model identifier understood by that endpoint.
        api_key: API key (default ``dummy`` for keyless local services).
        temperature: Sampling temperature.
        **kwargs: Extra keyword arguments forwarded to ``ChatOpenAI``.

    Returns:
        A configured :class:`ChatOpenAI` instance.
    """
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        base_url=base_url,
        model=model,
        api_key=api_key,
        temperature=temperature,
        **kwargs,
    )


def clear_cache() -> None:
    """Drop all cached model instances and discovery results."""
    _instances.clear()
    _discovery_cache["data"] = None
    _discovery_cache["ts"] = 0.0


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def _diagnostic_order() -> List[str]:
    """Return providers in a stable diagnostic display order."""
    ordered = list(_PRIORITY)
    for name in PROVIDER_REGISTRY:
        if name not in ordered:
            ordered.append(name)
    return ordered


def _status_line(name: str, available: Dict[str, Dict[str, Any]]) -> str:
    """Build one status line for the diagnostics report."""
    config = PROVIDER_REGISTRY[name]
    env_key = config.get("env_key")
    model = _resolve_model(name, _model_size(None))

    package_ok = _package_available(name)

    # Keyless / special local providers.
    if name == "ollama":
        if name in available:
            return f"✅ OLLAMA running → Ollama ({model})"
        if not package_ok:
            return "❌ Ollama package not installed (langchain_ollama)"
        return "❌ Ollama not reachable"

    if name == "litellm":
        if name in available:
            return f"✅ LiteLLM configured → LiteLLM ({model})"
        return "❌ LiteLLM not configured"

    if name == "openai_compatible":
        if name in available:
            return f"✅ OPENAI_COMPATIBLE_BASE_URL set → OpenAI-compatible ({model})"
        return "❌ OPENAI_COMPATIBLE_BASE_URL not set"

    keys = config.get("env_keys") or []
    if not keys:
        return f"⚠️  {name} (no key required) → {model}"

    present = all(not _is_placeholder(_env(k)) for k in keys)
    if not present:
        return f"❌ {env_key or keys[0]} not found"

    if not package_ok:
        return (
            f"⚠️  {env_key} found → {name}, but package '{config['package']}' missing"
        )

    if name not in available:
        return f"⚠️  {env_key} found → {name}, but unavailable"

    return f"✅ {env_key} found → {name} ({model})"


def diagnose() -> str:
    """Build a human-readable LLM provider diagnostics report.

    Returns:
        A multi-line string suitable for printing, showing each provider's
        credential/package status and the auto-selected provider.
    """
    available = discover_available_providers(force=True)
    size = _model_size(None)

    lines = ["🔍 LLM Provider Diagnostics", "=" * 40]
    for name in _diagnostic_order():
        lines.append(_status_line(name, available))

    lines.append("=" * 40)
    try:
        selected = _select_provider(None, available)
        priority_index = _PRIORITY.index(selected) if selected in _PRIORITY else -1
        priority_label = str(priority_index + 1) if priority_index >= 0 else "n/a"
        model = _resolve_model(selected, size)
        lines.append(
            f"📊 Auto-selected: {selected} ({model}) [priority: {priority_label}]"
        )
    except LLMGatewayError as exc:
        lines.append(f"📊 No provider available: {exc}")

    return "\n".join(lines)
