"""RAGAS quality gates: faithfulness ≥0.85, context_precision ≥0.80.

Skipped unless the docker stack is up AND OPENAI_API_KEY is set AND ragas is installed.
Assumes the corpus has been ingested (`scripts/ingest_repo_docs.py --corpus ../gen-ai`).
"""
from __future__ import annotations

import os

import pytest
from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import get_settings
from graph_rag.generation.pipeline import GraphRAGPipeline
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm
from graph_rag.providers.rerankers import build_reranker

ragas = pytest.importorskip("ragas")


@pytest.fixture(scope="module")
def pipeline():
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")
    s = get_settings()
    try:
        driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
        with driver.session(database=s.neo4j_database) as sess:
            row = sess.run("MATCH (c:Chunk) RETURN count(c) AS n").single()
            if row["n"] == 0:
                pytest.skip("No chunks ingested. Run scripts/ingest_repo_docs.py first.")
    except (ServiceUnavailable, OSError) as e:
        pytest.skip(f"Neo4j not reachable: {e}")

    embedder = build_embedder(s)
    llm = build_llm(s)
    reranker = build_reranker(s)
    try:
        cache = RAGCache(settings=s)
    except Exception:
        cache = None

    yield GraphRAGPipeline(driver, embedder, llm, reranker, settings=s, cache=cache)
    driver.close()


def test_ragas_quality_gates(pipeline):
    from graph_rag.eval.ragas_eval import evaluate_pipeline

    report = evaluate_pipeline(pipeline)
    assert report.n >= 3, "Need at least 3 QA items"
    assert report.faithfulness >= 0.85, f"faithfulness too low: {report.faithfulness:.3f}"
    assert report.context_precision >= 0.80, f"context_precision too low: {report.context_precision:.3f}"
