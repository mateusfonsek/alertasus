"""T11 — Retry transitório: com o PostgreSQL parado 10 s, nada vai para a DLQ.

Envia N notificações pela Ingestão, todas num bairro único (T11-xxxxxxxx), e
para o PostgreSQL durante o envio. As mensagens consumidas com o banco fora do
ar falham de forma transitória, passam pela fila agregacao.retry (TTL 5 s) e
são gravadas quando o banco volta. Passa se:

- COUNT(*) em casos para o bairro = notificações aceitas (202);
- o contador alertasus_eventos_processados_total{resultado="retry"} da
  Agregação aumentou (prova de que o retry aconteceu);
- nenhuma mensagem nova em agregacao.dlq (contagem da fila pela API de
  gerenciamento e contador alertasus_eventos_dlq_total).

O efeito no Serviço de Alertas, que usa o mesmo PostgreSQL, é registrado à
parte (não entra no critério).

    python tests/resilience/t11_retry_transitorio.py
    python tests/resilience/t11_retry_transitorio.py --quantidade 500 --taxa 50 --parado-por 10

Variáveis de ambiente: INGESTAO_URL (padrão http://localhost:8001), DATABASE_URL,
RABBITMQ_USER, RABBITMQ_PASS, RABBITMQ_API_URL (padrão http://localhost:15672),
AGREGACAO_URL (padrão http://localhost:8002), ALERTAS_URL (padrão
http://localhost:8003) e TOKENS_ARQUIVO (opcional: passa pelo Gateway).
"""

import argparse
import asyncio
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg

import agregacao_comum as comum
from t3_zero_perda import (
    UNIDADES,
    Execucao,
    _cabecalhos_por_unidade,
    _compose,
    _enviar,
    _mensagens_na_fila,
)

FILA = "agregacao.notificacoes"
FILA_RETRY = "agregacao.retry"
DLQ = "agregacao.dlq"
DLQ_ALERTAS = "alertas.dlq"
ALERTAS_URL = os.getenv("ALERTAS_URL", "http://localhost:8003")
SAIDA_PADRAO = comum.DADOS / "t11-retry-transitorio.txt"
MUNICIPIO = "2507507"


def _argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--quantidade", type=int, default=300, help="notificações (N)")
    parser.add_argument("--taxa", type=float, default=50.0, help="notificações/s")
    parser.add_argument("--parar-em", type=float, default=2.0,
                        help="segundos após o início do envio")
    parser.add_argument("--parado-por", type=float, default=10.0, help="segundos")
    parser.add_argument("--espera", type=float, default=150.0,
                        help="espera máxima, depois de religar o banco, até gravar tudo (s)")
    parser.add_argument("--agregacao-url", default=comum.AGREGACAO_URL)
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    return parser.parse_args()


def _notificacao(bairro: str) -> dict:
    hoje = date.today().isoformat()
    return {
        "notificacao_id": str(uuid4()),
        "agravo": "dengue",
        "municipio_ibge": MUNICIPIO,
        "bairro": bairro,
        "data_inicio_sintomas": hoje,
        "data_notificacao": hoje,
        "enviado_em": datetime.now(timezone.utc).isoformat(),
    }


async def enviar(args, bairro: str, execucao: Execucao) -> None:
    cabecalhos = _cabecalhos_por_unidade()
    limites = httpx.Limits(max_connections=100, max_keepalive_connections=100)
    url = os.getenv("INGESTAO_URL", "http://localhost:8001")
    async with httpx.AsyncClient(base_url=url, timeout=10, limits=limites) as cliente:
        tarefas = []
        for i in range(args.quantidade):
            atraso = execucao.inicio + i / args.taxa - time.monotonic()
            if atraso > 0:
                await asyncio.sleep(atraso)
            tarefas.append(asyncio.create_task(
                _enviar(cliente, _notificacao(bairro), cabecalhos[i % UNIDADES], execucao)
            ))
        await asyncio.gather(*tarefas)
    execucao.registrar(f"envio encerrado: {args.quantidade} notificações enviadas")


