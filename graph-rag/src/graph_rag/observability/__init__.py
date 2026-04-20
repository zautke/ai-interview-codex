"""Observability: Prometheus metrics + structlog + optional OpenTelemetry."""
from graph_rag.observability.monitor import configure_logging, metrics

__all__ = ["metrics", "configure_logging"]
