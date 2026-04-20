"""Prompt templates with citation formatting.

Ported from gen-ai/production-rag-systems-guide.md:1609-1683.
"""
from __future__ import annotations

from graph_rag.retrieval.hybrid import Candidate

RAG_PROMPT_TEMPLATE = """You are a precise technical assistant. Answer the question using ONLY the provided context.

CONTEXT:
{context}

INSTRUCTIONS:
1. Answer based ONLY on the context. If the context is insufficient, reply exactly: "I don't have enough information to answer that."
2. Cite supporting passages inline using [1], [2], ... matching the bracket numbers in the context.
3. Be concise. Prefer 2-5 sentences unless a list is clearer.
4. If multiple interpretations are valid, briefly note them.

QUESTION: {question}

ANSWER:"""


def format_context(candidates: list[Candidate], max_chars_per_chunk: int = 1200) -> str:
    parts = []
    for i, c in enumerate(candidates, start=1):
        text = c.text if len(c.text) <= max_chars_per_chunk else c.text[:max_chars_per_chunk] + "…"
        source = c.metadata.get("source") or c.metadata.get("title") or c.chunk_id
        parts.append(f"[{i}] {text}\nSource: {source}")
    return "\n\n".join(parts)


def build_prompt(question: str, candidates: list[Candidate]) -> str:
    return RAG_PROMPT_TEMPLATE.format(
        context=format_context(candidates),
        question=question,
    )
