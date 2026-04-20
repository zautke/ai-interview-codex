"""Create Neo4j vector + fulltext indexes and uniqueness constraints.

Run once after `docker compose up -d`. Idempotent.
"""
from __future__ import annotations

from neo4j import GraphDatabase

from graph_rag.config import get_settings
from graph_rag.ingestion.vector_index import ensure_indexes
from graph_rag.observability.monitor import configure_logging


def main() -> None:
    configure_logging()
    s = get_settings()
    driver = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    try:
        ensure_indexes(driver, s)
        print(f"Indexes ready on {s.neo4j_uri} (db={s.neo4j_database}).")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
