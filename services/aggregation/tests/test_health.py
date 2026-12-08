"""Endpoints operacionais: /health, /ready, /metrics e /."""


def test_health_returns_ok(cliente):
    resposta = cliente.get("/health")
    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok", "service": "aggregation"}


def test_ready_com_dependencias_no_ar(cliente):
    resposta = cliente.get("/ready")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["status"] == "pronto"
    assert dados["dependencias"] == {"rabbitmq": True, "postgres": True}


def test_ready_informa_o_ultimo_refresh(cliente, atualizador):
    assert cliente.get("/ready").json()["ultimo_refresh"] is None
    atualizador.ultimo_sucesso = 1_765_000_000.0
    assert cliente.get("/ready").json()["ultimo_refresh"] == 1_765_000_000.0


def test_ready_sem_postgres_fica_indisponivel(cliente, repositorio):
    repositorio.indisponivel = True
    resposta = cliente.get("/ready")
    assert resposta.status_code == 503
    assert resposta.json()["status"] == "indisponivel"
    assert resposta.json()["dependencias"]["postgres"] is False


def test_ready_sem_consumir_fica_indisponivel(cliente, conexao):
    conexao.consumindo = False
    resposta = cliente.get("/ready")
    assert resposta.status_code == 503
    assert resposta.json()["dependencias"]["rabbitmq"] is False


def test_metrics_expoe_atraso_e_contadores(cliente):
    texto = cliente.get("/metrics").text
    assert "atraso_fim_a_fim_segundos" in texto
    assert "alertasus_eventos_processados_total" in texto
    assert "alertasus_refresh_views_total" in texto


def test_root_informa_fila_e_intervalo(cliente):
    dados = cliente.get("/").json()
    assert dados["service"] == "aggregation"
    assert dados["fila"] == "agregacao.notificacoes"
    assert dados["refresh_intervalo_s"] == 3.0
