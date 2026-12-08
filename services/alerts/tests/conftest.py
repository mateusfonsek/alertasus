"""Implementações falsas do PostgreSQL e do RabbitMQ para os testes unitários."""

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.repositorio import Registro


class RepositorioFalso:
    """Mesma semântica do RepositorioAlertas, em memória."""

    def __init__(self) -> None:
        self.processadas: set = set()
        self.contagem: dict[tuple, int] = {}
        self.alertas: dict[tuple, dict] = {}
        self.indisponivel = False

    async def registrar(self, evento, limiar):
        if self.indisponivel:
            raise ConnectionError("PostgreSQL fora do ar (simulado)")
        if evento.notificacao_id in self.processadas:
            return Registro(duplicada=True)
        self.processadas.add(evento.notificacao_id)
        regiao = (
            evento.agravo.value,
            evento.municipio_ibge,
            evento.bairro,
            evento.semana_epidemiologica,
        )
        total = self.contagem.get(regiao, 0) + 1
        self.contagem[regiao] = total
        disparado = False
        if limiar is not None and total >= limiar and regiao not in self.alertas:
            self.alertas[regiao] = {"total_no_disparo": total, "limiar": limiar}
            disparado = True
        return Registro(duplicada=False, total=total, alerta_disparado=disparado)

    async def pronto(self) -> bool:
        return not self.indisponivel

    async def fechar(self) -> None:
        pass


class MensagemFalsa:
    """Subconjunto de aio_pika.IncomingMessage usado pelo consumidor."""

    def __init__(self, corpo: bytes, cabecalhos: dict | None = None) -> None:
        self.body = corpo
        self.headers = cabecalhos or {}
        self.message_id = str(uuid4())
        self.content_type = "application/json"
        self.type = "notificacao.recebida"
        self.timestamp = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        self.confirmada = False
        self.devolvida = False

    async def ack(self) -> None:
        self.confirmada = True

    async def nack(self, requeue: bool = True) -> None:
        self.devolvida = requeue


class PublicadorFalso:
    def __init__(self) -> None:
        self.publicadas: list[tuple[str, object]] = []
        self.falhar = False

    async def __call__(self, fila: str, mensagem) -> None:
        if self.falhar:
            raise ConnectionError("broker fora do ar (simulado)")
        self.publicadas.append((fila, mensagem))


class ConexaoFalsa:
    def __init__(self) -> None:
        self.consumindo = True

    def pronto(self) -> bool:
        return self.consumindo

    async def fechar(self) -> None:
        pass


CONFIG_TESTE = Config()


def novo_evento(**alteracoes) -> dict:
    """Evento válido segundo o contrato; alterações sobrescrevem campos."""
    evento = {
        "evento_id": str(uuid4()),
        "tipo": "notificacao.recebida",
        "versao": 1,
        "notificacao_id": str(uuid4()),
        "unidade_id": "unidade-001",
        "agravo": "dengue",
        "municipio_ibge": "2507507",
        "bairro": "Mangabeira",
        "semana_epidemiologica": "2026-48",
        "data_inicio_sintomas": "2026-11-30",
        "data_notificacao": "2026-12-01",
        "enviado_em": "2026-12-01T10:00:00Z",
        "recebido_em": "2026-12-01T10:00:00.050Z",
    }
    evento.update(alteracoes)
    return evento


def corpo(evento: dict) -> bytes:
    return json.dumps(evento).encode("utf-8")


@pytest.fixture
def repositorio() -> RepositorioFalso:
    return RepositorioFalso()


@pytest.fixture
def conexao() -> ConexaoFalsa:
    return ConexaoFalsa()


@pytest.fixture
def publicador() -> PublicadorFalso:
    return PublicadorFalso()


@pytest.fixture
def cliente(repositorio, conexao):
    app = create_app(CONFIG_TESTE, repositorio=repositorio, conexao=conexao)
    with TestClient(app) as cliente_http:
        yield cliente_http
