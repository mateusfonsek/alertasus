"""Redis cache-aside helpers."""

import hashlib
import json
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError


class CacheConsulta:
    def __init__(self, redis: Redis | None, ttl_s: int) -> None:
        self._redis = redis
        self._ttl_s = ttl_s

    def chave(self, rota: str, parametros: dict[str, Any]) -> str:
        normalizados = json.dumps(
            parametros, sort_keys=True, separators=(",", ":"), default=str
        )
        digest = hashlib.sha256(normalizados.encode("utf-8")).hexdigest()
        return f"alertasus:consulta:{rota}:{digest}"

    async def obter(self, rota: str, parametros: dict[str, Any]) -> tuple[bool, Any]:
        if self._redis is None:
            raise RedisError("Redis não configurado")
        bruto = await self._redis.get(self.chave(rota, parametros))
        if bruto is None:
            return False, None
        return True, json.loads(bruto)

    async def salvar(
        self, rota: str, parametros: dict[str, Any], valor: Any
    ) -> None:
        if self._redis is None:
            raise RedisError("Redis não configurado")
        await self._redis.set(
            self.chave(rota, parametros),
            json.dumps(valor, ensure_ascii=False, default=str),
            ex=self._ttl_s,
        )
