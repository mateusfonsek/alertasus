"""Tarefa periódica que atualiza as Materialized Views (ADR 0008).

A cada ciclo, faz REFRESH ... CONCURRENTLY das duas views e registra no
histograma atraso_fim_a_fim_segundos o atraso de cada caso que passou a
aparecer nelas. Uma falha (banco fora do ar) não derruba o serviço: o ciclo
seguinte tenta de novo.
"""

import asyncio
import logging
import time

from app.metricas import ATRASO_FIM_A_FIM, REFRESH, REFRESH_SEGUNDOS, ULTIMO_REFRESH

log = logging.getLogger("alertasus.agregacao.refresh")


class AtualizadorViews:
    def __init__(self, repositorio, intervalo_s: float, lote_max: int) -> None:
        self._repositorio = repositorio
        self._intervalo_s = intervalo_s
        self._lote_max = lote_max
        self._tarefa: asyncio.Task | None = None
        self.ultimo_sucesso: float | None = None

    async def ciclo(self) -> None:
        """Um refresh; público para os testes chamarem sem o laço."""
        try:
            resultado = await self._repositorio.atualizar_views(self._lote_max)
        except Exception as erro:
            REFRESH.labels("erro").inc()
            log.warning(
                "falha no refresh das views; nova tentativa no próximo ciclo",
                extra={"contexto": {"erro": f"{type(erro).__name__}: {erro}"}},
            )
            return
        if not resultado.executado:
            REFRESH.labels("ignorado").inc()
            return
        REFRESH.labels("ok").inc()
        REFRESH_SEGUNDOS.observe(resultado.duracao_s)
        for atraso in resultado.atrasos_s:
            ATRASO_FIM_A_FIM.observe(max(atraso, 0.0))
        self.ultimo_sucesso = time.time()
        ULTIMO_REFRESH.set(self.ultimo_sucesso)
        if resultado.atrasos_s:
            log.info(
                "views atualizadas",
                extra={
                    "contexto": {
                        "casos_novos": len(resultado.atrasos_s),
                        "duracao_s": round(resultado.duracao_s, 3),
                        "atraso_max_s": round(max(resultado.atrasos_s), 3),
                    }
                },
            )

    async def _laco(self) -> None:
        while True:
            await self.ciclo()
            await asyncio.sleep(self._intervalo_s)

    def iniciar(self) -> None:
        self._tarefa = asyncio.create_task(self._laco(), name="refresh-views")

    async def fechar(self) -> None:
        if self._tarefa is not None:
            self._tarefa.cancel()
            try:
                await self._tarefa
            except asyncio.CancelledError:
                pass
