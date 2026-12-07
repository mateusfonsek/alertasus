"""Integração do Serviço de Alertas com RabbitMQ e PostgreSQL (T5 e T9).

Os eventos são publicados direto na exchange `notificacoes`, como a Ingestão
faria. Assim os testes independem do modo (direto ou Gateway) e do limite de
requisições por unidade, e podem publicar mensagens que a Ingestão recusaria.

Variáveis: ALERTAS_PRONTIDAO_URL (padrão http://localhost:8003/ready, porta do
docker-compose.dev.yml) e LIMIARES (os mesmos do serviço; padrão igual ao dele).
"""

import json
import os
import time
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pika
import pytest

from conftest import (
    DATABASE_URL,
    EXCHANGE,
    RABBITMQ_URL,
    ROTA,
    cabecalhos_da_unidade,
    nova_notificacao,
)

ALERTAS_PRONTIDAO_URL = os.getenv(
    "ALERTAS_PRONTIDAO_URL", "http://localhost:8003/ready"
)
LIMIARES = json.loads(
    os.getenv("LIMIARES") or '{"dengue": 50, "chikungunya": 30, "sindrome_gripal": 80}'
)
DLQ_ALERTAS = "alertas.dlq"
DLQ_AGREGACAO = "agregacao.dlq"
FILA_AGREGACAO = "agregacao.notificacoes"
ESPERA_S = 20.0


def novo_evento(**alteracoes) -> dict:
    """Evento conforme a seção 2.3 do contrato."""
    agora = datetime.now(timezone.utc).isoformat()
    evento = {
        "evento_id": str(uuid4()),
        "tipo": "notificacao.recebida",
        "versao": 1,
        "notificacao_id": str(uuid4()),
        "unidade_id": "unidade-teste",
        "agravo": "dengue",
        "municipio_ibge": "2507507",
        "bairro": "Mangabeira",
        "semana_epidemiologica": "2026-49",
        "data_inicio_sintomas": "2026-12-06",
        "data_notificacao": "2026-12-07",
        "enviado_em": agora,
        "recebido_em": agora,
    }
    evento.update(alteracoes)
    return evento


class Broker:
    def __init__(self, canal) -> None:
        self._canal = canal

    def publicar(self, corpo: bytes, message_id: str) -> None:
        self._canal.basic_publish(
            EXCHANGE,
            "",
            corpo,
            pika.BasicProperties(
                content_type="application/json",
                delivery_mode=2,
                message_id=message_id,
                type="notificacao.recebida",
            ),
            mandatory=True,
        )

    def publicar_evento(self, evento: dict) -> None:
        self.publicar(json.dumps(evento).encode(), evento["notificacao_id"])

    def consumidores(self, fila: str) -> int:
        return self._canal.queue_declare(fila, passive=True).method.consumer_count

    def retirar_da_dlq(self, fila: str, ids: set[str]) -> dict[str, dict]:
        """Retira da DLQ as mensagens com esses message_id; devolve as demais.

        Resultado: {message_id: cabeçalhos}. As mensagens de outros testes ficam
        sem ack durante a busca (não voltam no basic_get) e são devolvidas ao fim.
        """
        encontradas: dict[str, dict] = {}
        alheias = []
        fim = time.monotonic() + ESPERA_S
        while ids - encontradas.keys() and time.monotonic() < fim:
            metodo, propriedades, _ = self._canal.basic_get(fila, auto_ack=False)
            if metodo is None:
                time.sleep(0.2)
                continue
            if propriedades.message_id in ids:
                self._canal.basic_ack(metodo.delivery_tag)
                encontradas[propriedades.message_id] = propriedades.headers or {}
            else:
                alheias.append(metodo.delivery_tag)
        for tag in alheias:
            self._canal.basic_nack(tag, requeue=True)
        return encontradas


@pytest.fixture(scope="module")
def alertas():
    try:
        resposta = httpx.get(ALERTAS_PRONTIDAO_URL, timeout=10)
    except httpx.HTTPError:
        pytest.skip(
            f"Serviço de Alertas fora do ar em {ALERTAS_PRONTIDAO_URL}. Suba com: "
            "docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d"
        )
    if resposta.status_code != 200:
        pytest.skip(f"Serviço de Alertas não está pronto: {resposta.text}")


@pytest.fixture
def broker(alertas):
    conexao = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    canal = conexao.channel()
    canal.confirm_delivery()
    yield Broker(canal)
    conexao.close()


@pytest.fixture
def banco(alertas):
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(DATABASE_URL, autocommit=True) as conexao:
        yield conexao


def processadas(banco, ids) -> int:
    return banco.execute(
        "SELECT count(*) FROM alertas_processadas WHERE notificacao_id = ANY(%s::uuid[])",
        (list(ids),),
    ).fetchone()[0]


def total_da_regiao(banco, agravo: str, bairro: str) -> int:
    linha = banco.execute(
        "SELECT total FROM alertas_contagem WHERE agravo = %s AND bairro = %s",
        (agravo, bairro),
    ).fetchone()
    return linha[0] if linha else 0


