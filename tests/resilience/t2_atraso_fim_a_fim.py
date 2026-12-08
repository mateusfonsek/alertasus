"""T2 — Atraso fim a fim: p95 de (caso visível nas views − enviado_em) ≤ 10 s.

Lê o histograma atraso_fim_a_fim_segundos do Serviço de Agregação antes e
depois de uma carga, espera a fila drenar e calcula, sobre o delta dos buckets,
p50/p95/p99 (interpolação linear, como o histogram_quantile do Prometheus) e o
máximo aproximado (bucket da maior observação). Como segunda medição, calcula
no PostgreSQL percentile_cont de (visivel_em − enviado_em) dos casos gravados
na janela do teste.

    python tests/resilience/t2_atraso_fim_a_fim.py                       # carga Python, 100/s por 60 s
    python tests/resilience/t2_atraso_fim_a_fim.py --carga k6            # T1 oficial (k6 em contêiner)
    python tests/resilience/t2_atraso_fim_a_fim.py --carga simulador --taxa 50 --duracao 120
    python tests/resilience/t2_atraso_fim_a_fim.py --carga aguardar      # carga rodada à parte

Modos de carga:
  python     gera a carga daqui, pela Ingestão (mesmo gerador do T3)
  k6         roda tests/load/ingestao.js (T1) num contêiner grafana/k6 na rede do Compose
  simulador  roda o simulador pelo Gateway (perfil demo; exige gateway/tokens.json)
  aguardar   só tira os snapshots: espera ENTER (ou --aguardar SEGUNDOS) enquanto
             a carga roda em outro terminal

Variáveis de ambiente: AGREGACAO_URL (padrão http://localhost:8002), INGESTAO_URL
(padrão http://localhost:8001), DATABASE_URL (opcional: sem ela, não há a
medição SQL), RABBITMQ_USER, RABBITMQ_PASS, RABBITMQ_API_URL (padrão
http://localhost:15672) e TOKENS_ARQUIVO (modo python pelo Gateway).
"""

import argparse
import asyncio
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg

import agregacao_comum as comum
from t3_zero_perda import Execucao, _mensagens_na_fila, gerar_carga

FILAS = ("agregacao.notificacoes", "agregacao.retry")
SAIDA_PADRAO = comum.DADOS / "t2-atraso-fim-a-fim.txt"

SQL_AGORA = "SELECT clock_timestamp()"
SQL_PENDENTES = (
    "SELECT count(*) FROM casos WHERE processado_em >= %s AND visivel_em IS NULL"
)
SQL_PERCENTIS = """
    SELECT count(*),
           percentile_cont(0.50) WITHIN GROUP (ORDER BY atraso),
           percentile_cont(0.95) WITHIN GROUP (ORDER BY atraso),
           percentile_cont(0.99) WITHIN GROUP (ORDER BY atraso),
           max(atraso),
           avg((atraso <= %s)::int)
    FROM (
        SELECT EXTRACT(EPOCH FROM (visivel_em - enviado_em))::float8 AS atraso
        FROM casos
        WHERE processado_em >= %s AND visivel_em IS NOT NULL
    ) AS janela
"""


def _argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n".join(__doc__.splitlines()[2:]),
    )
    parser.add_argument(
        "--carga", choices=["python", "k6", "simulador", "aguardar"], default="python"
    )
    parser.add_argument("--taxa", type=float, default=100.0,
                        help="notificações/s (python e simulador)")
    parser.add_argument("--duracao", type=float, default=60.0,
                        help="segundos de carga (python e simulador)")
    parser.add_argument("--aguardar", type=float,
                        help="modo aguardar: segundos de espera em vez de ENTER")
    parser.add_argument("--k6-env", action="append", default=[], metavar="CHAVE=VALOR",
                        help="variável extra para o k6 (ex.: TAXA_META=300); repetível")
    parser.add_argument("--k6-alvo", default="http://ingestion:8000",
                        help="ALVO_URL do k6 dentro da rede do Compose")
    parser.add_argument("--rede", default="alertasus_alertasus-net",
                        help="rede Docker do Compose (modo k6)")
    parser.add_argument("--meta", type=float, default=10.0, help="meta do p95 (s)")
    parser.add_argument("--drenagem", type=float, default=300.0,
                        help="espera máxima, depois da carga, até tudo estar visível (s)")
    parser.add_argument("--agregacao-url", default=comum.AGREGACAO_URL)
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    return parser.parse_args()


# ----- banco (opcional) -----

def _banco():
    url = os.getenv("DATABASE_URL")
    return psycopg.connect(url, autocommit=True) if url else None


def _instante_do_banco(conexao):
    return conexao.execute(SQL_AGORA).fetchone()[0] if conexao else None


