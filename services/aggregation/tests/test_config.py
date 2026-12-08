"""Configuração lida de variáveis de ambiente."""

import pytest

from app.config import Config

VARIAVEIS = (
    "SERVICE_NAME",
    "LOG_LEVEL",
    "RABBITMQ_URL",
    "DATABASE_URL",
    "FILA",
    "FILA_RETRY",
    "FILA_DLQ",
    "PREFETCH",
    "MAX_TENTATIVAS",
    "POOL_MAX",
    "POOL_TIMEOUT_S",
    "CONEXAO_TENTATIVAS",
    "CONEXAO_INTERVALO_S",
    "REFRESH_INTERVALO_S",
    "REFRESH_LOTE_MAX",
)


@pytest.fixture
def ambiente_limpo(monkeypatch):
    for nome in VARIAVEIS:
        monkeypatch.delenv(nome, raising=False)
    return monkeypatch


def test_sem_variaveis_usa_os_padroes(ambiente_limpo):
    config = Config.do_ambiente()
    assert config == Config()
    assert config.nome_servico == "aggregation"
    assert config.fila == "agregacao.notificacoes"
    assert config.fila_retry == "agregacao.retry"
    assert config.fila_dlq == "agregacao.dlq"
    assert config.max_tentativas == 5
    assert config.refresh_intervalo_s == 3.0
    assert config.refresh_lote_max == 50_000


def test_variaveis_de_ambiente_substituem_os_padroes(ambiente_limpo):
    ambiente_limpo.setenv("FILA", "outra.fila")
    ambiente_limpo.setenv("FILA_DLQ", "outra.dlq")
    ambiente_limpo.setenv("PREFETCH", "10")
    ambiente_limpo.setenv("MAX_TENTATIVAS", "7")
    ambiente_limpo.setenv("POOL_TIMEOUT_S", "1.5")
    ambiente_limpo.setenv("REFRESH_INTERVALO_S", "0.5")
    ambiente_limpo.setenv("REFRESH_LOTE_MAX", "100")

    config = Config.do_ambiente()

    assert config.fila == "outra.fila"
    assert config.fila_retry == "agregacao.retry"
    assert config.fila_dlq == "outra.dlq"
    assert config.prefetch == 10
    assert config.max_tentativas == 7
    assert config.pool_timeout_s == 1.5
    assert config.refresh_intervalo_s == 0.5
    assert config.refresh_lote_max == 100


def test_valor_numerico_invalido_falha_na_partida(ambiente_limpo):
    ambiente_limpo.setenv("REFRESH_INTERVALO_S", "rapido")
    with pytest.raises(ValueError):
        Config.do_ambiente()
