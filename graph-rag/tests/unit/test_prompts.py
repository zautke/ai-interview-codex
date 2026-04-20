"""Prompt assembly with citations."""
from graph_rag.generation.prompts import build_prompt, format_context
from graph_rag.retrieval.hybrid import Candidate


def _cand(i: int, text: str, source: str) -> Candidate:
    return Candidate(
        chunk_id=f"c-{i}", text=text, score=1.0, source="fused",
        metadata={"source": source, "title": f"doc-{i}"},
    )


def test_format_context_numbers_each_chunk():
    cands = [_cand(1, "alpha", "a.md"), _cand(2, "beta", "b.md")]
    out = format_context(cands)
    assert "[1] alpha" in out
    assert "[2] beta" in out
    assert "Source: a.md" in out
    assert "Source: b.md" in out


def test_format_context_truncates_long_chunks():
    long = "x" * 5000
    out = format_context([_cand(1, long, "src.md")], max_chars_per_chunk=100)
    assert "…" in out
    assert out.count("x") == 100


def test_build_prompt_contains_question_and_context():
    prompt = build_prompt("What is X?", [_cand(1, "X is the thing.", "x.md")])
    assert "QUESTION: What is X?" in prompt
    assert "[1] X is the thing." in prompt
    assert "CONTEXT:" in prompt
