"""Redis multi-level RAG cache.

Ports the RAGCache pattern from gen-ai/production-rag-systems-guide.md:1776-1866
with two changes:
  - Stores embeddings as JSON arrays (not raw bytes) for cross-language inspection.
  - L2 lookup is bounded by recent_queries list trimmed to 1000 entries.
"""
from __future__ import annotations

import json
from typing import Any

import redis
import structlog

from graph_rag.config import Settings, get_settings

log = structlog.get_logger(__name__)


class RAGCache:
    def __init__(self, client: redis.Redis | None = None, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = client or redis.Redis.from_url(self.settings.redis_url, decode_responses=True)

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(y * y for y in b) ** 0.5
        if na == 0 or nb == 0:
            return 0.0
        return dot / (na * nb)

    def get(self, query: str, embedder: Any) -> dict[str, Any] | None:
        # L1: exact match
        exact = self.client.get(f"resp:exact:{query}")
        if exact:
            log.info("cache_hit", level="L1_exact")
            return {"response": exact, "cache_level": "L1_exact"}

        # L2: semantic similarity
        try:
            qvec = embedder.embed_query(query)
        except Exception:
            return None
        recent = self.client.lrange("recent_queries", 0, 1000) or []
        for cached_q in recent:
            emb_raw = self.client.get(f"emb:{cached_q}")
            if not emb_raw:
                continue
            try:
                emb = json.loads(emb_raw)
            except json.JSONDecodeError:
                continue
            sim = self._cosine(qvec, emb)
            if sim >= self.settings.cache_similarity_threshold:
                resp = self.client.get(f"resp:exact:{cached_q}")
                if resp:
                    log.info("cache_hit", level="L2_semantic", similarity=sim)
                    return {
                        "response": resp,
                        "cache_level": "L2_semantic",
                        "similarity": sim,
                    }
        return None

    def put(self, query: str, response: str, embedder: Any, mode: str = "auto") -> None:
        ttl = self.settings.cache_ttl_seconds
        try:
            qvec = embedder.embed_query(query)
        except Exception:
            qvec = None
        pipe = self.client.pipeline()
        pipe.setex(f"resp:exact:{query}", ttl, response)
        if qvec is not None:
            pipe.setex(f"emb:{query}", ttl, json.dumps(qvec))
        pipe.lpush("recent_queries", query)
        pipe.ltrim("recent_queries", 0, 999)
        pipe.execute()

    def clear(self) -> None:
        """Delete all RAG cache keys (test helper)."""
        for key in self.client.scan_iter(match="resp:exact:*"):
            self.client.delete(key)
        for key in self.client.scan_iter(match="emb:*"):
            self.client.delete(key)
        self.client.delete("recent_queries")
