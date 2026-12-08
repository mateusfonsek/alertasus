"""Leitura dos limiares de alerta (LIMIARES)."""

import pytest

from app.config import LIMIARES_PADRAO, ler_limiares
from app.contrato import Agravo


@pytest.mark.parametrize("texto", [None, "", "   "])
def test_sem_valor_usa_o_padrao(texto):
    assert ler_limiares(texto) == {Agravo(k): v for k, v in LIMIARES_PADRAO.items()}


def test_valor_informado_substitui_o_padrao():
    assert ler_limiares('{"dengue": 10}') == {Agravo.DENGUE: 10}


@pytest.mark.parametrize(
    "texto",
    [
        "[50]",
        '{"covid": 10}',
        '{"dengue": 0}',
        '{"dengue": "50"}',
        '{"dengue": true}',
        "nao e json",
    ],
)
def test_valor_invalido_falha_na_partida(texto):
    with pytest.raises(ValueError):
        ler_limiares(texto)
