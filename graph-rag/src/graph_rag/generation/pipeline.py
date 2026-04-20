"""End-to-end pipeline: cache → route → retrieve → fuse → rerank → generate.

Wraps the RobustRAG fallback semantics from gen-ai/production-rag-systems-guide.md:1874-1983
without inventing exception types we don't actually raise.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import structlog
from neo4j import Driver
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import RouterMode, Settings, get_settings
from graph_rag.generation.prompts import build_prompt
from graph_rag.observability.monitor import metrics
from graph_rag.providers.rerankers import Reranker
from graph_rag.retrieval.hybrid import Candidate
from graph_rag.retrieval.router import RetrievalResult, route_and_retrieve

log = structlog.get_logger(__name__)


@dataclass
class RAGAnswer:
    answer: str
    mode: str
    citations: list[Candidate]
    cache_level: str | None = None
    latency_ms: float = 0.0
    fused_count: int = 0
    channels_used: list[str] = field(default_factory=list)


class GraphRAGPipeline:
    def __init__(
        self,
        driver: Driver,
        embedder: Any,
        llm: Any,
        reranker: Reranker,
        settings: Settings | None = None,
        cache: RAGCache | None = None,
    ) -> None:
        self.driver = driver
        self.embedder = embedder
        self.llm = llm
        self.reranker = reranker
        self.settings = settings or get_settings()
        self.cache = cache

    async def aquery(self, question: str, mode_override: RouterMode | None = None) -> RAGAnswer:
        t0 = time.perf_counter()
        metrics.queries_total.inc()

        # 1) Cache lookup
        if self.cache is not None:
            hit = self.cache.get(question, embedder=self.embedder)
            if hit is not None:
                metrics.cache_hits.labels(level=hit["cache_level"]).inc()
                return RAGAnswer(
                    answer=hit["response"],
                    mode=hit.get("mode", "cached"),
                    citations=[],
                    cache_level=hit["cache_level"],
                    latency_ms=(time.perf_counter() - t0) * 1000,
                )
            metrics.cache_misses.inc()

        # 2) Route + retrieve
        retrieval = self._retrieve(question, mode_override)
        if not retrieval.candidates:
            return RAGAnswer(
                answer="I don't have enough information to answer that.",
                mode=retrieval.mode,
                citations=[],
                latency_ms=(time.perf_counter() - t0) * 1000,
                fused_count=0,
                channels_used=retrieval.channels_used,
            )

        # 3) Build prompt + generate
        prompt = build_prompt(question, retrieval.candidates)
        answer_text = await self._generate(prompt)

        latency = (time.perf_counter() - t0) * 1000
        metrics.query_latency_ms.observe(latency)

        # 4) Cache write
        if self.cache is not None:
            self.cache.put(question, answer_text, embedder=self.embedder, mode=retrieval.mode)

        return RAGAnswer(
            answer=answer_text,
            mode=retrieval.mode,
            citations=retrieval.candidates,
            cache_level=None,
            latency_ms=latency,
            fused_count=retrieval.fused_count,
            channels_used=retrieval.channels_used,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=0.5, max=4.0), reraise=True)
    def _retrieve(self, question: str, mode_override: RouterMode | None) -> RetrievalResult:
        return route_and_retrieve(
            driver=self.driver,
            embedder=self.embedder,
            reranker=self.reranker,
            query=question,
            settings=self.settings,
            mode_override=mode_override,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential_jitter(initial=0.5, max=4.0), reraise=True)
    async def _generate(self, prompt: str) -> str:
        # neo4j-graphrag LLMs expose async generate; some expose sync invoke.
        if hasattr(self.llm, "ainvoke"):
            res = await self.llm.ainvoke(prompt)
        elif hasattr(self.llm, "invoke"):
            res = self.llm.invoke(prompt)
        else:
            # Fallback: assume callable returning {"content": str}
            res = self.llm(prompt)
        # Normalize across SDKs
        if hasattr(res, "content"):
            return res.content
        if isinstance(res, dict) and "content" in res:
            return str(res["content"])
        return str(res)
