"""Implementações falsas para os testes unitários da Consulta."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import RedisError

from app.config import Config
from app.main import create_app


class RepositorioFalso:
    def __init__(self) -> None:
        self.indisponivel = False
        self.semanal = [
            {
                "semana": "2026-48",
                "agravo": "dengue",
                "municipio_ibge": "2507507",
                "bairro": "Mangabeira",
                "total": 3,
            }
        ]
        self.ranking_lista = [
            {"municipio_ibge": "2507507", "bairro": "Mangabeira", "total": 3}
        ]
        self.alertas_lista = [
            {
                "id": 1,
                "agravo": "dengue",
                "municipio_ibge": "2507507",
                "bairro": "Mangabeira",
                "semana": "2026-48",
                "total_no_disparo": 50,
                "limiar": 50,
                "disparado_em": datetime(2026, 12, 1, 12, tzinfo=timezone.utc),
            }
        ]

    async def casos_semanais(self, **filtros):
        if self.indisponivel:
            raise ConnectionError("PostgreSQL fora do ar")
        return self.semanal

    async def ranking(self, **filtros):
        if self.indisponivel:
            raise ConnectionError("PostgreSQL fora do ar")
        return self.ranking_lista

    async def alertas(self, **filtros):
        if self.indisponivel:
            raise ConnectionError("PostgreSQL fora do ar")
        return self.alertas_lista

    async def pronto(self) -> bool:
        return not self.indisponivel

    async def fechar(self) -> None:
        pass


class CacheFalso:
    def __init__(self) -> None:
        self.valores = {}
        self.indisponivel = False

    def chave(self, rota, parametros):
        return (rota, tuple(sorted(parametros.items())))

    async def obter(self, rota, parametros):
        if self.indisponivel:
            raise RedisError("Redis fora do ar")
        chave = self.chave(rota, parametros)
        if chave not in self.valores:
            return False, None
        return True, self.valores[chave]

    async def salvar(self, rota, parametros, valor):
        if self.indisponivel:
            raise RedisError("Redis fora do ar")
        self.valores[self.chave(rota, parametros)] = valor


class RedisFalso:
    def __init__(self) -> None:
        self.indisponivel = False

    async def ping(self):
        if self.indisponivel:
            raise RedisError("Redis fora do ar")
        return True

    async def close(self) -> None:
        pass


@pytest.fixture
def repositorio():
    return RepositorioFalso()


@pytest.fixture
def cache():
    return CacheFalso()


@pytest.fixture
def cliente(repositorio, cache):
    app = create_app(Config(), repositorio=repositorio, cache=cache)
    app.state.redis = RedisFalso()
    with TestClient(app) as cliente_http:
        yield cliente_http
