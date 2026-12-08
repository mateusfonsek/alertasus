"""Testes de endpoints, filtros, validações e cache da Consulta."""


def test_casos_semanais_sem_filtros(cliente):
    resposta = cliente.get("/api/v1/casos/semanal")
    assert resposta.status_code == 200
    assert resposta.headers["X-Cache"] == "MISS"
    assert resposta.json()[0]["total"] == 3


def test_casos_semanais_segunda_chamada_hit(cliente):
    primeira = cliente.get("/api/v1/casos/semanal")
    segunda = cliente.get("/api/v1/casos/semanal")
    assert primeira.headers["X-Cache"] == "MISS"
    assert segunda.headers["X-Cache"] == "HIT"


def test_ranking_com_filtros(cliente):
    resposta = cliente.get(
        "/api/v1/casos/ranking",
        params={"agravo": "dengue", "municipio": "2507507", "semana": "2026-48"},
    )
    assert resposta.status_code == 200
    assert resposta.json()[0]["bairro"] == "Mangabeira"


def test_alertas_sem_filtros(cliente):
    resposta = cliente.get("/api/v1/alertas")
    assert resposta.status_code == 200
    assert resposta.json()[0]["limiar"] == 50


def test_municipio_invalido(cliente):
    resposta = cliente.get(
        "/api/v1/casos/ranking", params={"municipio": "250750"}
    )
    assert resposta.status_code == 422


def test_semana_invalida(cliente):
    resposta = cliente.get(
        "/api/v1/casos/semanal", params={"se_de": "2026-49"}
    )
    assert resposta.status_code == 200

    resposta = cliente.get(
        "/api/v1/casos/semanal", params={"se_de": "2026/49"}
    )
    assert resposta.status_code == 422


def test_intervalo_semanal_invertido(cliente):
    resposta = cliente.get(
        "/api/v1/casos/semanal",
        params={"se_de": "2026-49", "se_ate": "2026-48"},
    )
    assert resposta.status_code == 422


def test_desde_invalido(cliente):
    resposta = cliente.get(
        "/api/v1/alertas", params={"desde": "ontem"}
    )
    assert resposta.status_code == 422


def test_postgres_indisponivel_cliente_503(cliente, repositorio):
    repositorio.indisponivel = True
    resposta = cliente.get("/api/v1/casos/semanal")
    assert resposta.status_code == 503
    assert resposta.json() == {"detail": "Dados temporariamente indisponíveis"}


def test_redis_indisponivel_fallback_postgres(cliente, cache):
    cache.indisponivel = True
    resposta = cliente.get("/api/v1/casos/semanal")
    assert resposta.status_code == 200
    assert resposta.headers["X-Cache"] == "MISS"
