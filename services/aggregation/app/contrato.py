"""Evento consumido pelo Serviço de Agregação (contrato versão 1).

Visão do consumidor de docs/contratos/evento-notificacao.md: valida o formato
do evento (as regras de domínio da seção 3 ficam no processador). Ao contrário
da Ingestão, campos desconhecidos são ignorados, para o contrato poder ganhar
campos opcionais sem quebrar este consumidor (seção 5).
"""

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Agravo(StrEnum):
    DENGUE = "dengue"
    CHIKUNGUNYA = "chikungunya"
    SINDROME_GRIPAL = "sindrome_gripal"


# Os municípios de referência (seção 4 do contrato) ficam na tabela municipios
# do PostgreSQL, semeada por esquema.sql; o processador valida contra ela.


class EventoNotificacao(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    evento_id: UUID
    tipo: Literal["notificacao.recebida"]
    versao: Literal[1]
    notificacao_id: UUID
    unidade_id: str = Field(min_length=1)
    agravo: Agravo
    municipio_ibge: str = Field(pattern=r"^\d{7}$")
    bairro: str = Field(min_length=1, max_length=100)
    semana_epidemiologica: str = Field(pattern=r"^\d{4}-\d{2}$")
    data_inicio_sintomas: date
    data_notificacao: date
    enviado_em: AwareDatetime
    recebido_em: AwareDatetime
