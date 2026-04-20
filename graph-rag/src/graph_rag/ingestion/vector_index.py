"""Bootstrap and write Neo4j vector + fulltext indexes for chunks."""
from __future__ import annotations

import re
from typing import Any

import structlog
from neo4j import Driver

from graph_rag.config import Settings, get_settings
from graph_rag.ingestion.chunking import Chunk

log = structlog.get_logger(__name__)

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _safe_ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"Unsafe Neo4j identifier: {name!r}")
    return name


def ensure_indexes(driver: Driver, settings: Settings | None = None) -> None:
    """Create Chunk vector + fulltext indexes if absent.

    Neo4j Cypher DDL does not accept parameter substitution for index
    identifiers, so names are interpolated after a strict identifier check.
    """
    s = settings or get_settings()
    vidx = _safe_ident(s.neo4j_vector_index)
    fidx = _safe_ident(s.neo4j_fulltext_index)
    with driver.session(database=s.neo4j_database) as session:
        session.run(
            f"""
            CREATE VECTOR INDEX {vidx} IF NOT EXISTS
            FOR (c:Chunk) ON (c.embedding)
            OPTIONS {{ indexConfig: {{
              `vector.dimensions`: $dim,
              `vector.similarity_function`: 'cosine'
            }}}}
            """,
            dim=s.embeddings_dim,
        ).consume()
        session.run(
            f"""
            CREATE FULLTEXT INDEX {fidx} IF NOT EXISTS
            FOR (c:Chunk) ON EACH [c.text]
            """
        ).consume()
        # Helpful constraints for ingestion idempotency
        session.run(
            "CREATE CONSTRAINT chunk_id_unique IF NOT EXISTS FOR (c:Chunk) REQUIRE c.chunk_id IS UNIQUE"
        ).consume()
        session.run(
            "CREATE CONSTRAINT document_id_unique IF NOT EXISTS FOR (d:Document) REQUIRE d.doc_id IS UNIQUE"
        ).consume()
    log.info("ensured_indexes", vector=s.neo4j_vector_index, fulltext=s.neo4j_fulltext_index)


def write_chunks(driver: Driver, chunks: list[Chunk], embeddings: list[list[float]], settings: Settings | None = None) -> int:
    """Idempotently MERGE Chunk and Document nodes with embedding vectors."""
    s = settings or get_settings()
    if len(chunks) != len(embeddings):
        raise ValueError("chunks and embeddings must align")

    rows: list[dict[str, Any]] = []
    for c, emb in zip(chunks, embeddings):
        rows.append({
            "chunk_id": c.metadata["chunk_id"],
            "doc_id": c.metadata["doc_id"],
            "text": c.text,
            "embedding": emb,
            "chunk_index": c.metadata.get("chunk_index", 0),
            "title": c.metadata.get("title", ""),
            "source": c.metadata.get("source", ""),
            "doc_type": c.metadata.get("doc_type", "text"),
        })

    with driver.session(database=s.neo4j_database) as session:
        result = session.run(
            """
            UNWIND $rows AS row
            MERGE (d:Document {doc_id: row.doc_id})
              ON CREATE SET d.title = row.title, d.source = row.source, d.doc_type = row.doc_type
            MERGE (c:Chunk {chunk_id: row.chunk_id})
              SET c.text = row.text,
                  c.chunk_index = row.chunk_index,
                  c.embedding = row.embedding
            MERGE (d)-[:HAS_CHUNK]->(c)
            RETURN count(c) AS n
            """,
            rows=rows,
        )
        return int(result.single()["n"])
