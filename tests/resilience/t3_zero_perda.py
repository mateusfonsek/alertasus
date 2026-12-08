"""T3 — Zero perda: derruba um contêiner durante a carga e confere a contagem.

Envia notificações pela Ingestão em ritmo constante, para um contêiner no meio
da carga (o consumidor ou o próprio RabbitMQ), religa depois de um tempo e
espera a fila drenar. Passa se cada notificação aceita (202) estiver gravada
exatamente uma vez na tabela do consumidor.

    python tests/resilience/t3_zero_perda.py --consumidor alerts
    python tests/resilience/t3_zero_perda.py --consumidor alerts --parar rabbitmq
    python tests/resilience/t3_zero_perda.py --consumidor aggregation   # Frente 3

Com o consumidor parado, as mensagens ficam retidas na fila. Com o RabbitMQ
parado, a Ingestão responde 503 (a unidade reenvia depois) e o que já tinha sido
aceito precisa sobreviver no volume do broker.

Variáveis de ambiente: INGESTAO_URL (padrão http://localhost:8001), DATABASE_URL,
RABBITMQ_USER, RABBITMQ_PASS, RABBITMQ_API_URL (padrão http://localhost:15672)
e TOKENS_ARQUIVO (opcional: passa pelo Gateway com o JWT de cada unidade).
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql

RAIZ = Path(__file__).resolve().parents[2]
ROTA = "/api/v1/notificacoes"
UNIDADES = 50
MUNICIPIOS = ("2507507", "2504009", "2513703", "2501807", "2503209")
AGRAVOS = ("dengue", "chikungunya", "sindrome_gripal")

# Consumidor (nome no Compose) -> (fila que ele consome, tabela com uma linha por notificação)
CONSUMIDORES = {
    "alerts": ("alertas.notificacoes", "alertas_processadas"),
    "aggregation": ("agregacao.notificacoes", "casos"),
}


@dataclass
class Execucao:
    aceitas: list[str] = field(default_factory=list)
    respostas: Counter = field(default_factory=Counter)
    fila_maxima: int = 0
    linha_do_tempo: list[str] = field(default_factory=list)
    inicio: float = field(default_factory=time.monotonic)

    def registrar(self, evento: str) -> None:
        instante = time.monotonic() - self.inicio
        self.linha_do_tempo.append(f"  t={instante:6.1f}s  {evento}")
        print(self.linha_do_tempo[-1], flush=True)


def _argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--consumidor", choices=list(CONSUMIDORES), default="alerts")
    parser.add_argument(
        "--parar",
        choices=[*CONSUMIDORES, "rabbitmq"],
        help="contêiner derrubado durante a carga (padrão: o próprio consumidor)",
    )
    parser.add_argument("--taxa", type=float, default=100.0, help="notificações/s")
    parser.add_argument("--duracao", type=float, default=120.0, help="segundos de carga")
    parser.add_argument("--parar-em", type=float, default=20.0, help="segundos")
    parser.add_argument("--parado-por", type=float, default=60.0, help="segundos")
    parser.add_argument("--drenagem", type=float, default=180.0, help="espera máxima (s)")
    args = parser.parse_args()
    args.parar = args.parar or args.consumidor
    return args


def _cabecalhos_por_unidade() -> list[dict]:
    """Um conjunto de cabeçalhos por unidade: JWT pelo Gateway ou modo direto."""
    nomes = [f"unidade-{i:03d}" for i in range(1, UNIDADES + 1)]
    arquivo = os.getenv("TOKENS_ARQUIVO")
    if arquivo:
        tokens = json.loads(Path(arquivo).read_text(encoding="utf-8"))
        return [{"Authorization": f"Bearer {tokens[nome]}"} for nome in nomes]
    return [{"X-Consumer-Username": nome} for nome in nomes]


def _notificacao(i: int) -> dict:
    hoje = date.today().isoformat()
    return {
        "notificacao_id": str(uuid4()),
        "agravo": AGRAVOS[i % len(AGRAVOS)],
        "municipio_ibge": MUNICIPIOS[i % len(MUNICIPIOS)],
        "bairro": f"T3-{i % 20:02d}",
        "data_inicio_sintomas": hoje,
        "data_notificacao": hoje,
        "enviado_em": datetime.now(timezone.utc).isoformat(),
    }


async def _enviar(cliente, corpo, cabecalhos, execucao: Execucao) -> None:
    try:
        resposta = await cliente.post(ROTA, json=corpo, headers=cabecalhos)
        codigo = str(resposta.status_code)
    except httpx.HTTPError as erro:
        codigo = type(erro).__name__
    execucao.respostas[codigo] += 1
    if codigo == "202":
        execucao.aceitas.append(corpo["notificacao_id"])


async def gerar_carga(args, execucao: Execucao) -> None:
    cabecalhos = _cabecalhos_por_unidade()
    total = int(args.taxa * args.duracao)
    limites = httpx.Limits(max_connections=200, max_keepalive_connections=200)
    url = os.getenv("INGESTAO_URL", "http://localhost:8001")
    async with httpx.AsyncClient(base_url=url, timeout=10, limits=limites) as cliente:
        tarefas = []
        for i in range(total):
            atraso = execucao.inicio + i / args.taxa - time.monotonic()
            if atraso > 0:
                await asyncio.sleep(atraso)
            corpo = _notificacao(i)
            tarefas.append(
                asyncio.create_task(
                    _enviar(cliente, corpo, cabecalhos[i % UNIDADES], execucao)
                )
            )
        await asyncio.gather(*tarefas)
    execucao.registrar(f"carga encerrada: {total} notificações enviadas")


def _compose(*argumentos: str) -> None:
    subprocess.run(
        ["docker", "compose", *argumentos], cwd=RAIZ, check=True, capture_output=True
    )


def _mensagens_na_fila(fila: str) -> int:
    api = os.getenv("RABBITMQ_API_URL", "http://localhost:15672")
    autenticacao = (os.environ["RABBITMQ_USER"], os.environ["RABBITMQ_PASS"])
    resposta = httpx.get(f"{api}/api/queues/%2F/{fila}", auth=autenticacao, timeout=5)
    resposta.raise_for_status()
    return resposta.json().get("messages", 0)


async def derrubar_e_religar(args, fila: str, execucao: Execucao) -> None:
    await asyncio.sleep(args.parar_em)
    await asyncio.to_thread(_compose, "stop", args.parar)
    execucao.registrar(f"{args.parar} parado")

    fim = time.monotonic() + args.parado_por
    while time.monotonic() < fim:
        if args.parar != "rabbitmq":
            mensagens = await asyncio.to_thread(_mensagens_na_fila, fila)
            execucao.fila_maxima = max(execucao.fila_maxima, mensagens)
        await asyncio.sleep(2)
    await asyncio.to_thread(_compose, "start", args.parar)
    retidas = f"; {execucao.fila_maxima} mensagens retidas em {fila}"
    execucao.registrar(f"{args.parar} religado" + (retidas if execucao.fila_maxima else ""))


def contar_gravadas(tabela: str, ids: list[str]) -> int:
    consulta = sql.SQL(
        "SELECT count(*) FROM {} WHERE notificacao_id = ANY(%s::uuid[])"
    ).format(sql.Identifier(tabela))
    with psycopg.connect(os.environ["DATABASE_URL"]) as conexao:
        return conexao.execute(consulta, (ids,)).fetchone()[0]


def esperar_drenagem(args, fila: str, tabela: str, execucao: Execucao) -> int:
    fim = time.monotonic() + args.drenagem
    gravadas = contar_gravadas(tabela, execucao.aceitas)
    while gravadas < len(execucao.aceitas) and time.monotonic() < fim:
        time.sleep(2)
        gravadas = contar_gravadas(tabela, execucao.aceitas)
    execucao.registrar(f"drenagem encerrada: {gravadas} notificações gravadas")
    return gravadas


async def principal(args) -> int:
    fila, tabela = CONSUMIDORES[args.consumidor]
    execucao = Execucao()
    print(
        f"T3 — zero perda | consumidor: {args.consumidor} | fila: {fila} | tabela: {tabela}\n"
        f"carga: {args.taxa:g}/s por {args.duracao:g}s; {args.parar} parado de "
        f"t={args.parar_em:g}s a t={args.parar_em + args.parado_por:g}s\n",
        flush=True,
    )
    execucao.registrar("carga iniciada")
    await asyncio.gather(
        gerar_carga(args, execucao), derrubar_e_religar(args, fila, execucao)
    )
    gravadas = esperar_drenagem(args, fila, tabela, execucao)

    aceitas = len(execucao.aceitas)
    perdidas = aceitas - gravadas
    # Com o consumidor parado, a fila precisa ter retido mensagens; senão a queda
    # não aconteceu durante a carga e o teste não provou nada.
    reteve = args.parar == "rabbitmq" or execucao.fila_maxima > 0
    passou = perdidas == 0 and aceitas > 0 and reteve
    respostas = ", ".join(f"{k}: {v}" for k, v in sorted(execucao.respostas.items()))
    linhas = {
        "respostas da Ingestão": respostas,
        "aceitas (202)": aceitas,
        "retidas na fila (máximo)": execucao.fila_maxima or "não medido (broker parado)",
        f"gravadas em {tabela}": gravadas,
        "perdidas": perdidas,
    }
    largura = max(map(len, linhas)) + 2
    print(
        "\nResultado\n"
        + "".join(f"  {nome:<{largura}}{valor}\n" for nome, valor in linhas.items())
        + f"  T3 {'PASSOU' if passou else 'FALHOU'}: "
        f"contagem gravada = total aceito, com {args.parar} fora do ar durante a carga"
    )
    return 0 if passou else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(_argumentos())))
