"""Configuration for the query service."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    nome_servico: str = "query"
    nivel_log: str = "INFO"
    database_url: str = "postgresql://alertasus:alertasus@postgres:5432/alertasus"
    redis_url: str = "redis://redis:6379/0"
    cache_ttl_s: int = 5
    pool_max: int = 10
    pool_timeout_s: float = 5.0
    conexao_tentativas: int = 30
    conexao_intervalo_s: float = 2.0

    @classmethod
    def do_ambiente(cls) -> "Config":
        ttl = int(os.getenv("CACHE_TTL_S", cls.cache_ttl_s))
        if ttl < 1:
            raise ValueError("CACHE_TTL_S deve ser um inteiro positivo")
        return cls(
            nome_servico=os.getenv("SERVICE_NAME", cls.nome_servico),
            nivel_log=os.getenv("LOG_LEVEL", cls.nivel_log),
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            redis_url=os.getenv("REDIS_URL", cls.redis_url),
            cache_ttl_s=ttl,
            pool_max=int(os.getenv("POOL_MAX", cls.pool_max)),
            pool_timeout_s=float(os.getenv("POOL_TIMEOUT_S", cls.pool_timeout_s)),
            conexao_tentativas=int(
                os.getenv("CONEXAO_TENTATIVAS", cls.conexao_tentativas)
            ),
            conexao_intervalo_s=float(
                os.getenv("CONEXAO_INTERVALO_S", cls.conexao_intervalo_s)
            ),
        )
