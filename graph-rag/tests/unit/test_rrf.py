"""RRF correctness: ordering, dedup across channels, k-damping."""
from graph_rag.retrieval.rrf import reciprocal_rank_fusion


def test_single_channel_preserves_order():
    fused = reciprocal_rank_fusion([["a", "b", "c"]], k=60)
    assert [d for d, _ in fused] == ["a", "b", "c"]


def test_multiple_channels_boost_shared_docs():
    a = ["x", "y", "z"]
    b = ["y", "x", "w"]
    fused = dict(reciprocal_rank_fusion([a, b], k=60))
    # y and x both appear in both lists; should outrank z and w
    top = [d for d, _ in reciprocal_rank_fusion([a, b], k=60)[:2]]
    assert set(top) == {"x", "y"}
    assert fused["y"] > fused["z"]
    assert fused["x"] > fused["w"]


def test_higher_rank_outweighs_single_appearance():
    fused = dict(reciprocal_rank_fusion([["a"], ["b", "c"]], k=60))
    # 'a' is rank 1 in one channel; 'b' is rank 1 in the other → tie
    assert abs(fused["a"] - fused["b"]) < 1e-9
    assert fused["a"] > fused["c"]


def test_empty_inputs_return_empty():
    assert reciprocal_rank_fusion([], k=60) == []
    assert reciprocal_rank_fusion([[]], k=60) == []


def test_k_damping_changes_separation():
    a = ["x", "y"]
    s_low = dict(reciprocal_rank_fusion([a], k=1))
    s_high = dict(reciprocal_rank_fusion([a], k=1000))
    assert s_low["x"] / s_low["y"] > s_high["x"] / s_high["y"]
