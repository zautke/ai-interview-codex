"""ProductionChunker invariants."""
import pytest

from graph_rag.ingestion.chunking import Chunk, ProductionChunker
from graph_rag.ingestion.loaders import RawDocument


def _doc(text: str) -> RawDocument:
    return RawDocument(text=text, metadata={"doc_id": "doc-1", "title": "t", "source": "s"})


def test_empty_text_yields_no_chunks():
    chunker = ProductionChunker(chunk_tokens=128, overlap_tokens=16)
    assert chunker.chunk_document(_doc("")) == []


def test_chunks_carry_required_metadata():
    chunker = ProductionChunker(chunk_tokens=64, overlap_tokens=8)
    text = " ".join([f"Sentence number {i}." for i in range(50)])
    chunks = chunker.chunk_document(_doc(text))
    assert chunks
    for i, c in enumerate(chunks):
        assert isinstance(c, Chunk)
        assert c.metadata["doc_id"] == "doc-1"
        assert c.metadata["chunk_id"] == f"doc-1::chunk::{i}"
        assert c.metadata["chunk_index"] == i
        assert c.metadata["total_chunks"] == len(chunks)
        assert c.metadata["chunk_tokens"] > 0


def test_overlap_must_be_smaller_than_budget():
    with pytest.raises(ValueError):
        ProductionChunker(chunk_tokens=100, overlap_tokens=100)


def test_chunk_corpus_concatenates():
    chunker = ProductionChunker(chunk_tokens=64, overlap_tokens=8)
    docs = [_doc("First. Second. Third."), _doc("Fourth. Fifth.")]
    docs[1].metadata["doc_id"] = "doc-2"
    chunks = chunker.chunk_corpus(docs)
    doc_ids = {c.metadata["doc_id"] for c in chunks}
    assert doc_ids == {"doc-1", "doc-2"}
