"""Shared pytest fixtures."""
from __future__ import annotations

import pytest

from graph_rag.config import Settings, reset_settings


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch):
    """Each test starts with a fresh Settings cache and no leaked env keys."""
    for var in (
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "VOYAGE_API_KEY", "COHERE_API_KEY",
        "LLM_PROVIDER", "EMBEDDINGS_PROVIDER", "RERANKER_PROVIDER",
        "ROUTER_MODE", "REDIS_URL", "NEO4J_URI",
    ):
        monkeypatch.delenv(var, raising=False)
    reset_settings()
    yield
    reset_settings()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        openai_api_key="test",
        cohere_api_key="test",
        reranker_provider="none",
    )
