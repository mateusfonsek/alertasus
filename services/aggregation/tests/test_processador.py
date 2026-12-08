"""Validação do evento e gravação idempotente do caso."""

import asyncio

import pytest

from app.consumidor import FalhaDefinitiva
from app.contrato import Agravo
from app.processador import ProcessadorAgregacao, interpretar
from tests.conftest import MUNICIPIOS, corpo, novo_evento


def processar(processador: ProcessadorAgregacao, evento: dict) -> str:
    return asyncio.run(processador.processar(corpo(evento)))


@pytest.fixture
def processador(repositorio) -> ProcessadorAgregacao:
    return ProcessadorAgregacao(repositorio, MUNICIPIOS)


def test_evento_valido_e_interpretado():
    evento = interpretar(corpo(novo_evento()), MUNICIPIOS)
    assert evento.agravo is Agravo.DENGUE
    assert evento.municipio_ibge == "2507507"
    assert evento.semana_epidemiologica == "2026-48"


def test_campo_desconhecido_e_ignorado():
    """Seção 5 do contrato: campo opcional novo não quebra o consumidor."""
    evento = interpretar(corpo(novo_evento(campo_futuro="qualquer")), MUNICIPIOS)
    assert not hasattr(evento, "campo_futuro")


@pytest.mark.parametrize("bruto", [b"{nao e json", b"\xff\xfe\x00"])
def test_json_invalido_e_falha_definitiva(bruto):
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(bruto, MUNICIPIOS)
    assert falha.value.motivo == "json_invalido"


@pytest.mark.parametrize(
    "alteracao",
    [
        {"tipo": "notificacao.cancelada"},
        {"versao": 2},
        {"agravo": "covid"},
        {"municipio_ibge": "25075"},
        {"bairro": ""},
        {"semana_epidemiologica": "48/2026"},
        {"enviado_em": "2026-12-01T10:00:00"},  # sem fuso horário
    ],
)
def test_evento_fora_do_contrato_e_falha_definitiva(alteracao):
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(novo_evento(**alteracao)), MUNICIPIOS)
    assert falha.value.motivo == "fora_do_contrato"


def test_campo_obrigatorio_ausente_e_falha_definitiva():
    evento = novo_evento()
    del evento["notificacao_id"]
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(evento), MUNICIPIOS)
    assert falha.value.motivo == "fora_do_contrato"
    assert "notificacao_id" in falha.value.detalhe


def test_json_que_nao_e_objeto_e_falha_definitiva():
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(b"[1, 2, 3]", MUNICIPIOS)
    assert falha.value.motivo == "fora_do_contrato"


def test_municipio_fora_da_referencia_e_falha_definitiva():
    """9999999 tem formato válido (a Ingestão aceita), mas não existe."""
    with pytest.raises(FalhaDefinitiva) as falha:
        interpretar(corpo(novo_evento(municipio_ibge="9999999")), MUNICIPIOS)
    assert falha.value.motivo == "municipio_inexistente"
    assert "9999999" in falha.value.detalhe


def test_evento_novo_e_gravado(processador, repositorio):
    evento = novo_evento()
    assert processar(processador, evento) == "ok"
    assert [str(i) for i in repositorio.casos] == [evento["notificacao_id"]]


def test_reenvio_e_descartado_como_duplicada(processador, repositorio):
    evento = novo_evento()
    assert processar(processador, evento) == "ok"
    assert processar(processador, evento) == "duplicada"
    assert len(repositorio.casos) == 1


def test_municipio_fora_da_referencia_nao_chega_ao_repositorio(
    processador, repositorio
):
    with pytest.raises(FalhaDefinitiva):
        processar(processador, novo_evento(municipio_ibge="9999999"))
    assert repositorio.casos == {}


def test_municipio_recusado_pelo_banco_e_falha_definitiva(processador, repositorio):
    """A tabela municipios mudou depois da partida: a FK recusa o caso."""
    repositorio.recusar_municipio = True
    with pytest.raises(FalhaDefinitiva) as falha:
        processar(processador, novo_evento())
    assert falha.value.motivo == "municipio_inexistente"


def test_banco_fora_do_ar_propaga_a_falha_para_o_retry(processador, repositorio):
    repositorio.indisponivel = True
    with pytest.raises(ConnectionError):
        processar(processador, novo_evento())
