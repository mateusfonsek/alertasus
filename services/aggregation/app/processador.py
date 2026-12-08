"""Regra de negócio do Serviço de Agregação: validar e gravar o caso."""

import json
import logging

from pydantic import ValidationError

from app.consumidor import FalhaDefinitiva
from app.contrato import EventoNotificacao

log = logging.getLogger("alertasus.agregacao")

MOTIVO_JSON_INVALIDO = "json_invalido"
MOTIVO_FORA_DO_CONTRATO = "fora_do_contrato"
MOTIVO_MUNICIPIO_INEXISTENTE = "municipio_inexistente"


class MunicipioInexistente(Exception):
    """O banco recusou o município (chave estrangeira para municipios)."""


def interpretar(corpo: bytes, municipios: frozenset[str]) -> EventoNotificacao:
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
    if evento.municipio_ibge not in municipios:
        raise FalhaDefinitiva(
            MOTIVO_MUNICIPIO_INEXISTENTE,
            f"municipio_ibge {evento.municipio_ibge} fora da tabela municipios",
        )
    return evento


class ProcessadorAgregacao:
    def __init__(self, repositorio, municipios: frozenset[str]) -> None:
        self._repositorio = repositorio
        self._municipios = municipios

    async def processar(self, corpo: bytes) -> str:
        """Devolve o resultado para as métricas: "ok" ou "duplicada"."""
        evento = interpretar(corpo, self._municipios)
        try:
            gravado = await self._repositorio.gravar_caso(evento)
        except MunicipioInexistente as erro:
            # Defesa extra: a tabela mudou depois da partida do serviço.
            raise FalhaDefinitiva(MOTIVO_MUNICIPIO_INEXISTENTE, str(erro)) from erro
        if not gravado:
            log.info(
                "evento já gravado; descartado",
                extra={"contexto": {"notificacao_id": str(evento.notificacao_id)}},
            )
            return "duplicada"
        return "ok"
