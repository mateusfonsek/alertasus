"""Persistência do Serviço de Alertas no PostgreSQL."""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.contrato import EventoNotificacao

log = logging.getLogger("alertasus.alertas.repositorio")

ESQUEMA = Path(__file__).with_name("esquema.sql").read_text(encoding="utf-8")
# Chave da trava consultiva que serializa a criação das tabelas entre réplicas.
TRAVA_ESQUEMA = 20_261_207

SQL_INBOX = """
    INSERT INTO alertas_processadas (notificacao_id) VALUES (%s)
    ON CONFLICT (notificacao_id) DO NOTHING
"""
SQL_CONTAGEM = """
    INSERT INTO alertas_contagem (agravo, municipio_ibge, bairro, semana, total)
    VALUES (%s, %s, %s, %s, 1)
    ON CONFLICT (agravo, municipio_ibge, bairro, semana)
    DO UPDATE SET total = alertas_contagem.total + 1, atualizado_em = now()
    RETURNING total
"""
SQL_ALERTA = """
    INSERT INTO alertas
        (agravo, municipio_ibge, bairro, semana, total_no_disparo, limiar)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (agravo, municipio_ibge, bairro, semana) DO NOTHING
"""


@dataclass(frozen=True)
class Registro:
    """Efeito de um evento: descartado como reenvio ou contado."""

    duplicada: bool
    total: int = 0
    alerta_disparado: bool = False


class RepositorioAlertas:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    @classmethod
    async def conectar(
        cls,
        url: str,
        tamanho_max: int,
        timeout_s: float,
        tentativas: int,
        intervalo_s: float,
    ) -> "RepositorioAlertas":
        """Abre o pool e cria as tabelas, com novas tentativas na partida."""
        # check: descarta conexões quebradas (ex.: PostgreSQL reiniciado) antes do uso.
        pool = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=tamanho_max,
            timeout=timeout_s,
            open=False,
            check=AsyncConnectionPool.check_connection,
        )
        await pool.open()
        repositorio = cls(pool)
        for tentativa in range(1, tentativas + 1):
            try:
                await repositorio.aplicar_esquema()
                break
            except (psycopg.OperationalError, PoolTimeout) as erro:
                if tentativa == tentativas:
                    await pool.close()
                    raise
                log.warning(
                    "PostgreSQL indisponível; nova tentativa",
                    extra={"contexto": {"tentativa": tentativa, "erro": str(erro)}},
                )
                await asyncio.sleep(intervalo_s)
        return repositorio

    async def aplicar_esquema(self) -> None:
        async with self._pool.connection() as conexao:
            await conexao.execute("SELECT pg_advisory_xact_lock(%s)", (TRAVA_ESQUEMA,))
            await conexao.execute(ESQUEMA)

    async def registrar(
        self, evento: EventoNotificacao, limiar: int | None
    ) -> Registro:
        """Inbox, contagem e alerta em uma única transação.

        Se o notificacao_id já foi processado, nada muda (reenvio ou redelivery).
        O pool confirma a transação ao sair do bloco, ou a desfaz em caso de erro.
        """
        regiao = (
            evento.agravo.value,
            evento.municipio_ibge,
            evento.bairro,
            evento.semana_epidemiologica,
        )
        async with self._pool.connection() as conexao:
            cursor = await conexao.execute(SQL_INBOX, (evento.notificacao_id,))
            if cursor.rowcount == 0:
                return Registro(duplicada=True)

            cursor = await conexao.execute(SQL_CONTAGEM, regiao)
            (total,) = await cursor.fetchone()

            disparado = False
            if limiar is not None and total >= limiar:
                cursor = await conexao.execute(SQL_ALERTA, (*regiao, total, limiar))
                disparado = cursor.rowcount == 1
            return Registro(duplicada=False, total=total, alerta_disparado=disparado)

    async def pronto(self) -> bool:
        try:
            async with self._pool.connection(timeout=2) as conexao:
                await conexao.execute("SELECT 1")
            return True
        except (psycopg.Error, PoolTimeout, OSError):
            return False

    async def fechar(self) -> None:
        await self._pool.close()
