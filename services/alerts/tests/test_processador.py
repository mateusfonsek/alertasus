"""Validação do evento, contagem e disparo do alerta."""

import asyncio

import pytest

from app.consumidor import FalhaDefinitiva
from app.contrato import Agravo
from app.metricas import ALERTAS
from app.processador import ProcessadorAlertas, interpretar
from tests.conftest import corpo, novo_evento

LIMIARES = {Agravo.DENGUE: 3}


def processar(processador: ProcessadorAlertas, evento: dict) -> str:
    return asyncio.run(processador.processar(corpo(evento)))


@pytest.fixture
def processador(repositorio) -> ProcessadorAlertas:
    return ProcessadorAlertas(repositorio, LIMIARES)


def test_evento_valido_e_interpretado():
    evento = interpretar(corpo(novo_evento()))
    assert evento.agravo is Agravo.DENGUE
    assert evento.semana_epidemiologica == "2026-48"


def test_campo_desconhecido_e_ignorado():
    """Seção 5 do contrato: campo opcional novo não quebra o consumidor."""
    evento = interpretar(corpo(novo_evento(campo_futuro="qualquer")))
    assert not hasattr(evento, "campo_futuro")


def test_json_malformado_e_falha_definitiva():
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(b"{nao e json")
    assert falha.value.motivo == "json_invalido"


@pytest.mark.parametrize(
    "alteracao",
    [
        {"tipo": "notificacao.cancelada"},
        {"versao": 2},
        {"agravo": "covid"},
        {"semana_epidemiologica": "48/2026"},
        {"enviado_em": "2026-12-01T10:00:00"},  # sem fuso horário
    ],
)
def test_evento_fora_do_contrato_e_falha_definitiva(alteracao):
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(novo_evento(**alteracao)))
    assert falha.value.motivo == "fora_do_contrato"


def test_campo_obrigatorio_ausente_e_falha_definitiva():
    evento = novo_evento()
    del evento["notificacao_id"]
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(evento))
    assert falha.value.motivo == "fora_do_contrato"
    assert "notificacao_id" in falha.value.detalhe


def test_json_que_nao_e_objeto_e_falha_definitiva():
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(b"[1, 2, 3]")
    assert falha.value.motivo == "fora_do_contrato"


def test_municipio_fora_da_referencia_e_falha_definitiva():
    """9999999 tem formato válido (a Ingestão aceita), mas não existe."""
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(novo_evento(municipio_ibge="9999999")))
    assert falha.value.motivo == "municipio_inexistente"


def test_evento_novo_e_contado(processador, repositorio):
    assert processar(processador, novo_evento()) == "ok"
    assert repositorio.contagem == {("dengue", "2507507", "Mangabeira", "2026-48"): 1}


def test_reenvio_nao_e_contado_de_novo(processador, repositorio):
    evento = novo_evento()
    assert processar(processador, evento) == "ok"
    assert processar(processador, evento) == "duplicada"
    assert sum(repositorio.contagem.values()) == 1


def test_alerta_disparado_uma_unica_vez_ao_atingir_o_limiar(processador, repositorio):
    antes = ALERTAS.labels("dengue")._value.get()
    for _ in range(2):
        processar(processador, novo_evento())
    assert repositorio.alertas == {}

    for _ in range(3):  # atinge o limiar (3) e passa dele
        processar(processador, novo_evento())

    regiao = ("dengue", "2507507", "Mangabeira", "2026-48")
    assert repositorio.alertas == {regiao: {"total_no_disparo": 3, "limiar": 3}}
    assert ALERTAS.labels("dengue")._value.get() == antes + 1


def test_regioes_e_semanas_sao_contadas_separadamente(processador, repositorio):
    for bairro in ("Mangabeira", "Bancários"):
        for semana in ("2026-47", "2026-48"):
            processar(processador, novo_evento(bairro=bairro, semana_epidemiologica=semana))
    assert len(repositorio.contagem) == 4
    assert set(repositorio.contagem.values()) == {1}


def test_agravo_sem_limiar_e_contado_sem_alerta(processador, repositorio):
    for _ in range(5):
        processar(processador, novo_evento(agravo="chikungunya"))
    assert sum(repositorio.contagem.values()) == 5
    assert repositorio.alertas == {}


def test_banco_fora_do_ar_propaga_a_falha_para_o_retry(processador, repositorio):
    repositorio.indisponivel = True
    with pytest.raises(ConnectionError):
        processar(processador, novo_evento())
