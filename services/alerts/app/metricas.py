"""Métricas Prometheus do Serviço de Alertas (expostas em GET /metrics)."""

from prometheus_client import Counter, Histogram

from app.contrato import Agravo

# ok: contado; duplicada: notificacao_id já processado (descartado);
# retry: falha transitória, reenviado à fila de retry; dlq: enviado à DLQ.
RESULTADOS = ("ok", "duplicada", "retry", "dlq")

EVENTOS = Counter(
    "alertasus_eventos_processados_total",
    "Eventos de notificação consumidos, por resultado.",
    ["resultado"],
)
for _resultado in RESULTADOS:
    EVENTOS.labels(_resultado)

DLQ = Counter(
    "alertasus_eventos_dlq_total",
    "Eventos enviados à DLQ, por motivo.",
    ["motivo"],
)

ALERTAS = Counter(
    "alertasus_alertas_disparados_total",
    "Alertas de surto disparados, por agravo.",
    ["agravo"],
)
for _agravo in Agravo:
    ALERTAS.labels(_agravo.value)

PROCESSAMENTO_SEGUNDOS = Histogram(
    "alertasus_processamento_duracao_segundos",
    "Tempo para processar um evento, do recebimento ao ack.",
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
