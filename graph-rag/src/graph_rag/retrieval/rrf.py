"""Reciprocal Rank Fusion across multiple ranked channels.

Reference: gen-ai/production-rag-systems-guide.md:519-552

RRF score(d) = Σ_channel  1 / (k + rank_channel(d))
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence


def reciprocal_rank_fusion(
    rankings: Sequence[Iterable[str]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Fuse N ranked id-lists into a single sorted list.

    Args:
        rankings: each entry is an ordered iterable of doc ids (best-first).
        k: RRF damping. 60 is the canonical default from Cormack 2009.

    Returns:
        Sorted [(doc_id, fused_score)], descending.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