def esperar_total(banco, agravo: str, bairro: str, esperado: int) -> int:
    fim = time.monotonic() + ESPERA_S
    total = total_da_regiao(banco, agravo, bairro)
    while total < esperado and time.monotonic() < fim:
        time.sleep(0.2)
        total = total_da_regiao(banco, agravo, bairro)
    return total


def mensagens_invalidas() -> list[tuple[str, bytes]]:
    """(motivo esperado na DLQ, corpo), cada uma com um message_id próprio."""
    return [
        ("json_invalido", b"{isto nao e json"),
        ("fora_do_contrato", json.dumps(novo_evento(tipo="notificacao.cancelada")).encode()),
        ("fora_do_contrato", json.dumps(novo_evento(versao=2)).encode()),
        ("fora_do_contrato", json.dumps({"notificacao_id": str(uuid4())}).encode()),
        ("municipio_inexistente", json.dumps(novo_evento(municipio_ibge="9999999")).encode()),
    ]


def test_t5_invalidas_terminam_na_dlq_dos_alertas(broker, banco):
    """100% das mensagens inválidas na DLQ, com o motivo, e nenhuma contada."""
    enviadas = {}
    for motivo, corpo in mensagens_invalidas():
        message_id = str(uuid4())
        broker.publicar(corpo, message_id)
        enviadas[message_id] = motivo

    na_dlq = broker.retirar_da_dlq(DLQ_ALERTAS, set(enviadas))

    assert set(na_dlq) == set(enviadas), "nem todas as inválidas chegaram à DLQ"
    for message_id, motivo in enviadas.items():
        assert na_dlq[message_id]["x-motivo"] == motivo
        assert na_dlq[message_id]["x-fila-origem"] == "alertas.notificacoes"
    assert processadas(banco, enviadas) == 0


def test_t5_municipio_inexistente_aceito_pela_ingestao_vai_para_a_dlq(
    ingestao, broker, banco
):
    """Ponta a ponta: formato válido (202 na Ingestão), domínio inválido (DLQ)."""
    corpo = nova_notificacao(municipio_ibge="9999999")
    resposta = ingestao.post(ROTA, json=corpo, headers=cabecalhos_da_unidade())
    assert resposta.status_code == 202

    na_dlq = broker.retirar_da_dlq(DLQ_ALERTAS, {corpo["notificacao_id"]})
    assert na_dlq[corpo["notificacao_id"]]["x-motivo"] == "municipio_inexistente"
    assert processadas(banco, [corpo["notificacao_id"]]) == 0


def test_t5_invalidas_terminam_na_dlq_da_agregacao(broker):
    """Mesma regra na Agregação (Frente 3); pulado enquanto ela não consome."""
    if broker.consumidores(FILA_AGREGACAO) == 0:
        pytest.skip("Serviço de Agregação ainda não consome agregacao.notificacoes")
    enviadas = set()
    for _, corpo in mensagens_invalidas():
        message_id = str(uuid4())
        broker.publicar(corpo, message_id)
        enviadas.add(message_id)
    assert set(broker.retirar_da_dlq(DLQ_AGREGACAO, enviadas)) == enviadas


def test_t9_alerta_unico_ao_atingir_o_limiar(broker, banco):
    """Surto numa região: um único alerta, no momento em que o limiar é atingido."""
    agravo = "chikungunya"
    limiar = LIMIARES[agravo]
    bairro = f"T9-{uuid4().hex[:8]}"
    eventos = [novo_evento(agravo=agravo, bairro=bairro) for _ in range(limiar + 5)]

    for evento in eventos:
        broker.publicar_evento(evento)
    for evento in eventos[:3]:  # reenvios (redelivery) não contam de novo
        broker.publicar_evento(evento)

    assert esperar_total(banco, agravo, bairro, limiar + 5) == limiar + 5
    alertas = banco.execute(
        "SELECT total_no_disparo, limiar, semana FROM alertas "
        "WHERE agravo = %s AND bairro = %s",
        (agravo, bairro),
    ).fetchall()
    assert alertas == [(limiar, limiar, "2026-49")]
    assert processadas(banco, [e["notificacao_id"] for e in eventos]) == limiar + 5


def test_t9_abaixo_do_limiar_nao_dispara(broker, banco):
    agravo = "chikungunya"
    limiar = LIMIARES[agravo]
    bairro = f"T9-{uuid4().hex[:8]}"
    for _ in range(limiar - 1):
        broker.publicar_evento(novo_evento(agravo=agravo, bairro=bairro))

    assert esperar_total(banco, agravo, bairro, limiar - 1) == limiar - 1
    disparados = banco.execute(
        "SELECT count(*) FROM alertas WHERE agravo = %s AND bairro = %s",
        (agravo, bairro),
    ).fetchone()[0]
    assert disparados == 0
