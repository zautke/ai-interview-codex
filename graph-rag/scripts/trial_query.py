"""Trial helper: run a single query via GraphRAGPipeline with optional mode override.

Usage:
    python scripts/trial_query.py "Explain hybrid GraphRAG" --mode vector
"""
from __future__ import annotations

import argparse
import asyncio
import json

from neo4j import GraphDatabase

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import get_settings
from graph_rag.generation.pipeline import GraphRAGPipeline
from graph_rag.observability.monitor import configure_logging
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm
from graph_rag.providers.rerankers import build_reranker


async def _run(question: str, mode: str | None, no_cache: bool) -> None:
    s = get_settings()
    driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    try:
        embedder = build_embedder(s)
        llm = build_llm(s)
        reranker = build_reranker(s)
        cache = None if no_cache else RAGCache(settings=s)
        pipe = GraphRAGPipeline(driver, embedder, llm, reranker, s, cache=cache)
        ans = await pipe.aquery(question, mode_override=mode)
        out = {
            "mode": ans.mode,
            "cache_level": ans.cache_level,
            "latency_ms": round(ans.latency_ms, 1),
            "fused_count": ans.fused_count,
            "channels_used": ans.channels_used,
            "answer_len": len(ans.answer),
            "citations": len(ans.citations),
            "answer_preview": ans.answer[:400],
        }
        print(json.dumps(out, indent=2))
    finally:
        driver.close()


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--mode", default=None, choices=[None, "auto", "vector", "hybrid", "graph", "dual_level"])
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.question, args.mode, args.no_cache))


if __name__ == "__main__":
    main()
