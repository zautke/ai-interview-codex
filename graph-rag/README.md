# Hybrid GraphRAG (April 2026 SOTA)

Production-ready Hybrid GraphRAG pipeline implementing the architecture outlined in
`../gen-ai/production-rag-systems-guide.md` and augmenting it with the April-2026
state-of-the-art:

- **Neo4j 5.x** as single store: native vector + BM25 full-text + Cypher graph
- **`neo4j-graphrag`** `SimpleKGPipeline` for entity/relation extraction
- **`HybridCypherRetriever`** for vector ⊕ full-text ⊕ one-hop graph traversal
- **LightRAG dual-level retrieval** (local entities + global community themes) — 6,000× token efficiency vs Microsoft GraphRAG 1.0
- **Reciprocal Rank Fusion** (k=60) across channels
- **DRIFT-lite query router** — vector-only / hybrid / graph-first by complexity
- **Cohere rerank-v3.5** default, BGE-reranker-v2-m3 local fallback
- **Redis** L1 exact + L2 semantic cache
- **Pluggable providers** — OpenAI / Anthropic / Voyage / Qwen3 / Nomic / Ollama via env vars

## Quickstart

```bash
cd graph-rag
cp .env.example .env             # add OPENAI_API_KEY (and COHERE_API_KEY for rerank)
docker compose up -d             # neo4j + redis (qdrant optional: --profile qdrant)
pip install -e ".[openai,cohere,ingest,eval,otel,dev]"
python scripts/bootstrap_indexes.py
python scripts/ingest_repo_docs.py --corpus ../gen-ai ../system-design
python scripts/demo_queries.py
```

## API

```bash
uvicorn graph_rag.api.main:app --reload
curl -X POST localhost:8000/query \
  -H 'content-type: application/json' \
  -d '{"question":"Explain hybrid GraphRAG","mode":"auto"}'
```

## Provider matrix (configurable via `.env`)

| Role | Default | Alternatives |
|---|---|---|
| LLM | `openai` / `gpt-4.1` | `anthropic` (claude-sonnet-4.6), `ollama` (llama3.3) |
| Embeddings | `openai` / `text-embedding-3-large` | `voyage` (voyage-3-large), `ollama` (qwen3-embedding-8b, nomic-embed-text-v2) |
| Reranker | `cohere` / `rerank-v3.5` | `bge` (BAAI/bge-reranker-v2-m3), `jina` (jina-reranker-v2), `cross_encoder` (ms-marco-MiniLM-L-6-v2), `none` |

Swap any role at runtime:

```bash
LLM_PROVIDER=anthropic LLM_MODEL=claude-sonnet-4-6 \
EMBEDDINGS_PROVIDER=voyage EMBEDDINGS_MODEL=voyage-3-large EMBEDDINGS_DIM=2048 \
python scripts/demo_queries.py
```

## Architecture

```
Query ──► Cache (L1 exact / L2 semantic)
            │
            ▼
        DRIFT-lite Router ──► one of:
            • vector-only          (simple lookup, sub-300ms)
            • hybrid               (vector ⊕ BM25 ⊕ 1-hop graph; default)
            • graph-first          (multi-hop reasoning)
            • dual-level (LightRAG: local entities ⊕ global themes)
            │
            ▼
        Reciprocal Rank Fusion (k=60)
            │
            ▼
        Reranker (Cohere | BGE | cross-encoder)
            │
            ▼
        Generator (LLM with citation prompt)
            │
            ▼
        Response  +  cache write  +  Prom metrics
```

See `../gen-ai/production-rag-systems-guide.md` for the architectural rationale,
and `notebooks/hybrid_graphrag_walkthrough.ipynb` for a runnable teaching tour.

## Layout

```
graph-rag/
├── src/graph_rag/
│   ├── config.py                   # Pydantic Settings
│   ├── providers/                  # llm / embeddings / rerankers factories
│   ├── ingestion/                  # loaders, chunking, KG pipeline, vector index
│   ├── retrieval/                  # hybrid, dual-level, RRF, rerank, router
│   ├── generation/                 # prompts, robust pipeline
│   ├── cache/                      # Redis L1+L2
│   ├── eval/                       # RAGAS gates + datasets
│   ├── observability/              # metrics, structlog, OTel
│   └── api/                        # FastAPI service
├── scripts/                        # bootstrap, ingest, demo
├── tests/{unit,integration,eval}
└── notebooks/                      # walkthrough
```
