"""Provider factories — selection, error paths, no-network defaults."""
import pytest

from graph_rag.config import Settings
from graph_rag.providers.rerankers import _NoopReranker, build_reranker


def test_noop_reranker_preserves_top_k_order():
    r = _NoopReranker()
    out = r.rerank("q", ["a", "b", "c", "d"], top_k=2)
    assert [x.text for x in out] == ["a", "b"]
    assert out[0].score > out[1].score


def test_build_reranker_none_returns_noop():
    s = Settings(reranker_provider="none")
    assert isinstance(build_reranker(s), _NoopReranker)


def test_build_reranker_cohere_requires_key():
    s = Settings(reranker_provider="cohere", cohere_api_key=None)
    with pytest.raises(RuntimeError, match="COHERE_API_KEY"):
        build_reranker(s)


def test_build_reranker_unknown_raises():
    s = Settings(reranker_provider="cohere", cohere_api_key="x")
    s.reranker_provider = "totally-fake"  # bypass: validate_assignment is False by default
    with pytest.raises(ValueError, match="Unknown reranker_provider"):
        build_reranker(s)
