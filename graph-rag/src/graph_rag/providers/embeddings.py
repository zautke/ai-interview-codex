"""Embeddings factory — returns a neo4j_graphrag.embeddings.Embedder implementation."""
from __future__ import annotations

from typing import Any

from graph_rag.config import Settings, get_settings


def build_embedder(settings: Settings | None = None) -> Any:
    """Construct an embedder per settings.embeddings_provider."""
    s = settings or get_settings()

    if s.embeddings_provider == "openai":
        from neo4j_graphrag.embeddings import OpenAIEmbeddings

        if not s.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY required for embeddings_provider=openai")
        return OpenAIEmbeddings(model=s.embeddings_model, api_key=s.openai_api_key)

    if s.embeddings_provider == "voyage":
        try:
            from neo4j_graphrag.embeddings import VoyageAIEmbeddings  # type: ignore[attr-defined]
        except ImportError as e:
            raise RuntimeError(
                "VoyageAIEmbeddings unavailable; install graph-rag[voyage] and use a recent neo4j-graphrag"
            ) from e
        if not s.voyage_api_key:
            raise RuntimeError("VOYAGE_API_KEY required for embeddings_provider=voyage")
        return VoyageAIEmbeddings(model=s.embeddings_model, api_key=s.voyage_api_key)

    if s.embeddings_provider == "ollama":
        from neo4j_graphrag.embeddings import OllamaEmbeddings

        return OllamaEmbeddings(model=s.embeddings_model, base_url=s.ollama_host)

    raise ValueError(f"Unknown embeddings_provider: {s.embeddings_provider}")
