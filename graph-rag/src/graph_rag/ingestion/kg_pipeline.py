"""SimpleKGPipeline wrapper: extract entities + relations from chunks → Neo4j.

Uses neo4j-graphrag's official extractor; we drive it per-chunk so we can attach
each extracted Entity to the source Chunk via a MENTIONS relationship. That edge
is what enables the dual-level (local entity neighborhood + global theme)
retrieval downstream.
"""
from __future__ import annotations

import asyncio
from typing import Any

import structlog
from neo4j import Driver

from graph_rag.config import Settings, get_settings
from graph_rag.ingestion.chunking import Chunk

log = structlog.get_logger(__name__)


# Generic schema — domain-agnostic. Override per-corpus by passing custom schema.
# neo4j-graphrag SchemaBuilder requires each node_type to carry at least one
# property entry; `name` is the universal handle used by retrieval linking.
_NAME_PROP = [{"name": "name", "type": "STRING"}]
DEFAULT_NODE_TYPES: list[Any] = [
    {"label": "Person", "description": "Individual human", "properties": _NAME_PROP},
    {"label": "Organization", "description": "Company, institution, team, or group", "properties": _NAME_PROP},
    {"label": "Location", "description": "City, country, region, or facility", "properties": _NAME_PROP},
    {"label": "Concept", "description": "Technical term, method, model, or abstract idea", "properties": _NAME_PROP},
    {"label": "Product", "description": "Software, hardware, library, or service", "properties": _NAME_PROP},
    {"label": "Event", "description": "Conference, release, milestone, or incident", "properties": _NAME_PROP},
]
DEFAULT_RELATIONSHIP_TYPES: list[Any] = [
    "WORKS_FOR",
    "FOUNDED",
    "LOCATED_IN",
    "PART_OF",
    "USES",
    "RELATED_TO",
    "PRECEDES",
    "AUTHORED_BY",
]
DEFAULT_PATTERNS: list[tuple[str, str, str]] = [
    ("Person", "WORKS_FOR", "Organization"),
    ("Person", "FOUNDED", "Organization"),
    ("Organization", "LOCATED_IN", "Location"),
    ("Concept", "RELATED_TO", "Concept"),
    ("Product", "USES", "Concept"),
    ("Concept", "PART_OF", "Concept"),
    ("Event", "PRECEDES", "Event"),
]


class KnowledgeGraphBuilder:
    """Per-chunk entity/relation extraction with chunk linkage."""

    def __init__(
        self,
        driver: Driver,
        llm: Any,
        embedder: Any,
        settings: Settings | None = None,
        schema: dict | None = None,
    ) -> None:
        self.driver = driver
        self.llm = llm
        self.embedder = embedder
        self.settings = settings or get_settings()
        self.schema = schema or {
            "node_types": DEFAULT_NODE_TYPES,
            "relationship_types": DEFAULT_RELATIONSHIP_TYPES,
            "patterns": DEFAULT_PATTERNS,
        }

    async def extract_chunks(self, chunks: list[Chunk], concurrency: int = 4) -> dict[str, int]:
        """Run extraction over chunks. Returns counts: {entities, relationships, mentions}."""
        from neo4j_graphrag.experimental.pipeline.kg_builder import SimpleKGPipeline

        kg = SimpleKGPipeline(
            llm=self.llm,
            driver=self.driver,
            embedder=self.embedder,
            schema=self.schema,
            from_pdf=False,
            neo4j_database=self.settings.neo4j_database,
            on_error="IGNORE",
            perform_entity_resolution=True,
        )

        sem = asyncio.Semaphore(concurrency)
        done = 0
        total = len(chunks)

        async def _one(c: Chunk) -> None:
            nonlocal done
            async with sem:
                try:
                    await kg.run_async(text=c.text)
                    self._link_entities_to_chunk(c)
                except Exception as e:
                    log.warning("kg_extract_failed", chunk_id=c.metadata.get("chunk_id"), error=str(e))
                finally:
                    done += 1
                    if done % 10 == 0 or done == total:
                        log.info("kg_progress", done=done, total=total)

        await asyncio.gather(*[_one(c) for c in chunks])
        return self._count_graph()

    def _link_entities_to_chunk(self, chunk: Chunk) -> None:
        """Connect Entities whose name appears in the chunk text to that chunk via :MENTIONS.

        Approximate: case-insensitive substring match on entity name. Cheap and
        good enough to enable seed-entity → graph traversal at retrieval time.
        """
        with self.driver.session(database=self.settings.neo4j_database) as session:
            session.run(
                """
                MATCH (c:Chunk {chunk_id: $chunk_id})
                CALL {
                  WITH c
                  MATCH (e:__Entity__)
                  WHERE e.name IS NOT NULL
                    AND toLower(c.text) CONTAINS toLower(e.name)
                    AND size(e.name) >= 3
                  MERGE (c)-[:MENTIONS]->(e)
                }
                RETURN c.chunk_id
                """,
                chunk_id=chunk.metadata["chunk_id"],
            )

    def _count_graph(self) -> dict[str, int]:
        with self.driver.session(database=self.settings.neo4j_database) as session:
            row = session.run(
                """
                CALL {
                  MATCH (e:__Entity__) RETURN count(e) AS entities
                }
                CALL {
                  MATCH ()-[r]->() WHERE NOT type(r) IN ['HAS_CHUNK','MENTIONS']
                  RETURN count(r) AS rels
                }
                CALL {
                  MATCH (:Chunk)-[m:MENTIONS]->() RETURN count(m) AS mentions
                }
                RETURN entities, rels, mentions
                """
            ).single()
            return {"entities": int(row["entities"]), "relationships": int(row["rels"]), "mentions": int(row["mentions"])}
