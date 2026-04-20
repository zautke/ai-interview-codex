"""LightRAG-style dual-level retrieval: local entities + global community themes.

Local channel:  query → top-k entities by name match → 1-hop chunk neighborhood
Global channel: query → top-k entity communities (via WCC) → community-summary chunks

We approximate "communities" with a one-shot Weakly Connected Component pass over
the entity subgraph. For larger corpora swap in GDS Louvain (already enabled in the
docker image) — see scripts/bootstrap_indexes.py for the optional projection.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from neo4j import Driver

from graph_rag.config import Settings, get_settings
from graph_rag.retrieval.hybrid import Candidate

log = structlog.get_logger(__name__)


@dataclass
class DualLevelResult:
    local: list[Candidate]
    global_: list[Candidate]


class DualLevelRetriever:
    def __init__(self, driver: Driver, embedder: Any, settings: Settings | None = None) -> None:
        self.driver = driver
        self.embedder = embedder
        self.settings = settings or get_settings()

    def retrieve(self, query: str, top_k: int) -> DualLevelResult:
        local = self._local(query, top_k)
        global_ = self._global(query, top_k)
        return DualLevelResult(local=local, global_=global_)

    # --- local: entity-name ↔ query overlap, then 1-hop chunks ---
    def _local(self, query: str, top_k: int) -> list[Candidate]:
        terms = [t.lower() for t in query.split() if len(t) >= 3]
        if not terms:
            return []
        with self.driver.session(database=self.settings.neo4j_database) as session:
            rows = session.run(
                """
                MATCH (e:__Entity__)
                WHERE e.name IS NOT NULL AND
                  any(term IN $terms WHERE toLower(e.name) CONTAINS term)
                WITH e LIMIT 25
                MATCH (c:Chunk)-[:MENTIONS]->(e)
                WITH c, count(DISTINCT e) AS hits
                ORDER BY hits DESC
                LIMIT $k
                RETURN c.chunk_id AS chunk_id, c.text AS text, toFloat(hits) AS score
                """,
                terms=terms,
                k=top_k,
            ).data()
        return [
            Candidate(chunk_id=r["chunk_id"], text=r["text"], score=r["score"], source="dual_local", metadata={})
            for r in rows
        ]

    # --- global: community detection over entity graph ---
    def _global(self, query: str, top_k: int) -> list[Candidate]:
        """Pure-Cypher community proxy: 2-hop entity neighborhood from query-matched
        seeds, then chunks ranked by member-coverage. For larger graphs swap in
        GDS Louvain via gds.graph.project + gds.louvain (already enabled in the
        docker image)."""
        terms = [t.lower() for t in query.split() if len(t) >= 3]
        if not terms:
            return []
        with self.driver.session(database=self.settings.neo4j_database) as session:
            rows = session.run(
                """
                MATCH (e:__Entity__)
                WHERE e.name IS NOT NULL AND
                  any(term IN $terms WHERE toLower(e.name) CONTAINS term)
                WITH collect(e) AS seeds
                UNWIND seeds AS seed
                MATCH (seed)-[*1..2]-(member:__Entity__)
                WITH DISTINCT member
                MATCH (c:Chunk)-[:MENTIONS]->(member)
                WITH c, count(DISTINCT member) AS coverage
                ORDER BY coverage DESC LIMIT $k
                RETURN c.chunk_id AS chunk_id, c.text AS text, toFloat(coverage) AS score
                """,
                terms=terms,
                k=top_k,
            ).data()
        return [
            Candidate(chunk_id=r["chunk_id"], text=r["text"], score=r["score"], source="dual_global", metadata={})
            for r in rows
        ]
