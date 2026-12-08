"""Configuração do Serviço de Alertas, lida de variáveis de ambiente."""

import json
import os
from dataclasses import dataclass, field

from app.contrato import Agravo

LIMIARES_PADRAO = {"dengue": 50, "chikungunya": 30, "sindrome_gripal": 80}


def ler_limiares(texto: str | None) -> dict[Agravo, int]:
    """Converte o JSON de LIMIARES; vazio ou ausente usa LIMIARES_PADRAO.

    Falha na partida (e não durante o consumo) se o valor for inválido.
    """
    bruto = json.loads(texto) if texto and texto.strip() else LIMIARES_PADRAO
    if not isinstance(bruto, dict):
        raise ValueError("LIMIARES deve ser um objeto JSON, por exemplo {\"dengue\": 50}")
    limiares = {}
    for agravo, limiar in bruto.items():
        if not isinstance(limiar, int) or isinstance(limiar, bool) or limiar < 1:
            raise ValueError(f"limiar de {agravo!r} deve ser um inteiro positivo")
        limiares[Agravo(agravo)] = limiar
    return limiares


@dataclass(frozen=True)
class Config:
    nome_servico: str = "alerts"
    nivel_log: str = "INFO"
    rabbitmq_url: str = "amqp://alertasus:alertasus@rabbitmq:5672/"
    database_url: str = "postgresql://alertasus:alertasus@postgres:5432/alertasus"
    # Filas declaradas em infra/rabbitmq/definitions.json (ADR 0007).
    fila: str = "alertas.notificacoes"
    fila_retry: str = "alertas.retry"
    fila_dlq: str = "alertas.dlq"
    prefetch: int = 20
    # Tentativas de processamento antes da DLQ. Cada falha custa até
    # pool_timeout_s esperando uma conexão mais o TTL de 5 s da fila de retry:
    # 5 tentativas toleram cerca de 40 s de banco fora do ar.
    max_tentativas: int = 5
    limiares: dict[Agravo, int] = field(
        default_factory=lambda: ler_limiares(None)
    )
    pool_max: int = 10
    # Espera máxima por uma conexão do pool. Curta, para o evento seguir para a
    # fila de retry em vez de ficar preso no consumidor sem ack.
    pool_timeout_s: float = 5.0
    conexao_tentativas: int = 30
    conexao_intervalo_s: float = 2.0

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
            limiares=ler_limiares(os.getenv("LIMIARES")),
            pool_max=int(os.getenv("POOL_MAX", cls.pool_max)),
            pool_timeout_s=float(os.getenv("POOL_TIMEOUT_S", cls.pool_timeout_s)),
            conexao_tentativas=int(
                os.getenv("CONEXAO_TENTATIVAS", cls.conexao_tentativas)
            ),
            conexao_intervalo_s=float(
                os.getenv("CONEXAO_INTERVALO_S", cls.conexao_intervalo_s)
            ),
        )
