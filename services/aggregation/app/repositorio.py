"""Persistência do Serviço de Agregação no PostgreSQL."""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.contrato import EventoNotificacao
from app.processador import MunicipioInexistente

log = logging.getLogger("alertasus.agregacao.repositorio")

ESQUEMA = Path(__file__).with_name("esquema.sql").read_text(encoding="utf-8")
# Travas consultivas: criação do esquema e refresh das views entre réplicas.
TRAVA_ESQUEMA = 20_261_208
TRAVA_REFRESH = 20_261_209

VIEWS = ("mv_casos_bairro_semana", "mv_casos_municipio_semana")

SQL_CASO = """
    INSERT INTO casos (
        notificacao_id, evento_id, unidade_id, agravo, municipio_ibge, bairro,
        semana_epidemiologica, data_inicio_sintomas, data_notificacao,
        enviado_em, recebido_em
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (notificacao_id) DO NOTHING
"""
# Casos já confirmados que ainda não apareceram nas views. Lidos ANTES do
# refresh: tudo o que está commitado aqui entra no snapshot do refresh.
SQL_PENDENTES = """
    SELECT notificacao_id FROM casos
    WHERE visivel_em IS NULL
    ORDER BY processado_em
    LIMIT %s
"""
SQL_MARCAR_VISIVEIS = """
    UPDATE casos SET visivel_em = clock_timestamp()
    WHERE notificacao_id = ANY(%s) AND visivel_em IS NULL
    RETURNING EXTRACT(EPOCH FROM (visivel_em - enviado_em))::float8
"""


@dataclass(frozen=True)
class ResultadoRefresh:
    """Efeito de um ciclo de refresh. executado=False: outra réplica tinha a trava."""

    executado: bool
    duracao_s: float = 0.0
    atrasos_s: tuple[float, ...] = ()


class RepositorioAgregacao:
    def __init__(self, pool: AsyncConnectionPool, url: str) -> None:
        self._pool = pool
        self._url = url
        self._conexao_refresh: psycopg.AsyncConnection | None = None

    @classmethod
    async def conectar(
        cls,
        url: str,
        tamanho_max: int,
        timeout_s: float,
        tentativas: int,
        intervalo_s: float,
    ) -> "RepositorioAgregacao":
        """Abre o pool e cria tabelas e views, com novas tentativas na partida."""
        pool = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=tamanho_max,
            timeout=timeout_s,
            open=False,
            check=AsyncConnectionPool.check_connection,
        )
        await pool.open()
        repositorio = cls(pool, url)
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

    async def municipios(self) -> frozenset[str]:
        async with self._pool.connection() as conexao:
            cursor = await conexao.execute("SELECT codigo_ibge FROM municipios")
            return frozenset(codigo for (codigo,) in await cursor.fetchall())

    async def gravar_caso(self, evento: EventoNotificacao) -> bool:
        """Grava o caso; False se o notificacao_id já existia (reenvio)."""
        valores = (
            evento.notificacao_id,
            evento.evento_id,
            evento.unidade_id,
            evento.agravo.value,
            evento.municipio_ibge,
            evento.bairro,
            evento.semana_epidemiologica,
            evento.data_inicio_sintomas,
            evento.data_notificacao,
            evento.enviado_em,
            evento.recebido_em,
        )
        try:
            async with self._pool.connection() as conexao:
                cursor = await conexao.execute(SQL_CASO, valores)
                return cursor.rowcount == 1
        except psycopg.errors.ForeignKeyViolation as erro:
            raise MunicipioInexistente(
                f"municipio_ibge {evento.municipio_ibge} recusado pelo banco"
            ) from erro

    async def _conexao_dedicada(self) -> psycopg.AsyncConnection:
        """Conexão própria do refresh, em autocommit e fora do pool.

        A trava de refresh é de sessão; uma conexão do pool poderia voltar ao
        pool ainda com a trava. Recriada se o PostgreSQL reiniciar.
        """
        if self._conexao_refresh is None or self._conexao_refresh.closed:
            self._conexao_refresh = await psycopg.AsyncConnection.connect(
                self._url, autocommit=True, connect_timeout=5
            )
        return self._conexao_refresh

    async def atualizar_views(self, lote_max: int) -> ResultadoRefresh:
        """REFRESH CONCURRENTLY das duas views e registro dos casos que apareceram."""
        conexao = await self._conexao_dedicada()
        try:
            cursor = await conexao.execute(
                "SELECT pg_try_advisory_lock(%s)", (TRAVA_REFRESH,)
            )
            (travou,) = await cursor.fetchone()
            if not travou:
                return ResultadoRefresh(executado=False)
            try:
                cursor = await conexao.execute(SQL_PENDENTES, (lote_max,))
                pendentes = [linha[0] for linha in await cursor.fetchall()]
                inicio = perf_counter()
                for view in VIEWS:
                    await conexao.execute(
                        f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"
                    )
                duracao = perf_counter() - inicio
                atrasos: tuple[float, ...] = ()
                if pendentes:
                    cursor = await conexao.execute(SQL_MARCAR_VISIVEIS, (pendentes,))
                    atrasos = tuple(linha[0] for linha in await cursor.fetchall())
                return ResultadoRefresh(True, duracao, atrasos)
            finally:
                await self._liberar_trava(conexao)
        except psycopg.OperationalError:
            # Conexão perdida: descarta, e o próximo ciclo abre outra.
            await conexao.close()
            raise

    @staticmethod
    async def _liberar_trava(conexao: psycopg.AsyncConnection) -> None:
        """Libera a trava de refresh sem mascarar o erro original.

        Se a conexão caiu, o PostgreSQL já liberou a trava junto com a sessão.
        """
        if conexao.closed or conexao.broken:
            return
        try:
            await conexao.execute("SELECT pg_advisory_unlock(%s)", (TRAVA_REFRESH,))
        except psycopg.OperationalError:
            log.warning("conexão perdida ao liberar a trava de refresh")

    async def pronto(self) -> bool:
        try:
            async with self._pool.connection(timeout=2) as conexao:
                await conexao.execute("SELECT 1")
            return True
        except (psycopg.Error, PoolTimeout, OSError):
            return False

    async def fechar(self) -> None:
        if self._conexao_refresh is not None and not self._conexao_refresh.closed:
            await self._conexao_refresh.close()
        await self._pool.close()
