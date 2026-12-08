"""Serviço de Agregação do AlertaSUS (lado de escrita do CQRS).

Consome a fila agregacao.notificacoes (cópia do fanout), valida o domínio
contra a tabela municipios e grava cada notificação em casos de forma
idempotente. Uma tarefa periódica atualiza as Materialized Views lidas pela
Consulta e mede o atraso fim a fim. Falhas transitórias passam pela fila de
retry; falhas definitivas vão para a DLQ (ADR 0007).
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.config import Config
from app.consumidor import ConexaoRabbitMQ, ConsumidorComRetry
from app.logs import configurar_logs
from app.processador import ProcessadorAgregacao
from app.refresh import AtualizadorViews
from app.repositorio import RepositorioAgregacao

log = logging.getLogger("alertasus.agregacao")


def create_app(
    config: Config | None = None,
    repositorio=None,
    conexao=None,
    atualizador=None,
) -> FastAPI:
    """Cria a aplicação.

    Em produção, repositório, conexão e atualizador das views são criados no
    lifespan. Os testes injetam implementações falsas e nenhuma conexão
    externa é aberta.
    """
    config = config or Config.do_ambiente()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        abertos = []
        if app.state.repositorio is None or app.state.conexao is None:
            configurar_logs(config.nome_servico, config.nivel_log)
        if app.state.repositorio is None:
            app.state.repositorio = await RepositorioAgregacao.conectar(
                config.database_url,
                config.pool_max,
                config.pool_timeout_s,
                config.conexao_tentativas,
                config.conexao_intervalo_s,
            )
            abertos.append(app.state.repositorio)
        if app.state.atualizador is None:
            atualizador_real = AtualizadorViews(
                app.state.repositorio,
                config.refresh_intervalo_s,
                config.refresh_lote_max,
            )
            atualizador_real.iniciar()
            abertos.append(atualizador_real)
            app.state.atualizador = atualizador_real
        if app.state.conexao is None:
            municipios = await app.state.repositorio.municipios()
            conexao_real = ConexaoRabbitMQ(config.rabbitmq_url, config.prefetch)
            await conexao_real.conectar(
                config.conexao_tentativas, config.conexao_intervalo_s
            )
            abertos.append(conexao_real)
            processador = ProcessadorAgregacao(app.state.repositorio, municipios)
            consumidor = ConsumidorComRetry(
                processar=processador.processar,
                publicar=conexao_real.publicar,
                fila=config.fila,
                fila_retry=config.fila_retry,
                fila_dlq=config.fila_dlq,
                max_tentativas=config.max_tentativas,
            )
            await conexao_real.consumir(config.fila, consumidor)
            app.state.conexao = conexao_real
            log.info(
                "serviço de agregação iniciado",
                extra={
                    "contexto": {
                        "fila": config.fila,
                        "municipios": len(municipios),
                        "refresh_intervalo_s": config.refresh_intervalo_s,
                    }
                },
            )
        try:
            yield
        finally:
            # Fecha na ordem inversa: consumidor, refresh e, por último, o banco.
            for recurso in reversed(abertos):
                await recurso.fechar()

    app = FastAPI(
        title="AlertaSUS - Serviço de Agregação",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.repositorio = repositorio
    app.state.conexao = conexao
    app.state.atualizador = atualizador

    @app.get("/health")
    def health() -> dict:
        """Liveness: o processo está de pé."""
        return {"status": "ok", "service": config.nome_servico}

    @app.get("/ready")
    async def ready(request: Request) -> JSONResponse:
        """Readiness: consumindo do RabbitMQ e com o PostgreSQL acessível."""
        repositorio = request.app.state.repositorio
        conexao = request.app.state.conexao
        dependencias = {
            "rabbitmq": bool(conexao is not None and conexao.pronto()),
            "postgres": bool(repositorio is not None and await repositorio.pronto()),
        }
        pronto = all(dependencias.values())
        atualizador = request.app.state.atualizador
        return JSONResponse(
            status_code=200 if pronto else 503,
            content={
                "status": "pronto" if pronto else "indisponivel",
                "dependencias": dependencias,
                "ultimo_refresh": getattr(atualizador, "ultimo_sucesso", None),
            },
        )

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/")
    def root() -> dict:
        return {
            "service": config.nome_servico,
            "fila": config.fila,
            "refresh_intervalo_s": config.refresh_intervalo_s,
        }

    return app


app = create_app()
