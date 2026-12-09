"""Read-only query service for the AlertaSUS platform."""

import logging
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from time import perf_counter
from typing import Annotated, Literal

import psycopg
from fastapi import FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import PoolTimeout
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.cache import CacheConsulta
from app.config import Config
from app.logs import configurar_logs
from app.metricas import CACHE, REQUISICOES_SEGUNDOS
from app.repositorio import RepositorioConsulta

log = logging.getLogger("alertasus.query")
SEMANA_PATTERN = r"^\d{4}-(?:0[1-9]|[1-4]\d|5[0-3])$"
AgravoFiltro = Literal["dengue", "chikungunya", "sindrome_gripal"]


def _inicio_ano_epidemiologico(ano: int) -> date:
    quatro_de_janeiro = date(ano, 1, 4)
    dias_desde_domingo = (quatro_de_janeiro.weekday() + 1) % 7
    return quatro_de_janeiro - timedelta(days=dias_desde_domingo)


def _semana_epidemiologica_valida(valor: str) -> bool:
    try:
        ano, semana = (int(parte) for parte in valor.split("-"))
        if not 1 <= ano < 9999:
            return False
        semanas_no_ano = (
            _inicio_ano_epidemiologico(ano + 1) - _inicio_ano_epidemiologico(ano)
        ).days // 7
    except (ValueError, OverflowError):
        return False
    return 1 <= semana <= semanas_no_ano


