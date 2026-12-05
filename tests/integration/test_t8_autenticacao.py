"""T8: autenticação e autorização no Gateway (Kong), com JWT por unidade.

Só roda quando GATEWAY_URL está definido (ex.: http://localhost:8000). Variáveis:

- GATEWAY_URL: URL do Kong (porta publicada no host)
- TOKENS_ARQUIVO: JSON {consumer: jwt} gerado por scripts/gerar_tokens.py
  (padrão: gateway/tokens.json)
- JWT_SEGREDO_MESTRE: segredo mestre; necessário só para forjar tokens
  (assinatura errada, expirado, consumer inexistente). Sem ele, esses testes
  são pulados.

Cada teste usa uma unidade diferente para não esbarrar no limite de 20 req/s
por consumer.
"""

import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

from conftest import ROTA, nova_notificacao

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts"))
import gerar_tokens  # noqa: E402

GATEWAY_URL = os.getenv("GATEWAY_URL")
TOKENS_ARQUIVO = Path(os.getenv("TOKENS_ARQUIVO", str(RAIZ / "gateway" / "tokens.json")))
SEGREDO_MESTRE = os.getenv("JWT_SEGREDO_MESTRE")

pytestmark = pytest.mark.skipif(
    not GATEWAY_URL, reason="GATEWAY_URL não definido (T8 exige o Kong no ar)"
)

exige_mestre = pytest.mark.skipif(
    not SEGREDO_MESTRE, reason="JWT_SEGREDO_MESTRE não definido (não há como forjar tokens)"
)


@pytest.fixture(scope="module")
def gateway():
    with httpx.Client(base_url=GATEWAY_URL, timeout=10) as cliente:
        yield cliente


@pytest.fixture(scope="module")
def tokens() -> dict:
    if not TOKENS_ARQUIVO.is_file():
        pytest.skip(f"{TOKENS_ARQUIVO} não existe (rode scripts/gerar_tokens.py)")
    return json.loads(TOKENS_ARQUIVO.read_text(encoding="utf-8"))


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _jwt_forjado(consumer: str, segredo: str, agora: int | None = None, validade_dias: int = 1):
    return gerar_tokens.gerar_jwt(consumer, segredo, validade_dias, agora=agora)


def test_t8_sem_authorization_e_recusado(gateway, espia):
    """Sem credencial o Gateway responde 401 e a requisição não chega à Ingestão."""
    corpo = nova_notificacao()
    resposta = gateway.post(ROTA, json=corpo)
    assert resposta.status_code == 401
    assert resposta.json() == {"message": "Unauthorized"}
    assert espia.coletar(corpo["notificacao_id"], espera_s=1.0) == []


def test_t8_jwt_na_query_string_e_recusado(gateway, tokens, espia):
    """Token válido em ?jwt= (sem cabeçalho) é recusado: só vale o Authorization."""
    corpo = nova_notificacao()
    resposta = gateway.post(ROTA, json=corpo, params={"jwt": tokens["unidade-023"]})
    assert resposta.status_code == 401
    assert espia.coletar(corpo["notificacao_id"], espera_s=1.0) == []


def test_t8_bearer_malformado_e_recusado(gateway):
    """Um Bearer que nem é JWT é recusado com 401."""
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer("abc"))
    assert resposta.status_code == 401
    assert resposta.json() == {"message": "Bad token; invalid JSON"}


@exige_mestre
def test_t8_assinatura_com_outro_segredo_e_recusada(gateway):
    """JWT de unidade-020 assinado com segredo alheio: 401 (assinatura inválida)."""
    token = _jwt_forjado("unidade-020", "segredo-errado-" + "x" * 32)
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer(token))
    assert resposta.status_code == 401
    assert resposta.json() == {"message": "Invalid signature"}


@exige_mestre
def test_t8_token_expirado_e_recusado(gateway):
    """Assinatura correta, mas exp no passado: o Kong verifica exp e responde 401."""
    consumer = "unidade-021"
    segredo = gerar_tokens.derivar_segredo(SEGREDO_MESTRE, consumer)
    token = _jwt_forjado(consumer, segredo, agora=int(time.time()) - 3 * 86400, validade_dias=1)
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer(token))
    assert resposta.status_code == 401
    # O plugin jwt distingue o motivo: aqui é o exp, não a assinatura.
    assert resposta.json() == {"exp": "token expired"}


@exige_mestre
def test_t8_consumer_inexistente_e_recusado(gateway):
    """iss de uma unidade que não está cadastrada (unidade-999): 401."""
    consumer = "unidade-999"
    token = _jwt_forjado(consumer, gerar_tokens.derivar_segredo(SEGREDO_MESTRE, consumer))
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer(token))
    assert resposta.status_code == 401
    assert resposta.json() == {"message": "No credentials found for given 'iss'"}


def test_t8_token_valido_de_unidade_e_aceito(gateway, tokens, espia):
    """JWT válido de unidade-022 passa pelo Gateway e a Ingestão aceita (202).

    Usa a fila espiã porque, sem nenhuma fila ligada à exchange, a Ingestão
    responde 503 de propósito (publicação mandatory).
    """
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer(tokens["unidade-022"]))
    assert resposta.status_code == 202, resposta.text


def test_t8_token_do_painel_nao_pode_notificar(gateway, tokens):
    """O painel está no grupo `painel`, fora do ACL de notificações: 403."""
    resposta = gateway.post(ROTA, json=nova_notificacao(), headers=_bearer(tokens["painel"]))
    assert resposta.status_code == 403
    assert resposta.json()["message"] == "You cannot consume this service"


def test_t8_cabecalho_falso_de_consumer_e_sobrescrito(gateway, tokens, espia):
    """unidade-001 envia X-Consumer-Username: unidade-002; o evento sai como unidade-001.

    Prova que a identidade vem do JWT validado pelo Kong, não do que o cliente declara.
    """
    corpo = nova_notificacao()
    cabecalhos = {**_bearer(tokens["unidade-001"]), "X-Consumer-Username": "unidade-002"}
    resposta = gateway.post(ROTA, json=corpo, headers=cabecalhos)
    assert resposta.status_code == 202, resposta.text

    [(_, evento)] = espia.coletar(corpo["notificacao_id"])
    assert evento["unidade_id"] == "unidade-001"
