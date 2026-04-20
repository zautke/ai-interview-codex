"""FastAPI service exposing /ingest, /query, /health, /metrics."""
from graph_rag.api.main import app

__all__ = ["app"]
