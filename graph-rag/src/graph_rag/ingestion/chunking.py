"""Production document chunker.

Ports the ProductionDocumentProcessor pattern from
gen-ai/production-rag-systems-guide.md:1510-1602 onto a dependency-free sentence
splitter so it works whether or not llama_index is installed.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import tiktoken

from graph_rag.ingestion.loaders import RawDocument

_SENT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


@dataclass
class Chunk:
    text: str
    metadata: dict = field(default_factory=dict)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    # Collapse whitespace but preserve paragraph breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_sentences(text: str) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    sentences: list[str] = []
    for para in paragraphs:
        parts = _SENT_RE.split(para)
        for part in parts:
            part = part.strip()
            if part:
                sentences.append(part)
    return sentences


class ProductionChunker:
    """Token-budgeted semantic chunker with overlap and rich metadata."""

    def __init__(self, chunk_tokens: int = 512, overlap_tokens: int = 50, encoding: str = "cl100k_base") -> None:
        if overlap_tokens >= chunk_tokens:
            raise ValueError("overlap_tokens must be smaller than chunk_tokens")
        self.chunk_tokens = chunk_tokens
        self.overlap_tokens = overlap_tokens
        self._enc = tiktoken.get_encoding(encoding)

    def _tok_len(self, s: str) -> int:
        return len(self._enc.encode(s))

    def chunk_document(self, doc: RawDocument) -> list[Chunk]:
        text = _clean(doc.text)
        sentences = _split_sentences(text)
        if not sentences:
            return []

        chunks: list[str] = []
        buf: list[str] = []
        buf_tok = 0
        for sent in sentences:
            stok = self._tok_len(sent)
            if buf_tok + stok > self.chunk_tokens and buf:
                chunks.append(" ".join(buf))
                # build overlap tail
                tail: list[str] = []
                tail_tok = 0
                for s in reversed(buf):
                    t = self._tok_len(s)
                    if tail_tok + t > self.overlap_tokens:
                        break
                    tail.insert(0, s)
                    tail_tok += t
                buf = tail + [sent]
                buf_tok = tail_tok + stok
            else:
                buf.append(sent)
                buf_tok += stok
        if buf:
            chunks.append(" ".join(buf))

        out: list[Chunk] = []
        for i, t in enumerate(chunks):
            meta = dict(doc.metadata)
            meta.update(
                chunk_id=f"{doc.doc_id}::chunk::{i}",
                chunk_index=i,
                total_chunks=len(chunks),
                chunk_tokens=self._tok_len(t),
            )
            out.append(Chunk(text=t, metadata=meta))
        return out

    def chunk_corpus(self, docs: list[RawDocument]) -> list[Chunk]:
        result: list[Chunk] = []
        for d in docs:
            result.extend(self.chunk_document(d))
        return result
