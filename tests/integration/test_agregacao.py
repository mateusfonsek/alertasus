"""Integração do Serviço de Agregação com RabbitMQ e PostgreSQL (Frente 3).

- uma notificação aceita pela Ingestão vira uma linha em casos e, depois do
  refresh periódico (3 s), aparece em mv_casos_bairro_semana com o total certo;
- T5 do lado da Agregação: as inválidas terminam em agregacao.dlq com o
  x-motivo certo e nenhuma é gravada em casos.

O test_alertas.py já tem test_t5_invalidas_terminam_na_dlq_da_agregacao, mas
ele confere só a chegada à DLQ (sem o x-motivo) e é pulado junto com os
Alertas. Os testes daqui conferem motivo e origem e dependem só da Agregação.

Variáveis: AGREGACAO_PRONTIDAO_URL (padrão http://localhost:8002/ready, porta do
docker-compose.dev.yml) e AGREGACAO_ESPERA_MV_S (padrão 10: prazo, contado a
partir da última 202, para o caso aparecer na view; é a meta do T2).
"""

import os
import time
from uuid import uuid4

import httpx
import pika
import pytest

from conftest import DATABASE_URL, RABBITMQ_URL, ROTA, cabecalhos_da_unidade, nova_notificacao
from test_alertas import (
    DLQ_AGREGACAO,
    FILA_AGREGACAO,
    Broker,
    mensagens_invalidas,
)

AGREGACAO_PRONTIDAO_URL = os.getenv(
    "AGREGACAO_PRONTIDAO_URL", "http://localhost:8002/ready"
)
ESPERA_MV_S = float(os.getenv("AGREGACAO_ESPERA_MV_S", "10"))
ESPERA_CASOS_S = 15.0


@pytest.fixture(scope="module")
def banco_agregacao():
    """Conexão com o PostgreSQL; pula se a Agregação não estiver pronta."""
    try:
        resposta = httpx.get(AGREGACAO_PRONTIDAO_URL, timeout=5)
        pronta = resposta.status_code == 200
        detalhe = resposta.text
    except httpx.HTTPError as erro:
        pronta, detalhe = False, str(erro)
    if not pronta:
        pytest.skip(
            f"Serviço de Agregação não está pronto em {AGREGACAO_PRONTIDAO_URL} "
            f"({detalhe}). Suba com: "
            "docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d"
        )
    psycopg = pytest.importorskip("psycopg")
    try:
        conexao = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL fora do ar (confira DATABASE_URL com a senha do .env)")
    with conexao:
        for objeto in ("casos", "mv_casos_bairro_semana", "mv_casos_municipio_semana"):
            if conexao.execute("SELECT to_regclass(%s)", (objeto,)).fetchone()[0] is None:
                pytest.skip(f"{objeto} não existe (Serviço de Agregação pendente)")
        yield conexao


@pytest.fixture
def broker_agregacao(banco_agregacao):
    try:
        conexao = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    except pika.exceptions.AMQPConnectionError:
        pytest.skip(f"RabbitMQ fora do ar em {RABBITMQ_URL}")
    canal = conexao.channel()
    canal.confirm_delivery()
    broker = Broker(canal)
    if broker.consumidores(FILA_AGREGACAO) == 0:
        conexao.close()
        pytest.skip(f"ninguém consome {FILA_AGREGACAO}")
    yield broker
    conexao.close()


def _esperar(funcao, condicao, prazo_s: float):
    fim = time.monotonic() + prazo_s
    valor = funcao()
    while not condicao(valor) and time.monotonic() < fim:
        time.sleep(0.2)
        valor = funcao()
    return valor


def _gravados(banco, ids) -> int:
    return banco.execute(
        "SELECT count(*) FROM casos WHERE notificacao_id = ANY(%s::uuid[])", (list(ids),)
    ).fetchone()[0]