def create_app(config: Config | None = None, repositorio=None, cache=None) -> FastAPI:
    config = config or Config.do_ambiente()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        abertos = []
        if app.state.repositorio is None or app.state.cache is None:
            configurar_logs(config.nome_servico, config.nivel_log)
        if app.state.repositorio is None:
            app.state.repositorio = await RepositorioConsulta.conectar(
                config.database_url,
                config.pool_max,
                config.pool_timeout_s,
                config.conexao_tentativas,
                config.conexao_intervalo_s,
            )
            abertos.append(app.state.repositorio)
        if app.state.cache is None:
            redis = Redis.from_url(
                config.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
            app.state.redis = redis
            app.state.cache = CacheConsulta(redis, config.cache_ttl_s)
            abertos.append(redis)
        log.info("serviço de consulta iniciado")
        try:
            yield
        finally:
            for recurso in reversed(abertos):
                fechar = getattr(recurso, "fechar", None)
                if fechar is None:
                    fechar = getattr(recurso, "aclose", None)
                if fechar is None:
                    fechar = getattr(recurso, "close", None)
                if fechar:
                    resultado = fechar()
                    if hasattr(resultado, "__await__"):
                        await resultado

    app = FastAPI(
        title="AlertaSUS - Serviço de Consulta",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.repositorio = repositorio
    app.state.cache = cache
    app.state.redis = None

    @app.middleware("http")
    async def medir_requisicoes(request: Request, call_next):
        inicio = perf_counter()
        resposta = await call_next(request)
        rota = request.scope.get("route")
        REQUISICOES_SEGUNDOS.labels(
            request.method,
            getattr(rota, "path", "desconhecida"),
            str(resposta.status_code),
        ).observe(perf_counter() - inicio)
        return resposta

    async def consultar(request: Request, rota: str, parametros: dict, metodo):
        cache_obj = request.app.state.cache
        if cache_obj is not None:
            try:
                encontrado, valor = await cache_obj.obter(rota, parametros)
                if encontrado:
                    CACHE.labels("hit").inc()
                    resposta = JSONResponse(content=valor)
                    resposta.headers["X-Cache"] = "HIT"
                    return resposta
                CACHE.labels("miss").inc()
            except (RedisError, OSError) as erro:
                CACHE.labels("erro").inc()
                log.warning(
                    "Redis indisponível; consulta seguirá sem cache",
                    extra={"contexto": {"rota": rota, "erro": str(erro)}},
                )

        try:
            valor = await metodo(**parametros)
        except (psycopg.Error, PoolTimeout, OSError) as erro:
            log.error(
                "falha ao consultar PostgreSQL",
                extra={"contexto": {"rota": rota, "erro": str(erro)}},
            )
            return JSONResponse(
                status_code=503,
                content={"detail": "Dados temporariamente indisponíveis"},
            )

        valor = jsonable_encoder(valor)
        if cache_obj is not None:
            try:
                await cache_obj.salvar(rota, parametros, valor)
            except (RedisError, OSError) as erro:
                CACHE.labels("erro").inc()
                log.warning(
                    "falha ao salvar resposta no Redis",
                    extra={"contexto": {"rota": rota, "erro": str(erro)}},
                )

        resposta = JSONResponse(content=valor)
        resposta.headers["X-Cache"] = "MISS"
        return resposta

    @app.get("/api/v1/casos/semanal")
    async def casos_semanais(
        request: Request,
        agravo: AgravoFiltro | None = None,
        municipio: Annotated[str | None, Query(pattern=r"^\d{7}$")] = None,
        bairro: Annotated[str | None, Query(max_length=100)] = None,
        se_de: Annotated[str | None, Query(pattern=SEMANA_PATTERN)] = None,
        se_ate: Annotated[str | None, Query(pattern=SEMANA_PATTERN)] = None,
    ):
        if any(
            semana and not _semana_epidemiologica_valida(semana)
            for semana in (se_de, se_ate)
        ):
            return JSONResponse(
                status_code=422,
                content={"detail": "semana deve ser válida no calendário epidemiológico"},
            )
        if se_de and se_ate and se_de > se_ate:
            return JSONResponse(
                status_code=422,
                content={"detail": "se_de não pode ser maior que se_ate"},
            )
        parametros = {
            "agravo": agravo,
            "municipio": municipio,
            "bairro": bairro,
            "se_de": se_de,
            "se_ate": se_ate,
        }
        return await consultar(
            request,
            "casos-semanal",
            parametros,
            request.app.state.repositorio.casos_semanais,
        )

    @app.get("/api/v1/casos/ranking")
    async def ranking(
        request: Request,
        agravo: AgravoFiltro | None = None,
        municipio: Annotated[str | None, Query(pattern=r"^\d{7}$")] = None,
        semana: Annotated[str | None, Query(pattern=SEMANA_PATTERN)] = None,
    ):
        if semana and not _semana_epidemiologica_valida(semana):
            return JSONResponse(
                status_code=422,
                content={"detail": "semana deve ser válida no calendário epidemiológico"},
            )
        parametros = {"agravo": agravo, "municipio": municipio, "semana": semana}
        return await consultar(
            request,
            "casos-ranking",
            parametros,
            request.app.state.repositorio.ranking,
        )

    @app.get("/api/v1/alertas")
    async def alertas(
        request: Request,
        agravo: AgravoFiltro | None = None,
        municipio: Annotated[str | None, Query(pattern=r"^\d{7}$")] = None,
        desde: Annotated[str | None, Query()] = None,
    ):
        if desde:
            try:
                datetime.fromisoformat(desde.replace("Z", "+00:00"))
            except ValueError:
                return JSONResponse(
                    status_code=422,
                    content={"detail": "desde deve ser uma data ISO 8601"},
                )
        parametros = {"agravo": agravo, "municipio": municipio, "desde": desde}
        return await consultar(
            request,
            "alertas",
            parametros,
            request.app.state.repositorio.alertas,
        )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": config.nome_servico}

    @app.get("/ready")
    async def ready(request: Request) -> JSONResponse:
        repositorio = request.app.state.repositorio
        redis = request.app.state.redis
        postgres = bool(repositorio is not None and await repositorio.pronto())
        redis_ok = False
        if redis is not None:
            try:
                redis_ok = await redis.ping()
            except (RedisError, OSError):
                redis_ok = False
        dependencias = {"postgres": postgres, "redis": redis_ok}
        return JSONResponse(
            status_code=200 if postgres else 503,
            content={
                "status": "pronto" if postgres else "indisponivel",
                "dependencias": dependencias,
            },
        )

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/")
    def root() -> dict:
        return {
            "service": config.nome_servico,
            "message": "Consulta casos agregados e alertas.",
        }

    return app


app = create_app()
