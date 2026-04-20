"""FastAPI service: /ingest, /query, /health, /metrics.

Wires together the provider factories, ingestion, retrieval, generation, and
cache modules behind a thin HTTP layer. Long-running ingest jobs run in a
BackgroundTasks worker; status is tracked in an in-process dict (sufficient
for single-replica dev — swap for Redis or a proper job queue in prod).
"""
from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import structlog
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, status
from fastapi.responses import PlainTextResponse
from neo4j import GraphDatabase
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from graph_rag.api.schemas import (
    HealthResponse,
    IngestRequest,
    IngestResponse,
    JobStatus,
    QueryRequest,
    QueryResponse,
)
from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import Settings, get_settings
from graph_rag.generation.pipeline import GraphRAGPipeline
from graph_rag.ingestion.chunking import ProductionChunker
from graph_rag.ingestion.kg_pipeline import KnowledgeGraphBuilder
from graph_rag.ingestion.loaders import load_corpus
from graph_rag.ingestion.vector_index import ensure_indexes, write_chunks
from graph_rag.observability.monitor import configure_logging, metrics
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm
from graph_rag.providers.rerankers import build_reranker

log = structlog.get_logger(__name__)


class _AppState:
    settings: Settings
    driver: Any = None
    embedder: Any = None
    llm: Any = None
    reranker: Any = None
    cache: RAGCache | None = None
    pipeline: GraphRAGPipeline | None = None
    jobs: dict[str, JobStatus] = {}


state = _AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    state.settings = get_settings()
    state.driver = GraphDatabase.driver(
        state.settings.neo4j_uri,
        auth=(state.settings.neo4j_username, state.settings.neo4j_password),
    )
    state.embedder = build_embedder(state.settings)
    state.llm = build_llm(state.settings)
    state.reranker = build_reranker(state.settings)
    try:
        state.cache = RAGCache(settings=state.settings)
    except Exception as e:
        log.warning("cache_init_failed", error=str(e))
        state.cache = None
    state.pipeline = GraphRAGPipeline(
        driver=state.driver,
        embedder=state.embedder,
        llm=state.llm,
        reranker=state.reranker,
        settings=state.settings,
        cache=state.cache,
    )
    log.info("api_started", llm=state.settings.llm_provider, embeddings=state.settings.embeddings_provider)
    try:
        yield
    finally:
        if state.driver is not None:
            state.driver.close()


app = FastAPI(
    title="Graph-RAG API",
    description="Hybrid GraphRAG (Neo4j + LightRAG-style dual-level retrieval)",
    version="0.1.0",
    lifespan=lifespan,
)


def get_pipeline() -> GraphRAGPipeline:
    if state.pipeline is None:
        raise HTTPException(status_code=503, detail="Pipeline not initialized")
    return state.pipeline


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    neo4j_ok = False
    redis_ok = False
    try:
        with state.driver.session(database=state.settings.neo4j_database) as s:
            s.run("RETURN 1").consume()
        neo4j_ok = True
    except Exception as e:
        log.warning("health_neo4j_fail", error=str(e))
    if state.cache is not None:
        try:
            state.cache.client.ping()
            redis_ok = True
        except Exception as e:
            log.warning("health_redis_fail", error=str(e))
    return HealthResponse(
        status="ok" if neo4j_ok else "degraded",
        neo4j=neo4j_ok,
        redis=redis_ok,
    )


@app.get("/metrics")
def prometheus_metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)


@app.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest, pipeline: GraphRAGPipeline = Depends(get_pipeline)) -> QueryResponse:
    answer = await pipeline.aquery(req.question, mode_override=req.mode)
    return QueryResponse(
        answer=answer.answer,
        mode=answer.mode,
        citations=[
            {"chunk_id": c.chunk_id or "", "text": c.text, "score": c.score, "source": c.source or ""}
            for c in answer.citations
        ],
        cache_level=answer.cache_level,
        latency_ms=answer.latency_ms,
        fused_count=answer.fused_count,
        channels_used=answer.channels_used,
    )


@app.post("/ingest", response_model=IngestResponse, status_code=status.HTTP_202_ACCEPTED)
def ingest(req: IngestRequest, background: BackgroundTasks) -> IngestResponse:
    job_id = str(uuid.uuid4())
    state.jobs[job_id] = JobStatus(job_id=job_id, status="pending")
    background.add_task(_run_ingest, job_id, req.roots, req.extensions)
    return IngestResponse(job_id=job_id, status="accepted", roots=req.roots)


@app.get("/ingest/{job_id}", response_model=JobStatus)
def ingest_status(job_id: str) -> JobStatus:
    job = state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


def _run_ingest(job_id: str, roots: list[str], extensions: list[str] | None) -> None:
    job = state.jobs[job_id]
    job.status = "running"
    try:
        ensure_indexes(state.driver, state.settings)
        exts = tuple(extensions) if extensions else (".md", ".txt", ".html", ".pdf")
        docs = load_corpus([Path(r) for r in roots], extensions=exts)
        job.documents = len(docs)

        chunker = ProductionChunker()
        all_chunks = chunker.chunk_corpus(docs)
        if not all_chunks:
            job.status = "completed"
            return

        async def _embed_all(texts: list[str]) -> list[list[float]]:
            sem = asyncio.Semaphore(8)
            async def _one(t: str) -> list[float]:
                async with sem:
                    return await state.embedder.async_embed_query(t)
            return await asyncio.gather(*[_one(t) for t in texts])

        embeddings = asyncio.run(_embed_all([c.text for c in all_chunks]))
        n = write_chunks(state.driver, all_chunks, embeddings, state.settings)
        metrics.ingestion_chunks_total.inc(n)
        job.chunks = n

        kg = KnowledgeGraphBuilder(state.driver, state.llm, state.embedder, state.settings)
        counts = asyncio.run(kg.extract_chunks(all_chunks))
        metrics.ingestion_entities_total.inc(counts.get("entities", 0))
        job.entities = counts.get("entities", 0)
        job.relationships = counts.get("relationships", 0)
        job.status = "completed"
    except Exception as e:  # noqa: BLE001
        log.exception("ingest_failed", job_id=job_id)
        job.status = "failed"
        job.error = str(e)
