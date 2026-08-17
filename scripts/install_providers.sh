#!/bin/bash
# Install optional LangChain LLM provider packages for RemoteRecruiterAI.
#
# The base project installs OpenAI, Anthropic, Google Gemini, and Groq by
# default. Run this script to additionally install every optional provider
# (or edit the list to install only the ones you use).
#
# Usage:
#   bash scripts/install_providers.sh
#   ./scripts/install_providers.sh

set -euo pipefail

echo "Installing optional LangChain LLM provider packages..."

pip install \
    langchain-mistralai \
    langchain-deepseek \
    langchain-cohere \
    langchain-aws \
    langchain-ollama \
    langchain-openrouter \
    langchain-litellm \
    langchain-abso \
    langchain-ai21 \
    langchain-baseten \
    langchain-cerebras \
    langchain-cloudflare \
    langchain-contextual \
    langchain-crusoe \
    langchain-databricks \
    langchain-featherless \
    langchain-fireworks \
    langchain-google-vertexai \
    langchain-gradient \
    langchain-greennode \
    langchain-huggingface \
    langchain-ibm \
    langchain-kinetica \
    langchain-modelscope \
    langchain-naver \
    langchain-nebius \
    langchain-netmind \
    langchain-nvidia \
    langchain-oci \
    langchain-parallel \
    langchain-pipeshift \
    langchain-predictionguard \
    langchain-qwen \
    langchain-runpod \
    langchain-sambanova \
    langchain-seekrflow \
    langchain-together \
    langchain-upstage \
    langchain-vllm \
    langchain-writer \
    langchain-xai \
    langchain-xinference

echo "Done. Re-run 'python -m remote_recruiter_ai diagnose' to re-scan providers."