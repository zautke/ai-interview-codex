"""RAGAS evaluation: faithfulness, answer relevancy, context precision/recall.

The CI gate is in tests/eval/test_quality_gates.py. This module is a thin
wrapper so the same call works from a script, a notebook, or the test.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from graph_rag.eval.datasets import GOLDEN_QA, GoldenQA
from graph_rag.generation.pipeline import GraphRAGPipeline


@dataclass
class RagasReport:
    faithfulness: float
    answer_relevancy: float
    context_precision: float
    context_recall: float
    n: int
    raw: Any = None

    def passes(self, *, faithfulness: float = 0.85, context_precision: float = 0.80) -> bool:
        return self.faithfulness >= faithfulness and self.context_precision >= context_precision


async def _collect(pipeline: GraphRAGPipeline, qa: list[GoldenQA]) -> dict[str, list]:
    questions, answers, contexts, ground_truths = [], [], [], []
    for item in qa:
        result = await pipeline.aquery(item.question)
        questions.append(item.question)
        answers.append(result.answer)
        contexts.append([c.text for c in result.citations])
        ground_truths.append(item.ground_truth)
    return {
        "question": questions,
        "answer": answers,
        "contexts": contexts,
        "ground_truth": ground_truths,
    }


def evaluate_pipeline(
    pipeline: GraphRAGPipeline,
    qa: list[GoldenQA] | None = None,
) -> RagasReport:
    """Run RAGAS metrics. Requires `pip install -e .[eval]` (ragas + datasets)."""
    from datasets import Dataset
    from ragas import evaluate
    from ragas.metrics import (
        answer_relevancy,
        context_precision,
        context_recall,
        faithfulness,
    )

    qa = qa or GOLDEN_QA
    rows = asyncio.run(_collect(pipeline, qa))
    ds = Dataset.from_dict(rows)
    result = evaluate(
        ds,
        metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
    )
    scores = result.to_pandas().mean(numeric_only=True).to_dict()
    return RagasReport(
        faithfulness=float(scores.get("faithfulness", 0.0)),
        answer_relevancy=float(scores.get("answer_relevancy", 0.0)),
        context_precision=float(scores.get("context_precision", 0.0)),
        context_recall=float(scores.get("context_recall", 0.0)),
        n=len(qa),
        raw=result,
    )
