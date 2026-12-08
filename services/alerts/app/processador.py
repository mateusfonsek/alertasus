"""Regra de negócio do Serviço de Alertas: contar casos e disparar o alerta."""

import json
import logging

from pydantic import ValidationError

from app.consumidor import FalhaDefinitiva
from app.contrato import MUNICIPIOS_REFERENCIA, Agravo, EventoNotificacao
from app.metricas import ALERTAS

log = logging.getLogger("alertasus.alertas")

MOTIVO_JSON_INVALIDO = "json_invalido"
MOTIVO_FORA_DO_CONTRATO = "fora_do_contrato"
MOTIVO_MUNICIPIO_INEXISTENTE = "municipio_inexistente"


def interpretar(corpo: bytes) -> EventoNotificacao:
    """Valida formato e domínio (seção 3 do contrato); erro aqui não tem retry."""
    try:
        dados = json.loads(corpo)
    except (UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise FalhaDefinitiva(MOTIVO_JSON_INVALIDO, str(erro)) from erro
    try:
        evento = EventoNotificacao.model_validate(dados)
    except ValidationError as erro:
        campos = ", ".join(".".join(map(str, e["loc"])) or "corpo" for e in erro.errors())
        raise FalhaDefinitiva(MOTIVO_FORA_DO_CONTRATO, f"campos: {campos}") from erro
    if evento.municipio_ibge not in MUNICIPIOS_REFERENCIA:
        raise FalhaDefinitiva(
            MOTIVO_MUNICIPIO_INEXISTENTE,
            f"municipio_ibge {evento.municipio_ibge} fora da tabela de referência",
        )
    return evento


class ProcessadorAlertas:
    def __init__(self, repositorio, limiares: dict[Agravo, int]) -> None:
        self._repositorio = repositorio
        self._limiares = limiares

    async def processar(self, corpo: bytes) -> str:
        """Devolve o resultado para as métricas: "ok" ou "duplicada"."""
        evento = interpretar(corpo)
        limiar = self._limiares.get(evento.agravo)
        registro = await self._repositorio.registrar(evento, limiar)
        if registro.duplicada:
            log.info(
                "evento já processado; descartado",
                extra={"contexto": {"notificacao_id": str(evento.notificacao_id)}},
            )
            return "duplicada"
        if registro.alerta_disparado:
            ALERTAS.labels(evento.agravo.value).inc()
            log.warning(
                "alerta de surto disparado",
                extra={
                    "contexto": {
                        "notificacao_id": str(evento.notificacao_id),
                        "agravo": evento.agravo.value,
                        "municipio_ibge": evento.municipio_ibge,
                        "bairro": evento.bairro,
                        "semana": evento.semana_epidemiologica,
                        "total": registro.total,
                        "limiar": limiar,
                    }
                },
            )
        return "ok"
