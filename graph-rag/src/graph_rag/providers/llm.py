"""LLM factory — returns a neo4j_graphrag.llm.LLMInterface implementation."""
from __future__ import annotations

from typing import Any

from graph_rag.config import Settings, get_settings


def build_llm(settings: Settings | None = None) -> Any:
    """Construct an LLM client per settings.llm_provider.

    Returns the provider-native client wrapped to expose a uniform `generate(prompt)`
    coroutine. neo4j-graphrag's SimpleKGPipeline accepts its own LLMInterface; for
    direct calls we wrap whatever the provider exposes.
    """
    s = settings or get_settings()

    if s.llm_provider == "openai":
        from neo4j_graphrag.llm import OpenAILLM

        if not s.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY required for llm_provider=openai")
        return OpenAILLM(
            model_name=s.llm_model,
            api_key=s.openai_api_key,
            model_params={"temperature": 0, "max_tokens": 2000},
        )

    if s.llm_provider == "anthropic":
        from neo4j_graphrag.llm import AnthropicLLM

        if not s.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY required for llm_provider=anthropic")
        return AnthropicLLM(
            model_name=s.llm_model,
            api_key=s.anthropic_api_key,
            model_params={"temperature": 0, "max_tokens": 2000},
        )

    if s.llm_provider == "ollama":
        from neo4j_graphrag.llm import OllamaLLM

        return OllamaLLM(
            model_name=s.llm_model,
            base_url=s.ollama_host,
            model_params={"temperature": 0},
        )

    raise ValueError(f"Unknown llm_provider: {s.llm_provider}")
