"""RAGCache: cosine math + L1/L2 paths against a fakeredis backend."""
import json

import fakeredis
import pytest

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import Settings


class _Embedder:
    """Deterministic embedder: embed_query echoes a vector seeded by the string."""

    def __init__(self, table: dict[str, list[float]]):
        self.table = table

    def embed_query(self, q: str) -> list[float]:
        return self.table[q]


@pytest.fixture
def settings() -> Settings:
    return Settings(cache_similarity_threshold=0.9, cache_ttl_seconds=60)


@pytest.fixture
def cache(settings):
    client = fakeredis.FakeRedis(decode_responses=True)
    return RAGCache(client=client, settings=settings)


def test_cosine_sanity():
    assert RAGCache._cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert RAGCache._cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert RAGCache._cosine([1, 0], []) == 0.0


def test_l1_exact_hit(cache, settings):
    embedder = _Embedder({"q": [1.0, 0.0]})
    cache.put("q", "the answer", embedder=embedder)
    hit = cache.get("q", embedder=embedder)
    assert hit is not None
    assert hit["cache_level"] == "L1_exact"
    assert hit["response"] == "the answer"


def test_l2_semantic_hit_above_threshold(cache, settings):
    embedder = _Embedder({
        "original question": [1.0, 0.0, 0.0],
        "similar question": [0.99, 0.14, 0.0],  # cos ≈ 0.99
    })
    cache.put("original question", "cached answer", embedder=embedder)
    hit = cache.get("similar question", embedder=embedder)
    assert hit is not None
    assert hit["cache_level"] == "L2_semantic"
    assert hit["similarity"] >= 0.9


def test_l2_miss_below_threshold(cache):
    embedder = _Embedder({
        "a": [1.0, 0.0],
        "b": [0.0, 1.0],
    })
    cache.put("a", "answer-a", embedder=embedder)
    assert cache.get("b", embedder=embedder) is None


def test_clear_drops_all_keys(cache):
    embedder = _Embedder({"q": [1.0, 0.0]})
    cache.put("q", "x", embedder=embedder)
    assert cache.get("q", embedder=embedder) is not None
    cache.clear()
    assert cache.get("q", embedder=embedder) is None