def test_notificacao_aparece_em_casos_e_na_view_do_bairro(ingestao, banco_agregacao):
    """3 notificações distintas + 1 reenvio num bairro único: total 3 na view."""
    banco = banco_agregacao
    bairro = f"AGR-{uuid4().hex[:8]}"
    corpos = [nova_notificacao(bairro=bairro) for _ in range(3)]
    codigos = [
        ingestao.post(ROTA, json=c, headers=cabecalhos_da_unidade()).status_code
        for c in corpos
    ]
    reenvio = ingestao.post(ROTA, json=corpos[0], headers=cabecalhos_da_unidade())
    ultima_aceita = time.monotonic()
    assert codigos == [202, 202, 202]
    assert reenvio.status_code == 200

    ids = [c["notificacao_id"] for c in corpos]
    assert _esperar(lambda: _gravados(banco, ids), lambda n: n >= 3, ESPERA_CASOS_S) == 3

    linhas = banco.execute(
        "SELECT DISTINCT agravo, municipio_ibge, semana_epidemiologica "
        "FROM casos WHERE bairro = %s",
        (bairro,),
    ).fetchall()
    assert len(linhas) == 1
    agravo, municipio, semana = linhas[0]
    assert (agravo, municipio) == ("dengue", "2507507")

    def total_na_view():
        linha = banco.execute(
            "SELECT total FROM mv_casos_bairro_semana WHERE agravo = %s "
            "AND municipio_ibge = %s AND bairro = %s AND semana = %s",
            (agravo, municipio, bairro, semana),
        ).fetchone()
        return linha[0] if linha else 0

    # Espera um pouco além do prazo para distinguir "atrasou" de "não apareceu".
    total = _esperar(total_na_view, lambda t: t >= 3, ESPERA_MV_S + 10)
    visivel_apos_s = time.monotonic() - ultima_aceita
    assert total == 3
    assert visivel_apos_s <= ESPERA_MV_S, (
        f"apareceu na view {visivel_apos_s:.1f} s depois da última 202 "
        f"(prazo {ESPERA_MV_S:g} s)"
    )

    # O refresh marca visivel_em; o atraso fim a fim de cada caso fica registrado.
    sem_visivel = _esperar(
        lambda: banco.execute(
            "SELECT count(*) FROM casos WHERE bairro = %s AND visivel_em IS NULL", (bairro,)
        ).fetchone()[0],
        lambda n: n == 0,
        5,
    )
    assert sem_visivel == 0
    no_municipio = banco.execute(
        "SELECT total FROM mv_casos_municipio_semana "
        "WHERE agravo = %s AND municipio_ibge = %s AND semana = %s",
        (agravo, municipio, semana),
    ).fetchone()
    assert no_municipio is not None and no_municipio[0] >= 3


def test_t5_invalidas_terminam_na_dlq_da_agregacao_com_o_motivo(
    broker_agregacao, banco_agregacao
):
    """JSON malformado, fora do contrato e município 9999999: DLQ com x-motivo."""
    enviadas = {}
    for motivo, corpo in mensagens_invalidas():
        message_id = str(uuid4())
        broker_agregacao.publicar(corpo, message_id)
        enviadas[message_id] = motivo

    na_dlq = broker_agregacao.retirar_da_dlq(DLQ_AGREGACAO, set(enviadas))

    assert set(na_dlq) == set(enviadas), "nem todas as inválidas chegaram à DLQ"
    for message_id, motivo in enviadas.items():
        assert na_dlq[message_id]["x-motivo"] == motivo
        assert na_dlq[message_id]["x-fila-origem"] == FILA_AGREGACAO
    # Nenhum caso de município fora da tabela (a FK também impediria).
    assert banco_agregacao.execute(
        "SELECT count(*) FROM casos WHERE municipio_ibge = '9999999'"
    ).fetchone()[0] == 0


def test_t5_municipio_inexistente_aceito_pela_ingestao_vai_para_a_dlq_da_agregacao(
    ingestao, broker_agregacao, banco_agregacao
):
    """Ponta a ponta: 202 na Ingestão (formato válido), DLQ na Agregação (domínio)."""
    corpo = nova_notificacao(municipio_ibge="9999999")
    resposta = ingestao.post(ROTA, json=corpo, headers=cabecalhos_da_unidade())
    assert resposta.status_code == 202

    na_dlq = broker_agregacao.retirar_da_dlq(DLQ_AGREGACAO, {corpo["notificacao_id"]})
    assert na_dlq[corpo["notificacao_id"]]["x-motivo"] == "municipio_inexistente"
    assert na_dlq[corpo["notificacao_id"]]["x-fila-origem"] == FILA_AGREGACAO
    assert _gravados(banco_agregacao, [corpo["notificacao_id"]]) == 0
