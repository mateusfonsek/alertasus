"""Configuração do Serviço de Agregação, lida de variáveis de ambiente."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    nome_servico: str = "aggregation"
    nivel_log: str = "INFO"
    rabbitmq_url: str = "amqp://alertasus:alertasus@rabbitmq:5672/"
    database_url: str = "postgresql://alertasus:alertasus@postgres:5432/alertasus"
    # Filas declaradas em infra/rabbitmq/definitions.json (ADR 0007).
    fila: str = "agregacao.notificacoes"
    fila_retry: str = "agregacao.retry"
    fila_dlq: str = "agregacao.dlq"
    prefetch: int = 50
    # Mesmo critério dos Alertas: cada falha custa até pool_timeout_s mais o TTL
    # de 5 s da fila de retry; 5 tentativas toleram cerca de 40 s de banco fora.
    max_tentativas: int = 5
    pool_max: int = 10
    pool_timeout_s: float = 5.0
    conexao_tentativas: int = 30
    conexao_intervalo_s: float = 2.0
    # Intervalo entre os refreshes das Materialized Views (ADR 0008). Alinhado ao
    # TTL de 5 s do cache da Consulta: o painel fica no máximo ~8 s defasado.
    refresh_intervalo_s: float = 3.0
    # Limite de casos marcados como visíveis por refresh (protege a memória sob carga).
    refresh_lote_max: int = 50_000

    @classmethod
    def do_ambiente(cls) -> "Config":
        return cls(
            nome_servico=os.getenv("SERVICE_NAME", cls.nome_servico),
            nivel_log=os.getenv("LOG_LEVEL", cls.nivel_log),
            rabbitmq_url=os.getenv("RABBITMQ_URL", cls.rabbitmq_url),
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            fila=os.getenv("FILA", cls.fila),
            fila_retry=os.getenv("FILA_RETRY", cls.fila_retry),
            fila_dlq=os.getenv("FILA_DLQ", cls.fila_dlq),
            prefetch=int(os.getenv("PREFETCH", cls.prefetch)),
            max_tentativas=int(os.getenv("MAX_TENTATIVAS", cls.max_tentativas)),
            pool_max=int(os.getenv("POOL_MAX", cls.pool_max)),
            pool_timeout_s=float(os.getenv("POOL_TIMEOUT_S", cls.pool_timeout_s)),
            conexao_tentativas=int(
                os.getenv("CONEXAO_TENTATIVAS", cls.conexao_tentativas)
            ),
            conexao_intervalo_s=float(
                os.getenv("CONEXAO_INTERVALO_S", cls.conexao_intervalo_s)
            ),
            refresh_intervalo_s=float(
                os.getenv("REFRESH_INTERVALO_S", cls.refresh_intervalo_s)
            ),
            refresh_lote_max=int(os.getenv("REFRESH_LOTE_MAX", cls.refresh_lote_max)),
        )
