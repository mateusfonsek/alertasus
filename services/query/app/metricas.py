"""Prometheus metrics for the query service."""

from prometheus_client import Counter, Histogram

CACHE = Counter(
    "alertasus_consulta_cache_total",
    "Consultas atendidas pelo cache, por resultado.",
    ["resultado"],
)
for resultado in ("hit", "miss", "erro"):
    CACHE.labels(resultado)

REQUISICOES_SEGUNDOS = Histogram(
    "http_request_duration_seconds",
    "Duracao das requisicoes HTTP.",
    ["method", "route", "status"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2.5, 5),
)
