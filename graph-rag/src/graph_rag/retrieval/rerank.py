"""Apply Reranker to fused candidate list, returning top_k best."""
from __future__ import annotations

from graph_rag.providers.rerankers import Reranker
from graph_rag.retrieval.hybrid import Candidate


def rerank_candidates(
    reranker: Reranker,
    query: str,
    candidates: list[Candidate],
    top_k: int,
) -> list[Candidate]:
    if not candidates:
        return []
    texts = [c.text for c in candidates]
    results = reranker.rerank(query=query, candidates=texts, top_k=top_k)
    out: list[Candidate] = []
    for r in results:
        c = candidates[r.index]
        out.append(Candidate(
            chunk_id=c.chunk_id,
            text=c.text,
            score=r.score,
            source=f"reranked({c.source})",
            metadata=c.metadata,
        ))
    return out
