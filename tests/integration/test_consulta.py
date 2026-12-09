"""Integração do Serviço de Consulta pelo modo direto e pelo Kong."""

import os

import httpx
import pytest

QUERY_URL = os.getenv("QUERY_URL", "http://localhost:8004")
TOKEN_PAINEL = os.getenv("TOKEN_PAINEL")


def cabecalhos() -> dict[str, str]:
    if TOKEN_PAINEL:
        return {"Authorization": f"Bearer {TOKEN_PAINEL}"}
    return {}


def test_endpoints_de_consulta_respondem():
    try:
        with httpx.Client(base_url=QUERY_URL, timeout=10) as cliente:
            respostas = (
                cliente.get(
                    "/api/v1/casos/semanal",
                    params={"agravo": "dengue", "municipio": "2507507"},
                    headers=cabecalhos(),
                ),
                cliente.get(
                    "/api/v1/casos/ranking",
                    params={"agravo": "dengue", "municipio": "2507507"},
                    headers=cabecalhos(),
                ),
                cliente.get(
                    "/api/v1/alertas",
                    params={"agravo": "dengue", "municipio": "2507507"},
                    headers=cabecalhos(),
                ),
            )
    except httpx.HTTPError as erro:
        pytest.skip(f"Consulta fora do ar em {QUERY_URL}: {erro}")

    assert [resposta.status_code for resposta in respostas] == [200, 200, 200]
    assert all(isinstance(resposta.json(), list) for resposta in respostas)


def test_cache_aside_miss_e_hit():
    url = "/api/v1/casos/ranking"
    params = {"agravo": "dengue", "municipio": "9999999"}
    try:
        with httpx.Client(base_url=QUERY_URL, timeout=10) as cliente:
            primeira = cliente.get(url, params=params, headers=cabecalhos())
            segunda = cliente.get(url, params=params, headers=cabecalhos())
    except httpx.HTTPError as erro:
        pytest.skip(f"Consulta fora do ar em {QUERY_URL}: {erro}")

    assert primeira.status_code == 200
    assert segunda.status_code == 200
    assert primeira.headers["X-Cache"] == "MISS"
    assert segunda.headers["X-Cache"] == "HIT"
