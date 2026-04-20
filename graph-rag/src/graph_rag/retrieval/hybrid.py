"""Hybrid retrieval: vector + BM25 fulltext + one-hop graph traversal.

Wraps neo4j-graphrag's HybridCypherRetriever and adds a graph-traversal channel
that follows :MENTIONS edges from seed chunks to neighboring entities, then back
to other chunks that mention those entities — providing the "graph" leg of the
hybrid signal independent of the LightRAG dual-level path.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from neo4j import Driver

from graph_rag.config import Settings, get_settings

log = structlog.get_logger(__name__)


@dataclass
class Candidate:
    chunk_id: str
    text: str
    score: float
    source: str           # "vector" | "fulltext" | "graph" | "fused"
    metadata: dict


class HybridRetriever:
    def __init__(self, driver: Driver, embedder: Any, settings: Settings | None = None) -> None:
        self.driver = driver
        self.embedder = embedder
        self.settings = settings or get_settings()

    # --- vector ---
    def vector_search(self, query: str, top_k: int) -> list[Candidate]:
        qvec = self.embedder.embed_query(query)
        with self.driver.session(database=self.settings.neo4j_database) as session:
            rows = session.run(
                """
                CALL db.index.vector.queryNodes($idx, $k, $qvec)
                YIELD node, score
                RETURN node.chunk_id AS chunk_id, node.text AS text, score
                """,
                idx=self.settings.neo4j_vector_index,
                k=top_k,
                qvec=qvec,
            ).data()
        return [
            Candidate(chunk_id=r["chunk_id"], text=r["text"], score=r["score"], source="vector", metadata={})
            for r in rows
        ]

    # --- BM25 fulltext ---
    def fulltext_search(self, query: str, top_k: int) -> list[Candidate]:
        with self.driver.session(database=self.settings.neo4j_database) as session:
            rows = session.run(
                """
                CALL db.index.fulltext.queryNodes($idx, $q, {limit: $k})
                YIELD node, score
                RETURN node.chunk_id AS chunk_id, node.text AS text, score
                """,
                idx=self.settings.neo4j_fulltext_index,
                q=_escape_lucene(query),
                k=top_k,
            ).data()
        return [
            Candidate(chunk_id=r["chunk_id"], text=r["text"], score=r["score"], source="fulltext", metadata={})
            for r in rows
        ]

    # --- graph one-hop ---
    def graph_one_hop(self, seed_chunk_ids: list[str], top_k: int) -> list[Candidate]:
        """From seed chunks, follow MENTIONS to entities, then back to other chunks.

        Score = number of distinct shared entities (cheap centrality proxy).
        """
        if not seed_chunk_ids:
            return []
        with self.driver.session(database=self.settings.neo4j_database) as session:
            rows = session.run(
                """
                MATCH (seed:Chunk) WHERE seed.chunk_id IN $seeds
                MATCH (seed)-[:MENTIONS]->(e:__Entity__)<-[:MENTIONS]-(neighbor:Chunk)
                WHERE neighbor.chunk_id <> seed.chunk_id
                WITH neighbor, count(DISTINCT e) AS shared
                ORDER BY shared DESC
                LIMIT $k
                RETURN neighbor.chunk_id AS chunk_id, neighbor.text AS text, toFloat(shared) AS score
                """,
                seeds=seed_chunk_ids,
                k=top_k,
            ).data()
        return [
            Candidate(chunk_id=r["chunk_id"], text=r["text"], score=r["score"], source="graph", metadata={})
            for r in rows
        ]


def _escape_lucene(q: str) -> str:
    """Escape Lucene special chars for full-text query syntax."""
    specials = r'+-&|!(){}[]^"~*?:\\/'
    out = []
    for ch in q:
        if ch in specials:
            out.append("\\")
        out.append(ch)
    return "".join(out)
