"""Live demo runner — narrates each capability with ANSI color and pauses.

Usage:
    python scripts/live_demo.py                    # full walkthrough, pauses between sections
    python scripts/live_demo.py --no-pause         # auto-advance (good for tee → log)
    python scripts/live_demo.py --section query    # run only one section

Sections (in order):
    intro       — banner + stack health
    graph       — Neo4j entity/chunk counts + sample entities
    modes       — same question, 4 retrieval modes side-by-side
    cache       — L1 exact + L2 semantic cache hit demo
    api         — curl /health, /metrics, /query, /ingest
    failure     — stop neo4j → /health degrades → restart
    swap        — provider factory dry-run with missing key
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import subprocess
import sys
import textwrap
import time
from typing import Any

import httpx
from neo4j import GraphDatabase

from graph_rag.cache.rag_cache import RAGCache
from graph_rag.config import RouterMode, get_settings, reset_settings
from graph_rag.generation.pipeline import GraphRAGPipeline
from graph_rag.observability.monitor import configure_logging
from graph_rag.providers.embeddings import build_embedder
from graph_rag.providers.llm import build_llm
from graph_rag.providers.rerankers import build_reranker


C = {
    "reset": "\033[0m",
    "bold":  "\033[1m",
    "dim":   "\033[2m",
    "cyan":  "\033[36m",
    "green": "\033[32m",
    "yellow":"\033[33m",
    "red":   "\033[31m",
    "magenta":"\033[35m",
    "blue":  "\033[34m",
    "gray":  "\033[90m",
}

API = os.environ.get("DEMO_API", "http://127.0.0.1:8001")
PAUSE = True


def banner(text: str, color: str = "cyan") -> None:
    bar = "═" * 78
    print(f"\n{C[color]}{C['bold']}{bar}\n  {text}\n{bar}{C['reset']}\n")


def step(text: str) -> None:
    print(f"{C['yellow']}▸ {text}{C['reset']}")


def ok(text: str) -> None:
    print(f"{C['green']}✓ {text}{C['reset']}")


def info(text: str) -> None:
    print(f"{C['gray']}{text}{C['reset']}")


def cmd(line: str) -> None:
    print(f"{C['blue']}$ {line}{C['reset']}")


def pause(label: str = "press Enter to continue") -> None:
    if not PAUSE:
        return
    try:
        input(f"\n{C['dim']}─── {label} ───{C['reset']}")
    except (EOFError, KeyboardInterrupt):
        sys.exit(0)


def section_intro() -> None:
    banner("graph-rag — Hybrid GraphRAG live demo", "cyan")
    print(textwrap.dedent("""\
        Stack components:
          • Neo4j 5.24-community (APOC + GDS) — entity graph + native vector + fulltext
          • Redis 7                            — L1 exact + L2 semantic response cache
          • FastAPI (uvicorn)                  — /health /metrics /query /ingest
          • OpenAI gpt-4.1 + text-embedding-3-small (1536d, fits Neo4j 5.24 cap)

        Retrieval channels (RRF-fused, k=60):
          1. vector       (HNSW cosine over chunk embeddings)
          2. fulltext     (BM25 over chunk text)
          3. graph        (1-hop traversal from seed entities found in the question)
          4. dual_local   (LightRAG: entity-neighborhood expansion)
          5. dual_global  (LightRAG: theme/community summaries)
    """))
    step("Stack health:")
    cmd(f"curl -s {API}/health")
    r = httpx.get(f"{API}/health", timeout=5).json()
    print(f"  {json.dumps(r)}")
    if r.get("status") != "ok":
        print(f"{C['red']}stack not ok — bring up docker compose first{C['reset']}")
        sys.exit(1)
    pause()


def section_graph() -> None:
    banner("§1  Knowledge graph state", "magenta")
    s = get_settings()
    drv = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    with drv.session(database=s.neo4j_database) as ses:
        counts = ses.run("""
            MATCH (d:Document) WITH count(d) AS docs
            MATCH (c:Chunk) WITH docs, count(c) AS chunks
            MATCH (e:__Entity__) WITH docs, chunks, count(e) AS entities
            MATCH ()-[r:MENTIONS]->() WITH docs, chunks, entities, count(r) AS mentions
            MATCH ()-[r2]->() WHERE NOT type(r2) IN ['HAS_CHUNK','MENTIONS']
            RETURN docs, chunks, entities, mentions, count(r2) AS rels
        """).single()
        step("Counts:")
        print(f"  documents  : {C['bold']}{counts['docs']}{C['reset']}")
        print(f"  chunks     : {C['bold']}{counts['chunks']}{C['reset']}")
        print(f"  entities   : {C['bold']}{counts['entities']}{C['reset']}")
        print(f"  relations  : {C['bold']}{counts['rels']}{C['reset']} (typed, e.g. WORKS_FOR/USES/RELATED_TO)")
        print(f"  :MENTIONS  : {C['bold']}{counts['mentions']}{C['reset']} (chunk → entity links)")

        step("Sample entities (top 8 by mention frequency):")
        rows = ses.run("""
            MATCH (c:Chunk)-[:MENTIONS]->(e:__Entity__)
            WHERE e.name IS NOT NULL
            RETURN e.name AS name, labels(e) AS labels, count(c) AS mentions
            ORDER BY mentions DESC LIMIT 8
        """).data()
        for row in rows:
            label = next((l for l in row["labels"] if l != "__Entity__"), "Entity")
            print(f"  {C['cyan']}{label:<14}{C['reset']} {row['name'][:40]:<42} mentions={row['mentions']}")

        step("Browser inspection (visit while demo runs):")
        print(f"  {C['blue']}http://localhost:7475{C['reset']}  (neo4j/graphrag-dev)")
        print(f"  query:   MATCH p=(c:Chunk)-[:MENTIONS]->(e:__Entity__)-[r]->() RETURN p LIMIT 50")
    drv.close()
    pause()


async def section_modes() -> None:
    banner("§2  Side-by-side: same question, 4 retrieval modes", "green")
    question = "How does GraphRAG differ from vector RAG and when does +35% accuracy hold?"
    print(f"  Q: {C['bold']}{question}{C['reset']}\n")

    # Build pipeline directly (not via API) so we can show channel detail per mode.
    s = get_settings()
    drv = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    pipe = GraphRAGPipeline(
        driver=drv,
        embedder=build_embedder(s),
        llm=build_llm(s),
        reranker=build_reranker(s),
        settings=s,
        cache=None,  # disable cache so each mode runs fresh
    )

    rows = []
    for mode in ("vector", "hybrid", "graph", "dual_level"):
        step(f"mode = {C['bold']}{mode}{C['reset']}")
        try:
            ans = await pipe.aquery(question, mode_override=mode)
            preview = ans.answer.replace("\n", " ")[:240]
            print(f"  channels  : {ans.channels_used}")
            print(f"  fused     : {ans.fused_count}")
            print(f"  latency   : {ans.latency_ms:.0f} ms")
            print(f"  citations : {len(ans.citations)}")
            print(f"  answer    : {C['gray']}{preview}…{C['reset']}\n")
            rows.append((mode, ans.latency_ms, len(ans.citations), ans.fused_count, ans.channels_used))
        except Exception as e:
            print(f"  {C['red']}error: {e}{C['reset']}\n")
    drv.close()

    step("Comparison table:")
    print(f"  {'mode':<12} {'latency':>9} {'cites':>6} {'fused':>6}  channels")
    for m, lat, cites, fused, chs in rows:
        print(f"  {m:<12} {lat:>7.0f}ms {cites:>6} {fused:>6}  {','.join(chs)}")
    pause()


async def section_cache() -> None:
    banner("§3  Cache: L1 exact match + L2 semantic similarity", "yellow")
    s = get_settings()
    cache = RAGCache(settings=s)
    drv = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    embedder = build_embedder(s)
    pipe = GraphRAGPipeline(
        driver=drv,
        embedder=embedder,
        llm=build_llm(s),
        reranker=build_reranker(s),
        settings=s,
        cache=cache,
    )

    step("Flush cache for clean demo")
    cache.client.flushdb()
    ok("redis flushed")

    q1 = "What is reciprocal rank fusion?"
    q2 = "What is RAG?"

    for q in (q1, q2):
        step(f"cold call — {C['bold']}{q}{C['reset']}")
        ans = await pipe.aquery(q, mode_override="vector")
        print(f"  cache_level = {ans.cache_level}   latency = {ans.latency_ms:.0f}ms\n")

    step(f"L1 exact (re-ask identical question): {C['bold']}{q2}{C['reset']}")
    ans = await pipe.aquery(q2, mode_override="vector")
    color = C["green"] if ans.cache_level == "L1_exact" else C["red"]
    print(f"  cache_level = {color}{ans.cache_level}{C['reset']}   latency = {C['bold']}{ans.latency_ms:.1f}ms{C['reset']}\n")

    para = "What is RAG ?"  # whitespace variant — ~0.99 cos
    step(f"L2 semantic (paraphrase): {C['bold']}{para}{C['reset']}")
    ans = await pipe.aquery(para, mode_override="vector")
    color = C["green"] if ans.cache_level == "L2_semantic" else C["red"]
    print(f"  cache_level = {color}{ans.cache_level}{C['reset']}   latency = {C['bold']}{ans.latency_ms:.1f}ms{C['reset']}")
    info(f"  (L2 path runs an embedder roundtrip + Redis cosine scan; cold path runs full retrieval + LLM.)")
    drv.close()
    pause()


def section_api() -> None:
    banner("§4  HTTP API endpoints", "blue")
    step("/health")
    cmd(f"curl -s {API}/health")
    print(f"  {httpx.get(f'{API}/health', timeout=5).text}\n")

    step("/metrics  (Prometheus exposition format)")
    cmd(f"curl -s {API}/metrics | grep ^graphrag_")
    text = httpx.get(f"{API}/metrics", timeout=5).text
    for line in text.splitlines():
        if line.startswith("graphrag_") and not line.startswith("graphrag_") or line.startswith("graphrag_queries") or line.startswith("graphrag_cache") or line.startswith("graphrag_query_latency_ms_count") or line.startswith("graphrag_retrieval_latency_ms_count"):
            print(f"  {line}")
    print()

    step("POST /query")
    body = {"question": "Summarize hybrid GraphRAG in one sentence.", "mode": "hybrid"}
    cmd(f"curl -s -X POST -H 'Content-Type: application/json' -d '{json.dumps(body)}' {API}/query")
    r = httpx.post(f"{API}/query", json=body, timeout=60).json()
    print(f"  mode={r['mode']} latency={r['latency_ms']:.0f}ms citations={len(r['citations'])} channels={r['channels_used']}")
    print(f"  answer: {C['gray']}{r['answer'][:300]}…{C['reset']}\n")

    step("POST /ingest  (background job)")
    info("  Skipping live ingest in this demo to keep runtime short.")
    info("  Pattern:")
    print(f"  {C['dim']}  curl -X POST -d '{{\"roots\":[\"/path/to/docs\"],\"extensions\":[\".md\"]}}' {API}/ingest")
    print(f"    → {{\"job_id\":\"...\",\"status\":\"accepted\"}}")
    print(f"    curl {API}/ingest/<job_id> → {{...,\"status\":\"completed\",\"chunks\":N,\"entities\":K}}{C['reset']}")
    pause()


def section_failure() -> None:
    banner("§5  Failure path: /health degrades when Neo4j down", "red")
    step("Stop neo4j container")
    cmd("docker compose stop neo4j")
    subprocess.run(["docker", "compose", "stop", "neo4j"], capture_output=True, check=True)
    time.sleep(2)
    step("Hit /health (should report degraded, neo4j=false)")
    r = httpx.get(f"{API}/health", timeout=5).json()
    color = C["green"] if r.get("status") == "degraded" else C["red"]
    print(f"  {color}{json.dumps(r)}{C['reset']}\n")

    step("Restart neo4j (cold start ~40-60s with GDS plugin)")
    cmd("docker compose start neo4j")
    subprocess.run(["docker", "compose", "start", "neo4j"], capture_output=True, check=True)
    info("  waiting for healthy…")
    for i in range(30):
        time.sleep(3)
        h = subprocess.run(
            ["docker", "inspect", "--format={{.State.Health.Status}}", "graphrag-neo4j"],
            capture_output=True, text=True,
        ).stdout.strip()
        sys.stdout.write(f"\r  poll {i+1:>2}: {h}     ")
        sys.stdout.flush()
        if h == "healthy":
            break
    print()
    r = httpx.get(f"{API}/health", timeout=5).json()
    print(f"  {C['green']}{json.dumps(r)}{C['reset']}")
    pause()


def section_swap() -> None:
    banner("§6  Provider swap dry-run (env-driven, fail-fast)", "magenta")
    step("Force LLM_PROVIDER=anthropic with no ANTHROPIC_API_KEY")
    cmd("LLM_PROVIDER=anthropic ANTHROPIC_API_KEY= python -c '... build_llm() ...'")
    saved_provider = os.environ.get("LLM_PROVIDER")
    saved_key = os.environ.get("ANTHROPIC_API_KEY")
    try:
        os.environ["LLM_PROVIDER"] = "anthropic"
        os.environ["ANTHROPIC_API_KEY"] = ""
        reset_settings()
        from graph_rag.providers.llm import build_llm
        try:
            build_llm()
            print(f"  {C['red']}UNEXPECTED: no exception raised{C['reset']}")
        except RuntimeError as e:
            print(f"  {C['green']}RuntimeError: {e}{C['reset']}")
    finally:
        if saved_provider is None:
            os.environ.pop("LLM_PROVIDER", None)
        else:
            os.environ["LLM_PROVIDER"] = saved_provider
        if saved_key is None:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        else:
            os.environ["ANTHROPIC_API_KEY"] = saved_key
        reset_settings()
    info("  Same factory pattern works for: openai | anthropic | ollama (LLM)")
    info("                                  openai | voyage | ollama (embeddings)")
    info("                                  cohere | bge | jina | cross_encoder | none (reranker)")
    pause()


SECTIONS: dict[str, Any] = {
    "intro": section_intro,
    "graph": section_graph,
    "modes": section_modes,
    "cache": section_cache,
    "api": section_api,
    "failure": section_failure,
    "swap": section_swap,
}


async def _amain(only: str | None) -> None:
    targets = [only] if only else list(SECTIONS.keys())
    for name in targets:
        fn = SECTIONS[name]
        if inspect.iscoroutinefunction(fn):
            await fn()
        else:
            fn()
    banner("Demo complete.", "green")


def main() -> None:
    global PAUSE
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-pause", action="store_true", help="auto-advance through sections")
    parser.add_argument("--section", choices=list(SECTIONS), default=None, help="run a single section")
    args = parser.parse_args()
    PAUSE = not args.no_pause
    configure_logging()
    asyncio.run(_amain(args.section))


if __name__ == "__main__":
    main()