# ----- fila -----

def _backlog() -> int | None:
    """Mensagens na fila principal + retry da Agregação; None sem a API."""
    try:
        return sum(_mensagens_na_fila(fila) for fila in FILAS)
    except Exception:  # sem credenciais (KeyError) ou API fora do ar
        return None


async def _monitorar_fila(parar: asyncio.Event, maximos: dict) -> None:
    while not parar.is_set():
        backlog = await asyncio.to_thread(_backlog)
        if backlog is not None:
            maximos["fila"] = max(maximos.get("fila", 0), backlog)
        try:
            await asyncio.wait_for(parar.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass


# ----- cargas -----

async def _carga_python(args, rel: comum.Relatorio) -> None:
    execucao = Execucao()
    await gerar_carga(args, execucao)
    respostas = ", ".join(f"{k}: {v}" for k, v in sorted(execucao.respostas.items()))
    rel.escrever(f"  respostas da Ingestão: {respostas}")


def _rodar(comando: list[str], rel: comum.Relatorio) -> None:
    rel.escrever("  $ " + " ".join(comando))
    resultado = subprocess.run(comando, cwd=comum.RAIZ)
    rel.escrever(f"  código de saída: {resultado.returncode}")


def _comando_k6(args) -> list[str]:
    comando = ["docker", "run", "--rm", "--network", args.rede]
    if hasattr(os, "getuid"):  # Linux/macOS: o k6 grava o resumo com o seu usuário
        comando += ["--user", f"{os.getuid()}:{os.getgid()}"]
    comando += [
        "-v", f"{comum.RAIZ / 'tests' / 'load'}:/scripts:ro",
        "-v", f"{comum.DADOS}:/dados",
        "-e", f"ALVO_URL={args.k6_alvo}",
    ]
    for par in args.k6_env:
        comando += ["-e", par]
    comando += [
        "grafana/k6:0.54.0", "run", "--quiet",
        "--summary-export", "/dados/t2-carga-k6.json", "/scripts/ingestao.js",
    ]
    return comando


def _comando_simulador(args) -> list[str]:
    return [
        "docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.dev.yml",
        "--profile", "demo", "run", "--rm", "simulator",
        "--tokens", "/gateway/tokens.json", "--cenario", "normal",
        "--taxa", f"{args.taxa:g}", "--duracao", f"{args.duracao:g}",
    ]


async def _aguardar(args, rel: comum.Relatorio) -> None:
    if args.aguardar is not None:
        rel.escrever(f"  aguardando {args.aguardar:g} s enquanto a carga roda à parte")
        await asyncio.sleep(args.aguardar)
    else:
        await asyncio.to_thread(
            input, "  rode a carga em outro terminal e tecle ENTER quando terminar... "
        )


async def gerar(args, rel: comum.Relatorio) -> None:
    if args.carga == "python":
        await _carga_python(args, rel)
    elif args.carga == "k6":
        await asyncio.to_thread(_rodar, _comando_k6(args), rel)
        rel.escrever("  resumo do k6: docs/testes/dados/t2-carga-k6.json")
    elif args.carga == "simulador":
        await asyncio.to_thread(_rodar, _comando_simulador(args), rel)
    else:
        await _aguardar(args, rel)


# ----- drenagem -----

def esperar_drenagem(args, conexao, inicio_banco, rel: comum.Relatorio) -> bool:
    """Até a fila esvaziar e todos os casos da janela estarem visíveis nas views."""
    fim = time.monotonic() + args.drenagem
    while time.monotonic() < fim:
        backlog = _backlog()
        pendentes = (
            conexao.execute(SQL_PENDENTES, (inicio_banco,)).fetchone()[0]
            if conexao else 0
        )
        if (backlog or 0) == 0 and pendentes == 0:
            # Uma volta a mais do refresh (3 s) cobre o que estava em processamento
            # quando a API de gerenciamento (que atualiza a cada ~5 s) leu a fila.
            time.sleep(6)
            backlog = _backlog()
            pendentes = (
                conexao.execute(SQL_PENDENTES, (inicio_banco,)).fetchone()[0]
                if conexao else 0
            )
            if (backlog or 0) == 0 and pendentes == 0:
                return True
        time.sleep(2)
    rel.escrever(
        f"  ATENÇÃO: drenagem não terminou em {args.drenagem:g} s "
        f"(fila: {backlog}, casos ainda não visíveis: {pendentes})"
    )
    return False


# ----- principal -----

async def principal(args) -> int:
    rel = comum.Relatorio("T2 — atraso fim a fim (Serviço de Agregação)", args.saida)
    rel.escrever(
        f"carga: {args.carga}"
        + (f" ({args.taxa:g}/s por {args.duracao:g}s)"
           if args.carga in ("python", "simulador") else "")
        + f" | meta: p95 ≤ {args.meta:g} s | métricas: {args.agregacao_url}/metrics"
    )
    rel.escrever("")

    conexao = _banco()
    if conexao is None:
        rel.escrever("  DATABASE_URL não definida: sem a segunda medição (SQL)")
    antes = comum.ler_metricas(args.agregacao_url)
    inicio_banco = _instante_do_banco(conexao)
    rel.escrever(
        f"  snapshot inicial: {comum.valor(antes, comum.HISTOGRAMA_ATRASO + '_count'):.0f} "
        "observações acumuladas no histograma"
    )

    inicio = time.monotonic()
    parar = asyncio.Event()
    maximos: dict = {}
    monitor = asyncio.create_task(_monitorar_fila(parar, maximos))
    await gerar(args, rel)
    duracao_carga = time.monotonic() - inicio
    rel.escrever(f"  carga encerrada em {duracao_carga:.1f} s; esperando a drenagem")
    drenou = await asyncio.to_thread(esperar_drenagem, args, conexao, inicio_banco, rel)
    parar.set()
    await monitor
    rel.escrever(f"  drenagem encerrada em t={time.monotonic() - inicio:.1f} s")
    depois = comum.ler_metricas(args.agregacao_url)

    # --- histograma (medição principal) ---
    delta = comum.delta_buckets(antes, depois, comum.HISTOGRAMA_ATRASO)
    n = delta[-1][1] if delta else 0.0
    soma = comum.valor(depois, comum.HISTOGRAMA_ATRASO + "_sum") - comum.valor(
        antes, comum.HISTOGRAMA_ATRASO + "_sum"
    )
    p50, p95, p99 = (comum.quantil(q, delta) for q in (0.50, 0.95, 0.99))
    max_inf, max_sup = comum.maximo_aproximado(delta)
    ate_meta = dict(delta).get(args.meta)
    fracao_meta = (ate_meta / n) if (ate_meta is not None and n) else math.nan

    rel.escrever("\nHistograma atraso_fim_a_fim_segundos (delta da janela)")
    rel.tabela({
        "observações": f"{n:.0f}",
        "média": comum.segundos(soma / n) if n else "sem dados",
        "p50": comum.segundos(p50),
        "p95": comum.segundos(p95),
        "p99": comum.segundos(p99),
        "máximo (aproximado)": (
            "sem dados" if math.isnan(max_sup)
            else f"entre {max_inf:g} s e {max_sup:g} s"
        ),
        f"fração ≤ {args.meta:g} s (exata: limite de bucket)": (
            f"{100 * fracao_meta:.2f}%" if not math.isnan(fracao_meta) else "n/d"
        ),
        "fila máxima (principal + retry)": maximos.get("fila", "não medida"),
    })
    rel.escrever("  buckets do delta (le: contagem acumulada):")
    rel.escrever("    " + ", ".join(
        f"{'+Inf' if math.isinf(le) else f'{le:g}'}: {v:.0f}" for le, v in delta
    ))

    # --- SQL (segunda medição) ---
    if conexao is not None:
        qtd, s50, s95, s99, smax, sfrac = conexao.execute(
            SQL_PERCENTIS, (args.meta, inicio_banco)
        ).fetchone()
        rel.escrever("\nSQL: percentile_cont de (visivel_em − enviado_em) em casos da janela")

        def fmt(x):
            return "sem dados" if x is None else f"{x:.2f} s"

        rel.tabela({
            "casos": qtd,
            "p50": fmt(s50),
            "p95": fmt(s95),
            "p99": fmt(s99),
            "máximo": fmt(smax),
            f"fração ≤ {args.meta:g} s": "n/d" if sfrac is None else f"{100 * sfrac:.2f}%",
        })
        if qtd and n and abs(qtd - n) > 0.01 * max(qtd, n):
            rel.escrever(
                "  obs.: contagens diferem; o histograma inclui casos de antes da "
                "janela que ficaram visíveis nela, ou o serviço reiniciou (contador zerado)"
            )
        conexao.close()

    passou = n > 0 and not math.isnan(p95) and p95 <= args.meta and drenou
    rel.escrever(
        f"\n  T2 {'PASSOU' if passou else 'FALHOU'}: p95 do atraso fim a fim "
        f"{comum.segundos(p95)} (meta ≤ {args.meta:g} s, {n:.0f} observações"
        + ("" if drenou else ", drenagem incompleta") + ")"
    )
    rel.gravar()
    return 0 if passou else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(_argumentos())))
