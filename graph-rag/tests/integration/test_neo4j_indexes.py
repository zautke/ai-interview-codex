"""Integration: bootstrap indexes + write/read chunks against a live Neo4j.

Skipped unless NEO4J_URI is reachable. Run after `docker compose up -d`.
"""
from __future__ import annotations

import os

import pytest
from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable

from graph_rag.config import Settings
from graph_rag.ingestion.chunking import Chunk
from graph_rag.ingestion.vector_index import ensure_indexes, write_chunks


@pytest.fixture(scope="module")
def driver():
    s = Settings()
    try:
        d = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
        with d.session(database=s.neo4j_database) as sess:
            sess.run("RETURN 1").consume()
    except (ServiceUnavailable, OSError) as e:
        pytest.skip(f"Neo4j not reachable: {e}")
    yield d
    d.close()


@pytest.fixture(scope="module")
def settings():
    # Use a small dim for tests so we don't depend on real embeddings
    return Settings(embeddings_dim=8, neo4j_vector_index="test_chunk_emb", neo4j_fulltext_index="test_chunk_ft")


def test_ensure_indexes_idempotent(driver, settings):
    ensure_indexes(driver, settings)
    ensure_indexes(driver, settings)  # second call must not raise


def test_write_chunks_round_trip(driver, settings):
    ensure_indexes(driver, settings)
    chunks = [
        Chunk(text=f"hello world {i}", metadata={
            "chunk_id": f"itest::chunk::{i}",
            "doc_id": "itest-doc",
            "chunk_index": i,
            "title": "itest",
            "source": "test",
            "doc_type": "txt",
        })
        for i in range(3)
    ]
    embs = [[float(i)] * settings.embeddings_dim for i in range(3)]
    n = write_chunks(driver, chunks, embs, settings)
    assert n == 3

    with driver.session(database=settings.neo4j_database) as s:
        rows = s.run("MATCH (c:Chunk) WHERE c.chunk_id STARTS WITH 'itest::' RETURN count(c) AS n").single()
        assert rows["n"] == 3
        # cleanup
        s.run("MATCH (c:Chunk) WHERE c.chunk_id STARTS WITH 'itest::' DETACH DELETE c").consume()
        s.run("MATCH (d:Document {doc_id: 'itest-doc'}) DETACH DELETE d").consume()


def test_write_chunks_validates_alignment(driver, settings):
    ensure_indexes(driver, settings)
    with pytest.raises(ValueError, match="align"):
        write_chunks(driver, [
            Chunk(text="x", metadata={"chunk_id": "x", "doc_id": "x"}),
        ], [[0.0] * settings.embeddings_dim, [0.0] * settings.embeddings_dim], settings)
