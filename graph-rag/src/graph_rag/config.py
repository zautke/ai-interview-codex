"""Pydantic Settings — pluggable LLM/embeddings/reranker via env vars."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Force .env values to win over shadowing shell env vars (e.g. a global
# NEO4J_URI from another project). Pydantic's default precedence is
# shell env > .env file, which is wrong for a deploy bundle whose .env
# *is* the source of truth. We only override when the .env value is
# non-empty — empty entries (e.g. blank API-key placeholders) defer to
# whatever the shell provides.
_dotenv_path = Path(__file__).resolve().parents[2] / ".env"
if _dotenv_path.exists():
    for _k, _v in dotenv_values(_dotenv_path).items():
        if _v:
            os.environ[_k] = _v

LLMProvider = Literal["openai", "anthropic", "ollama"]
EmbeddingsProvider = Literal["openai", "voyage", "ollama"]
RerankerProvider = Literal["cohere", "bge", "jina", "cross_encoder", "none"]
RouterMode = Literal["auto", "vector", "hybrid", "graph", "dual_level"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Provider selection
    llm_provider: LLMProvider = "openai"
    embeddings_provider: EmbeddingsProvider = "openai"
    reranker_provider: RerankerProvider = "cohere"

    # Models
    llm_model: str = "gpt-4.1"
    embeddings_model: str = "text-embedding-3-large"
    embeddings_dim: int = 3072
    reranker_model: str = "rerank-v3.5"

    # Keys
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    voyage_api_key: str | None = None
    cohere_api_key: str | None = None

    # Ollama
    ollama_host: str = "http://localhost:11434"

    # Neo4j
    neo4j_uri: str = "neo4j://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = "graphrag-dev"
    neo4j_database: str = "neo4j"
    neo4j_vector_index: str = "chunk_embeddings"
    neo4j_fulltext_index: str = "chunk_fulltext"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 3600
    cache_similarity_threshold: float = 0.95

    # Retrieval tuning
    retrieval_top_k: int = 20
    rerank_top_k: int = 5
    rrf_k: int = 60
    router_mode: RouterMode = "auto"

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"


_settings: Settings | None = None


def get_settings() -> Settings:
    """Cached singleton — reload by setting graph_rag.config._settings = None."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Test helper: force a reload on next get_settings()."""
    global _settings
    _settings = None
