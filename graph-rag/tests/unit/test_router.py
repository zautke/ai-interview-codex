"""DRIFT-lite query classifier."""
import pytest

from graph_rag.retrieval.router import classify


@pytest.mark.parametrize(
    "q,expected",
    [
        ("What is RRF?", "vector"),
        ("Who is Tim Berners-Lee?", "vector"),
        ("Show the relationship between GraphRAG and LightRAG.", "graph"),
        ("Compare retrieval depth between BM25 and dense vectors.", "dual_level"),
        ("What is the relationship between embeddings and reranking?", "graph"),
        ("Summarize the production failure modes across the pipeline.", "dual_level"),
        ("Explain end-to-end latency budgeting for 2026 RAG systems.", "hybrid"),
    ],
)
def test_classify(q: str, expected: str) -> None:
    assert classify(q) == expected
