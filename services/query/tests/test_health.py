"""Testes operacionais do Serviço de Consulta."""

def test_health_returns_ok(cliente):
    response = cliente.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "query"}


def test_ready_requires_postgres(cliente):
    response = cliente.get("/ready")
    assert response.status_code == 200
    assert response.json()["dependencias"]["postgres"] is True


def test_ready_postgres_unavailable(cliente, repositorio):
    repositorio.indisponivel = True
    response = cliente.get("/ready")
    assert response.status_code == 503


def test_metrics_expoe_metricas(cliente):
    texto = cliente.get("/metrics").text
    assert "http_request_duration_seconds" in texto
    assert "alertasus_consulta_cache_total" in texto
