"""Endpoints operacionais: /health, /ready, /metrics e /."""


def test_health_returns_ok(cliente):
    resposta = cliente.get("/health")
    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok", "service": "alerts"}


def test_ready_com_dependencias_no_ar(cliente):
    resposta = cliente.get("/ready")
    assert resposta.status_code == 200
    assert resposta.json()["dependencias"] == {"rabbitmq": True, "postgres": True}


def test_ready_sem_postgres_fica_indisponivel(cliente, repositorio):
    repositorio.indisponivel = True
    resposta = cliente.get("/ready")
    assert resposta.status_code == 503
    assert resposta.json()["dependencias"]["postgres"] is False


def test_ready_sem_consumir_fica_indisponivel(cliente, conexao):
    conexao.consumindo = False
    resposta = cliente.get("/ready")
    assert resposta.status_code == 503
    assert resposta.json()["dependencias"]["rabbitmq"] is False


def test_metrics_expoe_os_contadores(cliente):
    texto = cliente.get("/metrics").text
    assert "alertasus_eventos_processados_total" in texto
    assert "alertasus_alertas_disparados_total" in texto


def test_root_informa_fila_e_limiares(cliente):
    dados = cliente.get("/").json()
    assert dados["fila"] == "alertas.notificacoes"
    assert dados["limiares"]["dengue"] == 50