async def parar_postgres(args, execucao: Execucao) -> None:
    await asyncio.sleep(args.parar_em)
    await asyncio.to_thread(_compose, "stop", "postgres")
    execucao.registrar("postgres parado")
    fim = time.monotonic() + args.parado_por
    while time.monotonic() < fim:
        try:
            retidas = await asyncio.to_thread(_mensagens_na_fila, FILA_RETRY)
            execucao.fila_maxima = max(execucao.fila_maxima, retidas)
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)
    await asyncio.to_thread(_compose, "start", "postgres")
    execucao.registrar(f"postgres religado (parado por ~{args.parado_por:g} s)")


def _conectar():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, connect_timeout=3)


def _contar(sql_: str, parametros) -> int | None:
    """Contagem no banco; None se ele ainda não aceita conexões (ou sem a tabela)."""
    try:
        with _conectar() as conexao:
            return conexao.execute(sql_, parametros).fetchone()[0]
    except psycopg.Error:
        return None


def esperar_gravacao(args, bairro: str, execucao: Execucao) -> int:
    esperado = len(execucao.aceitas)
    consulta = "SELECT count(*) FROM casos WHERE bairro = %s"
    fim = time.monotonic() + args.espera
    while time.monotonic() < fim:
        gravadas = _contar(consulta, (bairro,))
        try:
            pendentes = _mensagens_na_fila(FILA) + _mensagens_na_fila(FILA_RETRY)
        except httpx.HTTPError:
            pendentes = 0
        if gravadas is not None and gravadas >= esperado and pendentes == 0:
            break
        time.sleep(2)
    gravadas = _contar(consulta, (bairro,)) or 0
    execucao.registrar(f"espera encerrada: {gravadas} casos gravados no bairro {bairro}")
    return gravadas


def _metricas_alertas() -> comum.Amostras | None:
    try:
        resposta = httpx.get(f"{ALERTAS_URL.rstrip('/')}/metrics", timeout=5)
        resposta.raise_for_status()
    except httpx.HTTPError:
        return None
    return comum.interpretar(resposta.text)


def _diferenca(antes, depois, nome: str, **rotulos) -> float:
    return comum.valor(depois, nome, **rotulos) - comum.valor(antes, nome, **rotulos)


def _verificar_preparo(args) -> None:
    for variavel in ("DATABASE_URL", "RABBITMQ_USER", "RABBITMQ_PASS"):
        if not os.getenv(variavel):
            sys.exit(f"defina {variavel} (veja tests/README.md, seção T11)")
    with _conectar() as conexao:
        if conexao.execute("SELECT to_regclass('public.casos')").fetchone()[0] is None:
            sys.exit("tabela casos não existe: o Serviço de Agregação está no ar?")
    api = os.getenv("RABBITMQ_API_URL", "http://localhost:15672")
    fila = httpx.get(
        f"{api}/api/queues/%2F/{FILA}",
        auth=(os.environ["RABBITMQ_USER"], os.environ["RABBITMQ_PASS"]),
        timeout=5,
    )
    fila.raise_for_status()
    if fila.json().get("consumers", 0) == 0:
        sys.exit(f"ninguém consome {FILA}: suba o Serviço de Agregação")
    comum.ler_metricas(args.agregacao_url)  # falha cedo se /metrics não responder


