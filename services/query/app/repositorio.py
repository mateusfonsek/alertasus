"""Read-only PostgreSQL repository for query endpoints."""

import asyncio
from typing import Any

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from psycopg.rows import dict_row


class RepositorioConsulta:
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
    ) -> "RepositorioConsulta":
        pool = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=tamanho_max,
            timeout=timeout_s,
            open=False,
            check=AsyncConnectionPool.check_connection,
            kwargs={"row_factory": dict_row},
        )
        await pool.open()
        repositorio = cls(pool)
        for tentativa in range(1, tentativas + 1):
            try:
                if await repositorio.pronto():
                    return repositorio
                raise psycopg.OperationalError("PostgreSQL não está pronto")
            except (psycopg.Error, PoolTimeout, OSError):
                if tentativa == tentativas:
                    await pool.close()
                    raise
                await asyncio.sleep(intervalo_s)
        return repositorio

    async def casos_semanais(
        self,
        agravo: str | None,
        municipio: str | None,
        bairro: str | None,
        se_de: str | None,
        se_ate: str | None,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT semana_epidemiologica AS semana,
                   agravo,
                   municipio_ibge,
                   bairro,
                   count(*)::integer AS total
            FROM casos
            WHERE (%s::text IS NULL OR agravo = %s)
              AND (%s::char(7) IS NULL OR municipio_ibge = %s)
              AND (%s::text IS NULL OR bairro = %s)
              AND (%s::char(7) IS NULL OR semana_epidemiologica >= %s)
              AND (%s::char(7) IS NULL OR semana_epidemiologica <= %s)
            GROUP BY semana_epidemiologica, agravo, municipio_ibge, bairro
            ORDER BY semana_epidemiologica, municipio_ibge, bairro
        """
        params = (
            agravo,
            agravo,
            municipio,
            municipio,
            bairro,
            bairro,
            se_de,
            se_de,
            se_ate,
            se_ate,
        )
        async with self._pool.connection() as conexao:
            cursor = await conexao.execute(sql, params)
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def ranking(
        self, agravo: str | None, municipio: str | None, semana: str | None
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT municipio_ibge,
                   bairro,
                   count(*)::integer AS total
            FROM casos
            WHERE (%s::text IS NULL OR agravo = %s)
              AND (%s::char(7) IS NULL OR municipio_ibge = %s)
              AND (%s::char(7) IS NULL OR semana_epidemiologica = %s)
            GROUP BY municipio_ibge, bairro
            ORDER BY total DESC, municipio_ibge, bairro
        """
        params = (
            agravo,
            agravo,
            municipio,
            municipio,
            semana,
            semana,
        )
        async with self._pool.connection() as conexao:
            cursor = await conexao.execute(sql, params)
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def alertas(
        self,
        agravo: str | None,
        municipio: str | None,
        desde: str | None,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT id, agravo, municipio_ibge, bairro, semana,
                   total_no_disparo, limiar, disparado_em
            FROM alertas
            WHERE (%s::text IS NULL OR agravo = %s)
              AND (%s::char(7) IS NULL OR municipio_ibge = %s)
              AND (%s::timestamptz IS NULL OR disparado_em >= %s::timestamptz)
            ORDER BY disparado_em DESC, id DESC
        """
        params = (
            agravo,
            agravo,
            municipio,
            municipio,
            desde,
            desde,
        )
        async with self._pool.connection() as conexao:
            cursor = await conexao.execute(sql, params)
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def pronto(self) -> bool:
        try:
            async with self._pool.connection(timeout=2) as conexao:
                await conexao.execute("SELECT 1")
            return True
        except (psycopg.Error, PoolTimeout, OSError):
            return False

    async def fechar(self) -> None:
        await self._pool.close()
