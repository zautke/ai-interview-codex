"""Golden QA pairs derived from the repo's own production-rag-systems-guide.md.

The pipeline-under-test must have ingested ../gen-ai/*.md before running.
Ground-truth answers are short and grounded in concrete claims from the guide.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GoldenQA:
    question: str
    ground_truth: str
    expected_topics: tuple[str, ...] = ()


GOLDEN_QA: list[GoldenQA] = [
    GoldenQA(
        question="What is reciprocal rank fusion and what is its canonical k value?",
        ground_truth=(
            "Reciprocal Rank Fusion (RRF) combines multiple ranked result lists by summing "
            "1 / (k + rank) across channels. The canonical damping constant is k=60."
        ),
        expected_topics=("rrf", "fusion", "k=60"),
    ),
    GoldenQA(
        question="Why does production RAG often use multi-level caching?",
        ground_truth=(
            "Multi-level caching (L1 exact-match, L2 semantic similarity, L3 partial) returns "
            "answers in 10-50ms instead of 1-2s, dramatically reducing cost and latency."
        ),
        expected_topics=("cache", "L1", "L2", "latency"),
    ),
    GoldenQA(
        question="When should you choose hybrid GraphRAG over pure vector RAG?",
        ground_truth=(
            "Hybrid GraphRAG is preferred for multi-hop questions, relationship reasoning, "
            "and broad thematic queries; pure vector RAG suffices for short factoid lookups."
        ),
        expected_topics=("graph", "multi-hop", "hybrid"),
    ),
    GoldenQA(
        question="What does Reciprocal Rank Fusion need from each input ranking?",
        ground_truth="An ordered list of document identifiers, best-first.",
        expected_topics=("ranking", "ordered"),
    ),
    GoldenQA(
        question="What are the headline failure modes of dual-store RAG architectures?",
        ground_truth=(
            "The dominant failure mode is dual-write inconsistency between vector and graph stores; "
            "this is why single-store designs (e.g. Neo4j with native vector index) are favored in 2026."
        ),
        expected_topics=("dual-write", "consistency", "single store"),
    ),
]
