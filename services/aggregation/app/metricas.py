"""Métricas Prometheus do Serviço de Agregação (expostas em GET /metrics).

Os nomes dos contadores de eventos são os mesmos do Serviço de Alertas; o
Prometheus distingue os dois pelo rótulo job.
"""

from prometheus_client import Counter, Gauge, Histogram

# ok: gravado em casos; duplicada: notificacao_id já gravado (descartado);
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

PROCESSAMENTO_SEGUNDOS = Histogram(
    "alertasus_processamento_duracao_segundos",
    "Tempo para processar um evento, do recebimento ao ack.",
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)

# Critério T2: do envio pela unidade (enviado_em) até o fim do refresh em que o
# caso passou a aparecer nas Materialized Views. Meta: p95 <= 10 s.
ATRASO_FIM_A_FIM = Histogram(
    "atraso_fim_a_fim_segundos",
    "Atraso entre o envio da notificação e o caso aparecer nas views.",
    buckets=(0.5, 1, 2, 3, 4, 5, 6, 7.5, 10, 15, 20, 30, 60, 120, 300),
)

REFRESH_SEGUNDOS = Histogram(
    "alertasus_refresh_views_duracao_segundos",
    "Duração do refresh das duas Materialized Views.",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)

# ok: views atualizadas; ignorado: outra réplica detinha a trava; erro: falhou.
REFRESH = Counter(
    "alertasus_refresh_views_total",
    "Execuções do refresh das Materialized Views, por resultado.",
    ["resultado"],
)
for _resultado in ("ok", "ignorado", "erro"):
    REFRESH.labels(_resultado)

ULTIMO_REFRESH = Gauge(
    "alertasus_refresh_views_ultimo_sucesso_timestamp",
    "Momento (epoch) do último refresh bem-sucedido das views.",
)
