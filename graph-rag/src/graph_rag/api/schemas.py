"""Pydantic request/response schemas for the FastAPI service."""
from __future__ import annotations

from pydantic import BaseModel, Field

from graph_rag.config import RouterMode


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    mode: RouterMode | None = None


class CitationOut(BaseModel):
    chunk_id: str
    text: str
    score: float
    source: str


class QueryResponse(BaseModel):
    answer: str
    mode: str
    citations: list[CitationOut]
    cache_level: str | None = None
    latency_ms: float = 0.0
    fused_count: int = 0
    channels_used: list[str] = []


class IngestRequest(BaseModel):
    roots: list[str] = Field(..., min_length=1)
    extensions: list[str] | None = None


class IngestResponse(BaseModel):
    job_id: str
    status: str
    roots: list[str]


class JobStatus(BaseModel):
    job_id: str
    status: str
    documents: int = 0
    chunks: int = 0
    entities: int = 0
    relationships: int = 0
    error: str | None = None


class HealthResponse(BaseModel):
    status: str
    neo4j: bool
    redis: bool
