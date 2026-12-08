"""Evento consumido pelo Serviço de Alertas (contrato versão 1).

Visão do consumidor de docs/contratos/evento-notificacao.md: valida o formato
do evento e aplica as regras de domínio da seção 3 do contrato. Ao contrário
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


# Seção 4 do contrato. Um município fora desta lista é falha definitiva (DLQ).
MUNICIPIOS_REFERENCIA = frozenset(
    {
        "2507507",  # João Pessoa
        "2504009",  # Campina Grande
        "2513703",  # Santa Rita
        "2501807",  # Bayeux
        "2503209",  # Cabedelo
        "2510808",  # Patos
        "2516201",  # Sousa
        "2503704",  # Cajazeiras
    }
)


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
