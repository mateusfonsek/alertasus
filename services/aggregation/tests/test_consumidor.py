"""Decisão entre ack, retry e DLQ do consumidor (ADR 0007)."""

import asyncio

import aio_pika
import pytest
from prometheus_client import REGISTRY

from app.consumidor import ConsumidorComRetry, FalhaDefinitiva, tentativas_anteriores
from tests.conftest import MensagemFalsa

MAX_TENTATIVAS = 3


def consumidor_com(processar, publicador) -> ConsumidorComRetry:
    return ConsumidorComRetry(
        processar=processar,
        publicar=publicador,
        fila="agregacao.notificacoes",
        fila_retry="agregacao.retry",
        fila_dlq="agregacao.dlq",
        max_tentativas=MAX_TENTATIVAS,
    )


async def sucesso(_corpo: bytes) -> str:
    return "ok"


async def falha_definitiva(_corpo: bytes) -> str:
    raise FalhaDefinitiva("municipio_inexistente", "9999999")


async def falha_transitoria(_corpo: bytes) -> str:
    raise ConnectionError("PostgreSQL fora do ar")


def tratar(processar, publicador, mensagem: MensagemFalsa) -> None:
    asyncio.run(consumidor_com(processar, publicador).tratar(mensagem))


def eventos(resultado: str) -> float:
    return REGISTRY.get_sample_value(
        "alertasus_eventos_processados_total", {"resultado": resultado}
    )


def test_sucesso_confirma_sem_publicar(publicador):
    antes = eventos("ok")
    mensagem = MensagemFalsa(b"{}")
    tratar(sucesso, publicador, mensagem)
    assert mensagem.confirmada
    assert publicador.publicadas == []
    assert eventos("ok") == antes + 1


def test_falha_definitiva_vai_direto_para_a_dlq(publicador):
    antes = eventos("dlq")
    mensagem = MensagemFalsa(b"{}")
    tratar(falha_definitiva, publicador, mensagem)

    [(fila, copia)] = publicador.publicadas
    assert fila == "agregacao.dlq"
    assert copia.headers["x-motivo"] == "municipio_inexistente"
    assert copia.headers["x-fila-origem"] == "agregacao.notificacoes"
    assert copia.headers["x-tentativas"] == 0
    assert mensagem.confirmada
    assert eventos("dlq") == antes + 1


def test_falha_transitoria_vai_para_o_retry_com_a_tentativa_contada(publicador):
    mensagem = MensagemFalsa(b"{}", {"x-tentativas": 1})
    tratar(falha_transitoria, publicador, mensagem)

    [(fila, copia)] = publicador.publicadas
    assert fila == "agregacao.retry"
    assert copia.headers["x-tentativas"] == 2
    assert "ConnectionError" in copia.headers["x-erro"]
    assert mensagem.confirmada


def test_tentativas_esgotadas_vao_para_a_dlq(publicador):
    mensagem = MensagemFalsa(b"{}", {"x-tentativas": MAX_TENTATIVAS - 1})
    tratar(falha_transitoria, publicador, mensagem)

    [(fila, copia)] = publicador.publicadas
    assert fila == "agregacao.dlq"
    assert copia.headers["x-motivo"] == "tentativas_esgotadas"
    assert copia.headers["x-fila-origem"] == "agregacao.notificacoes"
    assert copia.headers["x-tentativas"] == MAX_TENTATIVAS
    assert mensagem.confirmada


def test_sem_confirmacao_da_copia_a_original_volta_para_a_fila(publicador):
    publicador.falhar = True
    mensagem = MensagemFalsa(b"{}")
    tratar(falha_transitoria, publicador, mensagem)

    assert not mensagem.confirmada
    assert mensagem.devolvida


def test_sem_confirmacao_na_dlq_a_original_volta_para_a_fila(publicador):
    publicador.falhar = True
    mensagem = MensagemFalsa(b"{}")
    tratar(falha_definitiva, publicador, mensagem)

    assert not mensagem.confirmada
    assert mensagem.devolvida


def test_copia_preserva_propriedades_e_descarta_x_death(publicador):
    mensagem = MensagemFalsa(
        b'{"a": 1}', {"x-death": [{"count": 1}], "x-tentativas": 1, "outro": "x"}
    )
    tratar(falha_transitoria, publicador, mensagem)

    [(_, copia)] = publicador.publicadas
    assert copia.body == mensagem.body
    assert copia.message_id == mensagem.message_id
    assert copia.type == mensagem.type
    assert copia.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
    assert "x-death" not in copia.headers
    assert copia.headers["outro"] == "x"
    assert copia.headers["x-tentativas"] == 2


@pytest.mark.parametrize(
    ("cabecalhos", "esperado"),
    [
        (None, 0),
        ({}, 0),
        ({"x-tentativas": 2}, 2),
        ({"x-tentativas": "abc"}, 0),
        ({"x-tentativas": -1}, 0),
    ],
)
def test_tentativas_anteriores(cabecalhos, esperado):
    assert tentativas_anteriores(cabecalhos) == esperado
