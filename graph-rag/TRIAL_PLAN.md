# Live Trial Plan — graph-rag production deploy simulation

**Rules:**
- NO mocks, NO stubs, NO fake providers. Real Neo4j 5.24 in docker, real Redis 7, real OpenAI API.
- Every command + every output line that matters → appended to `TRIAL_LOG.md` with timestamp.
- Each path has a numbered ID. Failures get a `FAIL` row + a `FIX` row + a `RETRY` row.
- A path is GREEN only after a clean re-run with no errors.

## Reranker note
COHERE_API_KEY is not set in this env. Trials run with `RERANKER_PROVIDER=none` (the noop/identity reranker). Cohere/BGE paths are out of scope until keys are added.

## Path matrix

| ID | Path | What's tested | Pass signal |
|----|------|---------------|-------------|
| P0 | Bootstrap env | OrbStack daemon up, `.env` exists, `uv pip install -e '.[openai,ingest,dev]'` succeeds | `python -c "import graph_rag"` exits 0 |
| P1 | Stack up | `docker compose up -d` brings Neo4j + Redis healthy | `nc -z localhost 7687 && nc -z localhost 6379` |
| P2 | Index bootstrap | `python scripts/bootstrap_indexes.py` creates vector + fulltext + constraints | `SHOW INDEXES` returns chunk_embeddings + chunk_fulltext |
| P3 | Unit tests | `pytest tests/unit -q` | exit 0 |
| P4 | Integration tests | `pytest tests/integration -q` against live Neo4j | exit 0 |
| P5 | Ingest | `python scripts/ingest_repo_docs.py --corpus ../gen-ai --ext .md` produces chunks + entities | "Ingested N docs / M chunks → K entities" |
| P6 | Query — vector | `aquery(Q, mode_override="vector")` returns non-empty answer with citations | `len(citations) >= 1`, latency_ms < 30000 |
| P7 | Query — hybrid | same, mode=hybrid, channels include vector + fulltext + graph | `channels_used >= ["vector", "fulltext"]` |
| P8 | Query — graph | same, mode=graph | mode=graph in result |
| P9 | Query — dual_level | same, mode=dual_level | channels include dual_local/dual_global |
| P10 | Cache — L1 exact | second identical query | `cache_level=="L1_exact"` |
| P11 | Cache — L2 semantic | paraphrase of cached query above 0.95 cos | `cache_level=="L2_semantic"` |
| P12 | API — health | `curl /health` while uvicorn running | `{"status":"ok","neo4j":true,"redis":true}` |
| P13 | API — metrics | `curl /metrics` returns prom format | contains `graphrag_queries_total` |
| P14 | API — query | `curl POST /query` | 200, non-empty `answer` |
| P15 | API — ingest | `curl POST /ingest` then poll `/ingest/{job_id}` | terminal status `completed` |
| P16 | Failure path — Neo4j down | stop neo4j, hit /health | `status:"degraded", neo4j:false` |
| P17 | Provider swap dry-run | `LLM_PROVIDER=anthropic` → factory raises clear error if key missing | RuntimeError mentions ANTHROPIC_API_KEY |
| P18 | Demo queries script | `python scripts/demo_queries.py` end-to-end | all 5 queries × 4 modes succeed |

## Out of scope for this run
- RAGAS gates (P19) — needs eval extras + significant runtime; mark SKIPPED with reason.
- Cohere/Voyage/Anthropic real calls — no keys.
- Qdrant — profile-gated, not started.
