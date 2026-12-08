"""Ciclo de refresh das Materialized Views e medição do atraso fim a fim."""

import asyncio

import pytest
from prometheus_client import REGISTRY

from app.refresh import AtualizadorViews
from app.repositorio import ResultadoRefresh

LOTE_MAX = 1000


def amostra(nome: str, rotulos: dict | None = None) -> float:
    return REGISTRY.get_sample_value(nome, rotulos or {}) or 0.0


def refresh(resultado: str) -> float:
    return amostra("alertasus_refresh_views_total", {"resultado": resultado})


def atrasos_observados() -> float:
    return amostra("atraso_fim_a_fim_segundos_count")


@pytest.fixture
def atualizador(repositorio) -> AtualizadorViews:
    return AtualizadorViews(repositorio, intervalo_s=3.0, lote_max=LOTE_MAX)


def test_refresh_executado_observa_os_atrasos(atualizador, repositorio):
    repositorio.resultado_refresh = ResultadoRefresh(True, 0.2, (1.5, 2.5, 4.0))
    ok, contagem = refresh("ok"), atrasos_observados()
    soma = amostra("atraso_fim_a_fim_segundos_sum")
    ate_3s = amostra("atraso_fim_a_fim_segundos_bucket", {"le": "3.0"})

    asyncio.run(atualizador.ciclo())

    assert refresh("ok") == ok + 1
    assert atrasos_observados() == contagem + 3
    assert amostra("atraso_fim_a_fim_segundos_sum") == pytest.approx(soma + 8.0)
    assert amostra(
        "atraso_fim_a_fim_segundos_bucket", {"le": "3.0"}
    ) == ate_3s + 2
    assert repositorio.lotes_pedidos == [LOTE_MAX]


def test_refresh_executado_atualiza_o_ultimo_sucesso(atualizador, repositorio):
    repositorio.resultado_refresh = ResultadoRefresh(True, 0.1, ())
    assert atualizador.ultimo_sucesso is None

    asyncio.run(atualizador.ciclo())

    assert atualizador.ultimo_sucesso is not None
    assert amostra(
        "alertasus_refresh_views_ultimo_sucesso_timestamp"
    ) == pytest.approx(atualizador.ultimo_sucesso)


def test_atraso_negativo_e_registrado_como_zero(atualizador, repositorio):
    """Relógio da unidade adiantado: enviado_em depois de visivel_em."""
    repositorio.resultado_refresh = ResultadoRefresh(True, 0.1, (-2.0,))
    soma = amostra("atraso_fim_a_fim_segundos_sum")
    contagem = atrasos_observados()

    asyncio.run(atualizador.ciclo())

    assert atrasos_observados() == contagem + 1
    assert amostra("atraso_fim_a_fim_segundos_sum") == pytest.approx(soma)


def test_trava_com_outra_replica_conta_como_ignorado(atualizador, repositorio):
    repositorio.resultado_refresh = ResultadoRefresh(executado=False)
    ignorado, ok, contagem = refresh("ignorado"), refresh("ok"), atrasos_observados()

    asyncio.run(atualizador.ciclo())

    assert refresh("ignorado") == ignorado + 1
    assert refresh("ok") == ok
    assert atrasos_observados() == contagem
    assert atualizador.ultimo_sucesso is None


def test_falha_no_refresh_conta_como_erro_sem_propagar(atualizador, repositorio):
    repositorio.resultado_refresh = ConnectionError("PostgreSQL fora do ar")
    erro, ok = refresh("erro"), refresh("ok")

    asyncio.run(atualizador.ciclo())  # não levanta

    assert refresh("erro") == erro + 1
    assert refresh("ok") == ok
    assert atualizador.ultimo_sucesso is None


def test_iniciar_e_fechar_cancelam_o_laco(repositorio):
    async def cenario() -> None:
        atualizador = AtualizadorViews(repositorio, intervalo_s=0.01, lote_max=10)
        atualizador.iniciar()
        await asyncio.sleep(0.05)
        await atualizador.fechar()

    asyncio.run(cenario())
    assert len(repositorio.lotes_pedidos) >= 2
    assert set(repositorio.lotes_pedidos) == {10}