async def principal(args) -> int:
    _verificar_preparo(args)
    bairro = f"T11-{uuid4().hex[:8]}"
    rel = comum.Relatorio("T11 — retry transitório (Serviço de Agregação)", args.saida)
    rel.escrever(
        f"envio: {args.quantidade} notificações a {args.taxa:g}/s no bairro {bairro} "
        f"(município {MUNICIPIO}); postgres parado em t={args.parar_em:g}s "
        f"por {args.parado_por:g}s"
    )
    rel.escrever("")

    agregacao_antes = comum.ler_metricas(args.agregacao_url)
    alertas_antes = _metricas_alertas()
    dlq_antes = _mensagens_na_fila(DLQ)
    dlq_alertas_antes = _mensagens_na_fila(DLQ_ALERTAS)

    execucao = Execucao()
    execucao.registrar("envio iniciado")
    await asyncio.gather(enviar(args, bairro, execucao), parar_postgres(args, execucao))
    gravadas = await asyncio.to_thread(esperar_gravacao, args, bairro, execucao)
    # A API de gerenciamento atualiza as contagens das filas a cada ~5 s.
    await asyncio.sleep(6)

    agregacao_depois = comum.ler_metricas(args.agregacao_url)
    alertas_depois = _metricas_alertas()
    dlq_depois = _mensagens_na_fila(DLQ)
    dlq_alertas_depois = _mensagens_na_fila(DLQ_ALERTAS)
    ids = execucao.aceitas
    presentes = _contar(
        "SELECT count(*) FROM casos WHERE notificacao_id = ANY(%s::uuid[])", (ids,)
    ) or 0

    rel.linhas.extend(execucao.linha_do_tempo)  # já impressas; só entram no arquivo

    def eventos(resultado: str) -> float:
        return _diferenca(
            agregacao_antes, agregacao_depois, comum.EVENTOS, resultado=resultado
        )

    retry = eventos("retry")
    dlq_metrica = eventos("dlq")
    dlq_motivos = {
        motivo: v - comum.por_rotulo(agregacao_antes, comum.EVENTOS_DLQ, "motivo").get(motivo, 0)
        for motivo, v in comum.por_rotulo(agregacao_depois, comum.EVENTOS_DLQ, "motivo").items()
    }
    dlq_motivos = {m: v for m, v in dlq_motivos.items() if v}
    reiniciou = any(
        comum.valor(agregacao_depois, comum.EVENTOS, resultado=r)
        < comum.valor(agregacao_antes, comum.EVENTOS, resultado=r)
        for r in ("ok", "retry", "duplicada", "dlq")
    )
    aceitas = len(ids)
    respostas = ", ".join(f"{k}: {v}" for k, v in sorted(execucao.respostas.items()))

    rel.escrever("\nResultado (Agregação)")
    rel.tabela({
        "respostas da Ingestão": respostas,
        "aceitas (202)": aceitas,
        f"casos no bairro {bairro}": gravadas,
        "aceitas presentes em casos": presentes,
        "eventos ok (delta)": f"{eventos('ok'):.0f}",
        "eventos retry (delta)": f"{retry:.0f}",
        "eventos dlq (delta, métrica)": f"{dlq_metrica:.0f}"
        + (f" {dlq_motivos}" if dlq_motivos else ""),
        f"mensagens em {FILA_RETRY} (máximo)": execucao.fila_maxima,
        f"mensagens em {DLQ} (antes → depois)": f"{dlq_antes} → {dlq_depois}",
    })
    if reiniciou:
        rel.escrever(
            "  ATENÇÃO: algum contador diminuiu: o Serviço de Agregação reiniciou "
            "durante o teste e os deltas das métricas não valem"
        )

    rel.escrever("\nEfeito no Serviço de Alertas (mesmo PostgreSQL; fora do critério)")
    alertas_proc = _contar(
        "SELECT count(*) FROM alertas_processadas WHERE notificacao_id = ANY(%s::uuid[])",
        (ids,),
    )
    efeito = {
        "aceitas presentes em alertas_processadas": (
            alertas_proc if alertas_proc is not None else "n/d"
        ),
        f"mensagens em {DLQ_ALERTAS} (antes → depois)": (
            f"{dlq_alertas_antes} → {dlq_alertas_depois}"
        ),
    }
    if alertas_antes is not None and alertas_depois is not None:
        for resultado in ("ok", "retry", "dlq"):
            efeito[f"eventos {resultado} (delta)"] = (
                f"{_diferenca(alertas_antes, alertas_depois, comum.EVENTOS, resultado=resultado):.0f}"
            )
    else:
        efeito["métricas"] = f"indisponíveis em {ALERTAS_URL}/metrics"
    rel.tabela(efeito)

    passou = (
        aceitas > 0
        and gravadas == aceitas
        and presentes == aceitas
        and retry > 0
        and dlq_depois == dlq_antes
        and dlq_metrica == 0
        and not reiniciou
    )
    rel.escrever(
        f"\n  T11 {'PASSOU' if passou else 'FALHOU'}: "
        "processadas após o PostgreSQL voltar, pelo retry e sem DLQ"
    )
    if retry == 0:
        rel.escrever(
            "  (retry = 0: nenhuma mensagem foi consumida com o banco fora do ar; "
            "aumente --quantidade ou reduza --parar-em)"
        )
    rel.gravar()
    return 0 if passou else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(_argumentos())))
