"""Funções comuns aos testes da Agregação (T2 e T11).

- leitura das métricas Prometheus do Serviço de Agregação (/metrics);
- percentis de um histograma Prometheus por interpolação linear dos buckets,
  como a função histogram_quantile do Prometheus;
- relatório que imprime cada linha e grava o texto em docs/testes/dados/.

As métricas são lidas em AGREGACAO_URL (padrão http://localhost:8002, porta que
o docker-compose.dev.yml publica). Se a porta não responder, o script tenta
`docker compose exec -T aggregation python -c ...`, que funciona sem a porta
publicada, desde que o Docker esteja na mesma máquina.
"""

import math
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "docs" / "testes" / "dados"
AGREGACAO_URL = os.getenv("AGREGACAO_URL", "http://localhost:8002")

HISTOGRAMA_ATRASO = "atraso_fim_a_fim_segundos"
EVENTOS = "alertasus_eventos_processados_total"
EVENTOS_DLQ = "alertasus_eventos_dlq_total"

_LER_NO_CONTEINER = (
    "import sys, urllib.request; "
    "sys.stdout.write(urllib.request.urlopen("
    "'http://localhost:8000/metrics', timeout=5).read().decode())"
)
_LINHA = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})?\s+(\S+)")
_ROTULO = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')

Amostras = dict[tuple[str, frozenset], float]


def texto_das_metricas(url: str | None = None) -> str:
    """Texto de /metrics da Agregação: pela porta publicada ou via docker compose."""
    url = (url or AGREGACAO_URL).rstrip("/")
    try:
        resposta = httpx.get(f"{url}/metrics", timeout=5)
        resposta.raise_for_status()
        return resposta.text
    except httpx.HTTPError as erro_http:
        try:
            resultado = subprocess.run(
                ["docker", "compose", "exec", "-T", "aggregation", "python", "-c",
                 _LER_NO_CONTEINER],
                cwd=RAIZ, check=True, capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as erro_compose:
            raise RuntimeError(
                f"métricas da Agregação indisponíveis em {url}/metrics ({erro_http}) "
                f"e via docker compose exec ({erro_compose})"
            ) from erro_compose
        return resultado.stdout


def interpretar(texto: str) -> Amostras:
    """{(nome, rótulos): valor} a partir do formato de texto do Prometheus."""
    amostras: Amostras = {}
    for linha in texto.splitlines():
        if not linha or linha.startswith("#"):
            continue
        casamento = _LINHA.match(linha)
        if not casamento:
            continue
        nome, rotulos, valor = casamento.groups()
        chave = frozenset(_ROTULO.findall(rotulos or ""))
        amostras[(nome, chave)] = float(valor)
    return amostras


def ler_metricas(url: str | None = None) -> Amostras:
    return interpretar(texto_das_metricas(url))


def valor(amostras: Amostras, nome: str, **rotulos: str) -> float:
    return amostras.get((nome, frozenset(rotulos.items())), 0.0)


def por_rotulo(amostras: Amostras, nome: str, rotulo: str) -> dict[str, float]:
    """{valor do rótulo: amostra} de uma métrica com um único rótulo variável."""
    return {
        dict(chave)[rotulo]: v
        for (n, chave), v in amostras.items()
        if n == nome and rotulo in dict(chave)
    }


def buckets(amostras: Amostras, nome: str) -> list[tuple[float, float]]:
    """[(limite superior, contagem acumulada)] em ordem, terminando em +Inf."""
    pares = [
        (float(dict(chave)["le"]), v)
        for (n, chave), v in amostras.items()
        if n == f"{nome}_bucket"
    ]
    return sorted(pares)


def delta_buckets(antes: Amostras, depois: Amostras, nome: str) -> list[tuple[float, float]]:
    anteriores = dict(buckets(antes, nome))
    return [(le, v - anteriores.get(le, 0.0)) for le, v in buckets(depois, nome)]


def quantil(q: float, acumulados: list[tuple[float, float]]) -> float:
    """Quantil q por interpolação linear dentro do bucket (histogram_quantile).

    Devolve +inf se o quantil cai no bucket +Inf e nan se não há observações.
    """
    if not acumulados or acumulados[-1][1] <= 0:
        return math.nan
    total = acumulados[-1][1]
    alvo = q * total
    limite_anterior, acumulado_anterior = 0.0, 0.0
    for limite, acumulado in acumulados:
        if acumulado >= alvo:
            if math.isinf(limite):
                return math.inf
            no_bucket = acumulado - acumulado_anterior
            if no_bucket <= 0:
                return limite
            fracao = (alvo - acumulado_anterior) / no_bucket
            return limite_anterior + (limite - limite_anterior) * fracao
        limite_anterior, acumulado_anterior = limite, acumulado
    return math.inf


def maximo_aproximado(acumulados: list[tuple[float, float]]) -> tuple[float, float]:
    """(limite inferior, limite superior) do bucket com a maior observação."""
    if not acumulados or acumulados[-1][1] <= 0:
        return (math.nan, math.nan)
    total = acumulados[-1][1]
    anterior = 0.0
    for limite, acumulado in acumulados:
        if acumulado >= total:
            return (anterior, limite)
        anterior = limite
    return (anterior, math.inf)


def segundos(x: float) -> str:
    if math.isnan(x):
        return "sem dados"
    if math.isinf(x):
        return "> maior bucket finito"
    return f"{x:.2f} s"


def _commit() -> str:
    try:
        resultado = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=RAIZ, capture_output=True, text=True, timeout=10,
        )
        sujo = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=RAIZ, capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        return resultado.stdout.strip() + (" (com alterações locais)" if sujo else "")
    except (OSError, subprocess.SubprocessError):
        return "desconhecido"


class Relatorio:
    """Imprime cada linha e, ao final, grava tudo no arquivo de saída."""

    def __init__(self, titulo: str, saida: Path) -> None:
        self.saida = saida
        self.linhas: list[str] = []
        agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        maquina = f"{platform.platform()} | {platform.machine()} | {os.cpu_count()} CPUs"
        comando = " ".join(["python", *[Path(sys.argv[0]).as_posix(), *sys.argv[1:]]])
        self.escrever(f"# {titulo}")
        self.escrever(f"# data: {agora} | commit: {_commit()} | máquina: {maquina}")
        self.escrever(f"# comando: {comando}")
        self.escrever(
            "# (anote CPU/memória do Docker ao copiar para docs/testes/resultados.md)"
        )
        self.escrever("")

    def escrever(self, linha: str = "") -> None:
        self.linhas.append(linha)
        print(linha, flush=True)

    def tabela(self, linhas: dict[str, object]) -> None:
        largura = max(map(len, linhas)) + 2
        for nome, conteudo in linhas.items():
            self.escrever(f"  {nome:<{largura}}{conteudo}")

    def gravar(self) -> None:
        self.saida.parent.mkdir(parents=True, exist_ok=True)
        self.saida.write_text("\n".join(self.linhas) + "\n", encoding="utf-8")
        print(f"\nsaída gravada em {self.saida}", flush=True)
