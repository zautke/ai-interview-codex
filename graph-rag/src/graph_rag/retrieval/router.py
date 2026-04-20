"""DRIFT-lite query complexity router → orchestrates retrieval mode.

Heuristics (cheap, no LLM call):
  - vector: short factoid queries with no question marks beyond one
  - graph: queries containing explicit relationship hints ("between", "related to",
           "compared with", "depends on", multi-hop signal words)
  - dual_level: queries with both broad & narrow intent ("explain ... in the
           context of ...", "compare A and B", "summarize ... including ...")
  - hybrid: default — covers most production traffic

Override at runtime via Settings.router_mode.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

import structlog
from neo4j import Driver

from graph_rag.config import RouterMode, Settings, get_settings
from graph_rag.providers.rerankers import Reranker
from graph_rag.retrieval.dual_level import DualLevelRetriever
from graph_rag.retrieval.hybrid import Candidate, HybridRetriever
from graph_rag.retrieval.rerank import rerank_candidates
from graph_rag.retrieval.rrf import reciprocal_rank_fusion

log = structlog.get_logger(__name__)

ResolvedMode = Literal["vector", "hybrid", "graph", "dual_level"]


@dataclass
class RetrievalResult:
    mode: ResolvedMode
    candidates: list[Candidate]
    fused_count: int
    channels_used: list[str]


_GRAPH_HINTS = re.compile(
    r"\b(between|related to|relationship|connected|compare[ds]?|"
    r"depends on|caused by|leads to|influence[ds]?|impact on|chain|path)\b",
    re.IGNORECASE,
)
_DUAL_HINTS = re.compile(
    r"\b(summarize|overview|explain.*context|compare.*and|"
    r"global|theme|across|broadly|in general)\b",
    re.IGNORECASE,
)
_FACTOID = re.compile(r"^(what is|who is|when (was|did)|where is|how many)\b", re.IGNORECASE)


def classify(query: str) -> ResolvedMode:
    q = query.strip()
    if _DUAL_HINTS.search(q):
        return "dual_level"
    if _GRAPH_HINTS.search(q):
        return "graph"
    if _FACTOID.match(q) and len(q.split()) <= 8:
        return "vector"
    return "hybrid"


def _resolve_mode(settings: Settings, query: str) -> ResolvedMode:
    if settings.router_mode == "auto":
        return classify(query)
    return settings.router_mode  # type: ignore[return-value]


def route_and_retrieve(
    *,
    driver: Driver,
    embedder: Any,
    reranker: Reranker,
    query: str,
    settings: Settings | None = None,
    mode_override: RouterMode | None = None,
) -> RetrievalResult:
    s = settings or get_settings()
    mode = _resolve_mode(s, query) if mode_override in (None, "auto") else (
        classify(query) if mode_override == "auto" else mode_override
    )

    hybrid = HybridRetriever(driver, embedder, s)
    top_k = s.retrieval_top_k

    channels: list[tuple[str, list[Candidate]]] = []

    if mode == "vector":
        channels.append(("vector", hybrid.vector_search(query, top_k)))

    elif mode == "hybrid":
        v = hybrid.vector_search(query, top_k)
        f = hybrid.fulltext_search(query, top_k)
        seeds = [c.chunk_id for c in v[: max(3, top_k // 4)]]
        g = hybrid.graph_one_hop(seeds, top_k)
        channels.extend([("vector", v), ("fulltext", f), ("graph", g)])

    elif mode == "graph":
        v = hybrid.vector_search(query, top_k)
        seeds = [c.chunk_id for c in v[: max(5, top_k // 3)]]
        g = hybrid.graph_one_hop(seeds, top_k * 2)
        channels.extend([("graph", g), ("vector", v)])

    elif mode == "dual_level":
        dual = DualLevelRetriever(driver, embedder, s).retrieve(query, top_k)
        v = hybrid.vector_search(query, top_k)
        channels.extend([("dual_local", dual.local), ("dual_global", dual.global_), ("vector", v)])

    # Build a single id → Candidate dictionary so we can recover full text after RRF
    by_id: dict[str, Candidate] = {}
    for _, cands in channels:
        for c in cands:
            by_id.setdefault(c.chunk_id, c)

    rankings = [[c.chunk_id for c in cands] for _, cands in channels if cands]
    fused = reciprocal_rank_fusion(rankings, k=s.rrf_k)

    fused_candidates = [
        Candidate(
            chunk_id=cid,
            text=by_id[cid].text,
            score=score,
            source="fused",
            metadata=by_id[cid].metadata,
        )
        for cid, score in fused
        if cid in by_id
    ]

    reranked = rerank_candidates(reranker, query, fused_candidates, top_k=s.rerank_top_k)

    log.info(
        "retrieve",
        mode=mode,
        channels=[name for name, c in channels if c],
        fused=len(fused_candidates),
        returned=len(reranked),
    )
    return RetrievalResult(
        mode=mode,
        candidates=reranked,
        fused_count=len(fused_candidates),
        channels_used=[name for name, c in channels if c],
    )
