"""Reranker factory — uniform Reranker protocol across Cohere / BGE / Jina / cross-encoder."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from graph_rag.config import Settings, get_settings


@dataclass
class RerankResult:
    index: int           # original index in the candidate list
    score: float
    text: str


class Reranker(Protocol):
    def rerank(self, query: str, candidates: list[str], top_k: int) -> list[RerankResult]: ...


class _NoopReranker:
    def rerank(self, query: str, candidates: list[str], top_k: int) -> list[RerankResult]:
        return [
            RerankResult(index=i, score=1.0 - i * 0.001, text=t)
            for i, t in enumerate(candidates[:top_k])
        ]


class _CohereReranker:
    def __init__(self, api_key: str, model: str) -> None:
        import cohere

        self.client = cohere.ClientV2(api_key=api_key)
        self.model = model

    def rerank(self, query: str, candidates: list[str], top_k: int) -> list[RerankResult]:
        if not candidates:
            return []
        resp = self.client.rerank(
            model=self.model,
            query=query,
            documents=candidates,
            top_n=min(top_k, len(candidates)),
        )
        return [
            RerankResult(index=r.index, score=r.relevance_score, text=candidates[r.index])
            for r in resp.results
        ]


class _CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name)

    def rerank(self, query: str, candidates: list[str], top_k: int) -> list[RerankResult]:
        if not candidates:
            return []
        pairs = [[query, c] for c in candidates]
        scores = self.model.predict(pairs)
        ranked = sorted(enumerate(scores), key=lambda t: t[1], reverse=True)[:top_k]
        return [
            RerankResult(index=i, score=float(score), text=candidates[i])
            for i, score in ranked
        ]


class _JinaReranker:
    """Jina reranker via HTTP API."""

    def __init__(self, api_key: str, model: str) -> None:
        import httpx

        self.client = httpx.Client(timeout=30.0)
        self.api_key = api_key
        self.model = model

    def rerank(self, query: str, candidates: list[str], top_k: int) -> list[RerankResult]:
        if not candidates:
            return []
        resp = self.client.post(
            "https://api.jina.ai/v1/rerank",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "query": query,
                "documents": candidates,
                "top_n": min(top_k, len(candidates)),
            },
        )
        resp.raise_for_status()
        results = resp.json()["results"]
        return [
            RerankResult(index=r["index"], score=r["relevance_score"], text=candidates[r["index"]])
            for r in results
        ]


def build_reranker(settings: Settings | None = None) -> Reranker:
    """Construct a reranker per settings.reranker_provider."""
    s = settings or get_settings()

    if s.reranker_provider == "none":
        return _NoopReranker()

    if s.reranker_provider == "cohere":
        if not s.cohere_api_key:
            raise RuntimeError("COHERE_API_KEY required for reranker_provider=cohere")
        return _CohereReranker(api_key=s.cohere_api_key, model=s.reranker_model)

    if s.reranker_provider in ("bge", "cross_encoder"):
        # bge-reranker-v2-m3 and ms-marco-MiniLM-* both load via sentence-transformers
        model = s.reranker_model
        if s.reranker_provider == "bge" and model.startswith("rerank-"):
            # User left default Cohere model; substitute a sensible BGE default
            model = "BAAI/bge-reranker-v2-m3"
        return _CrossEncoderReranker(model_name=model)

    if s.reranker_provider == "jina":
        # Reuse cohere key field name? No — Jina has its own; require it via a separate env if added.
        # For now reuse COHERE_API_KEY env slot is wrong; require explicit JINA_API_KEY at runtime.
        import os

        api_key = os.environ.get("JINA_API_KEY")
        if not api_key:
            raise RuntimeError("JINA_API_KEY env var required for reranker_provider=jina")
        return _JinaReranker(api_key=api_key, model=s.reranker_model)

    raise ValueError(f"Unknown reranker_provider: {s.reranker_provider}")
