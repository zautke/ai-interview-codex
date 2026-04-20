"""Prometheus metrics + structlog config.

Mirrors the RAGMonitor outline from gen-ai/production-rag-systems-guide.md:1302+
but materialized as Prometheus counters/histograms (production-ready) rather
than ad-hoc counters.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass

import structlog
from prometheus_client import CollectorRegistry, Counter, Histogram

from graph_rag.config import get_settings


@dataclass
class _Metrics:
    registry: CollectorRegistry
    queries_total: Counter
    cache_hits: Counter
    cache_misses: Counter
    query_latency_ms: Histogram
    retrieval_latency_ms: Histogram
    rerank_latency_ms: Histogram
    generation_latency_ms: Histogram
    ingestion_chunks_total: Counter
    ingestion_entities_total: Counter


def _build_metrics() -> _Metrics:
    reg = CollectorRegistry()
    return _Metrics(
        registry=reg,
        queries_total=Counter("graphrag_queries_total", "RAG queries received", registry=reg),
        cache_hits=Counter("graphrag_cache_hits_total", "Cache hits", ["level"], registry=reg),
        cache_misses=Counter("graphrag_cache_misses_total", "Cache misses", registry=reg),
        query_latency_ms=Histogram(
            "graphrag_query_latency_ms",
            "End-to-end query latency",
            buckets=(10, 50, 100, 250, 500, 1000, 2000, 5000, 10000),
            registry=reg,
        ),
        retrieval_latency_ms=Histogram(
            "graphrag_retrieval_latency_ms", "Retrieval stage latency",
            buckets=(5, 25, 100, 250, 500, 1000, 2500), registry=reg,
        ),
        rerank_latency_ms=Histogram(
            "graphrag_rerank_latency_ms", "Rerank stage latency",
            buckets=(5, 25, 100, 250, 500, 1000), registry=reg,
        ),
        generation_latency_ms=Histogram(
            "graphrag_generation_latency_ms", "LLM generation latency",
            buckets=(50, 250, 500, 1000, 2500, 5000, 10000, 30000), registry=reg,
        ),
        ingestion_chunks_total=Counter("graphrag_ingestion_chunks_total", "Chunks written", registry=reg),
        ingestion_entities_total=Counter("graphrag_ingestion_entities_total", "Entities extracted", registry=reg),
    )


metrics = _build_metrics()


def configure_logging() -> None:
    s = get_settings()
    level = getattr(logging, s.log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )
