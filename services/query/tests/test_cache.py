"""Testes unitários do cache-aside."""

import asyncio
import time

from redis.exceptions import RedisError

from app.cache import CacheConsulta


class RedisTemporario:
    def __init__(self) -> None:
        self.valores = {}
        self.expiracoes = {}

    async def get(self, chave):
        expiracao = self.expiracoes.get(chave)
        if expiracao is not None and time.monotonic() >= expiracao:
            self.valores.pop(chave, None)
            self.expiracoes.pop(chave, None)
        return self.valores.get(chave)

    async def set(self, chave, valor, ex=None):
        self.valores[chave] = valor
        if ex is not None:
            self.expiracoes[chave] = time.monotonic() + ex


def test_chave_depende_dos_parametros():
    cache = CacheConsulta(RedisTemporario(), 5)
    a = cache.chave("casos", {"agravo": "dengue", "municipio": None})
    b = cache.chave("casos", {"municipio": None, "agravo": "dengue"})
    c = cache.chave("casos", {"agravo": "chikungunya", "municipio": None})
    assert a == b
    assert a != c


def test_cache_expira_em_5_segundos():
    async def executar():
        redis = RedisTemporario()
        cache = CacheConsulta(redis, 5)
        await cache.salvar("casos", {"agravo": None}, [{"total": 1}])
        assert (await cache.obter("casos", {"agravo": None}))[0] is True
        redis.expiracoes[next(iter(redis.expiracoes))] = time.monotonic() - 1
        assert (await cache.obter("casos", {"agravo": None}))[0] is False

    asyncio.run(executar())


class RedisIndisponivel:
    async def get(self, chave):
        raise RedisError("fora do ar")

    async def set(self, chave, valor, ex=None):
        raise RedisError("fora do ar")


def test_redis_indisponivel_lanca_erro_redis():
    async def executar():
        cache = CacheConsulta(RedisIndisponivel(), 5)
        try:
            await cache.obter("casos", {})
        except RedisError:
            return
        raise AssertionError("esperava RedisError")

    asyncio.run(executar())
