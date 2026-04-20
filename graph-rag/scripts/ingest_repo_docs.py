"""Ingest one or more directories (or files) of Markdown/PDF/HTML/text docs.

Usage:
    python scripts/ingest_repo_docs.py --corpus ../gen-ai ../system-design

Pipeline: load → chunk → embed → write Chunks + vectors → run KG extraction
(SimpleKGPipeline) → link entities back to chunks via :MENTIONS edges.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import structlog
from neo4j import GraphDatabase

from graph_rag.config import get_settings
from graph_rag.ingestion.chunking import ProductionChunker
from graph_rag.ingestion.kg_pipeline import KnowledgeGraphBuilder
from graph_rag.ingestion.loaders import load_corpus
from graph_rag.ingestion.vector_index import ensure_indexes, write_chunks
from graph_rag.observability.monitor import configure_logging, metrics
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm

log = structlog.get_logger(__name__)


async def _run(corpus: list[Path], extensions: tuple[str, ...], skip_chunks: bool = False, limit: int | None = None) -> None:
    s = get_settings()
    driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    try:
        ensure_indexes(driver, s)

        chunker = ProductionChunker()
        if skip_chunks:
            # Rehydrate chunks from Neo4j for KG-only pass.
            from graph_rag.ingestion.chunking import Chunk  # local import to keep imports tidy

            with driver.session(database=s.neo4j_database) as sess:
                rows = sess.run(
                    "MATCH (d:Document)-[:HAS_CHUNK]->(c:Chunk) RETURN c.chunk_id AS chunk_id, c.text AS text, c.chunk_index AS chunk_index, d.doc_id AS doc_id, d.title AS title, d.source AS source, d.doc_type AS doc_type ORDER BY d.doc_id, c.chunk_index"
                ).data()
            chunks = [
                Chunk(
                    text=r["text"],
                    metadata={
                        "chunk_id": r["chunk_id"],
                        "doc_id": r["doc_id"],
                        "chunk_index": r["chunk_index"],
                        "title": r["title"] or "",
                        "source": r["source"] or "",
                        "doc_type": r["doc_type"] or "text",
                    },
                )
                for r in rows
            ]
            log.info("rehydrated", chunks=len(chunks))
            n = len(chunks)
        else:
            docs = load_corpus(corpus, extensions=extensions)
            log.info("loaded", count=len(docs))
            if not docs:
                print("No documents matched.")
                return
            chunks = chunker.chunk_corpus(docs)
            log.info("chunked", chunks=len(chunks))

            embedder_pre = build_embedder(s)
            sem = asyncio.Semaphore(8)

            async def _embed(text: str) -> list[float]:
                async with sem:
                    return await embedder_pre.async_embed_query(text)

            embeddings = await asyncio.gather(*[_embed(c.text) for c in chunks])
            n = write_chunks(driver, chunks, embeddings, s)
            metrics.ingestion_chunks_total.inc(n)
            log.info("wrote_chunks", chunks=n)

        if limit is not None:
            chunks = chunks[:limit]
            log.info("kg_limit_applied", kg_chunks=len(chunks))

        embedder = build_embedder(s)
        llm = build_llm(s)
        kg = KnowledgeGraphBuilder(driver, llm, embedder, s)
        counts = await kg.extract_chunks(chunks)
        metrics.ingestion_entities_total.inc(counts.get("entities", 0))
        log.info("kg_built", **counts)

        docs_count = "skip-chunks" if skip_chunks else str(len(docs))
        print(
            f"Ingested {docs_count} docs / {n} chunks → "
            f"{counts.get('entities', 0)} entities, "
            f"{counts.get('relationships', 0)} relationships, "
            f"{counts.get('mentions', 0)} :MENTIONS edges."
        )
    finally:
        driver.close()


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="Ingest a doc corpus into Neo4j.")
    parser.add_argument("--corpus", nargs="*", default=[], help="One or more file or directory paths.")
    parser.add_argument(
        "--ext", nargs="+", default=[".md", ".txt", ".html", ".pdf"],
        help="File extensions to include (default: md txt html pdf).",
    )
    parser.add_argument(
        "--skip-chunks", action="store_true",
        help="Skip loading/chunking/embedding; rehydrate chunks from Neo4j and only run KG extraction.",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Optional cap on the number of chunks processed through KG extraction (useful for trials).",
    )
    args = parser.parse_args()
    if not args.skip_chunks and not args.corpus:
        parser.error("--corpus is required unless --skip-chunks is set.")
    paths = [Path(p).resolve() for p in args.corpus]
    asyncio.run(_run(paths, tuple(args.ext), skip_chunks=args.skip_chunks, limit=args.limit))


if __name__ == "__main__":
    main()
