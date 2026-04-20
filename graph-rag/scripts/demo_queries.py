"""Side-by-side demo: vector-only vs hybrid vs graph vs dual_level.

Shows the SOTA-2026 finding: hybrid GraphRAG wins on multi-hop / thematic
questions while vector-only is fine for short factoids. Run after ingest.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import structlog
from neo4j import GraphDatabase

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import RouterMode, get_settings
from graph_rag.generation.pipeline import GraphRAGPipeline
from graph_rag.observability.monitor import configure_logging
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm
from graph_rag.providers.rerankers import build_reranker

log = structlog.get_logger(__name__)


DEMO_QUERIES: list[str] = [
    "What is reciprocal rank fusion?",
    "How does GraphRAG differ from vector RAG and when does the +35% accuracy claim hold?",
    "Compare LightRAG dual-level retrieval with Microsoft GraphRAG global search.",
    "Summarize the production failure modes of dual-store RAG architectures in 2026.",
    "Which entities depend on the embedding model choice across the pipeline?",
]
MODES: list[RouterMode] = ["vector", "hybrid", "graph", "dual_level"]


async def _ask_one(pipeline: GraphRAGPipeline, q: str, mode: RouterMode) -> dict[str, Any]:
    answer = await pipeline.aquery(q, mode_override=mode)
    return {
        "mode": answer.mode,
        "latency_ms": round(answer.latency_ms, 1),
        "channels": answer.channels_used,
        "fused": answer.fused_count,
        "citations": [c.chunk_id for c in answer.citations],
        "answer": answer.answer.strip(),
    }


async def _run() -> None:
    s = get_settings()
    driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    embedder = build_embedder(s)
    llm = build_llm(s)
    reranker = build_reranker(s)
    try:
        cache = RAGCache(settings=s)
    except Exception:
        cache = None
    pipeline = GraphRAGPipeline(driver, embedder, llm, reranker, settings=s, cache=cache)

    try:
        for q in DEMO_QUERIES:
            print("\n" + "=" * 80)
            print(f"Q: {q}")
            print("=" * 80)
            for mode in MODES:
                try:
                    result = await _ask_one(pipeline, q, mode)
                except Exception as e:  # noqa: BLE001
                    result = {"mode": mode, "error": str(e)}
                print(f"\n[{mode}]")
                print(json.dumps(result, indent=2)[:2000])
    finally:
        driver.close()


def main() -> None:
    configure_logging()
    asyncio.run(_run())


if __name__ == "__main__":
    main()
