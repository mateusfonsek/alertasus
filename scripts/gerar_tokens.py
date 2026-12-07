"""Gera a configuração do Gateway (Kong DB-less) e os JWTs das unidades.

Produz dois arquivos que contêm segredos e NÃO são versionados:
  - gateway/kong.yml    configuração declarativa do Kong;
  - gateway/tokens.json {"unidade-001": "<jwt>", ..., "painel": "<jwt>"},
    formato lido pelo simulador (--tokens) e pelo k6 (TOKENS_ARQUIVO).

O segredo de cada consumer é derivado do segredo mestre:
    HMAC-SHA256(chave=JWT_SEGREDO_MESTRE, msg=nome_do_consumer)
O mestre vem da variável de ambiente JWT_SEGREDO_MESTRE ou do arquivo .env.

Uso:
    python scripts/gerar_tokens.py [--unidades 50] [--validade-dias 30]
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VARIAVEL_MESTRE = "JWT_SEGREDO_MESTRE"
TAMANHO_MINIMO_MESTRE = 32
PREFIXO_EXEMPLO = "troque"  # valores do .env.example

GRUPO_UNIDADES = "unidades"
GRUPO_PAINEL = "painel"
CONSUMER_PAINEL = "painel"


class ErroConfiguracao(Exception):
    """Configuração inválida ou ausente (mensagem pronta para o usuário)."""


def _ler_valor_env(arquivo: Path, chave: str) -> str | None:
    """Parser simples de KEY=VALUE: ignora comentários, linhas vazias e aspas."""
    if not arquivo.is_file():
        return None
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, _, valor = linha.partition("=")
        if nome.strip().removeprefix("export ").strip() != chave:
            continue
        valor = valor.strip()
        if valor[:1] in ("'", '"'):
            # Entre aspas: vale o conteúdo até a aspa de fechamento; o resto
            # (ex.: comentário depois) é descartado, como no `. ./.env` do shell.
            fim = valor.find(valor[0], 1)
            if fim != -1:
                return valor[1:fim]
        return valor.split(" #", 1)[0].strip()
    return None


def obter_segredo_mestre(ambiente: dict | None = None, arquivo_env: Path | None = None) -> str:
    ambiente = os.environ if ambiente is None else ambiente
    arquivo_env = RAIZ / ".env" if arquivo_env is None else arquivo_env
    mestre = ambiente.get(VARIAVEL_MESTRE) or _ler_valor_env(arquivo_env, VARIAVEL_MESTRE)
    if not mestre:
        raise ErroConfiguracao(
            f"{VARIAVEL_MESTRE} não definido. Copie .env.example para .env "
            f"(cp .env.example .env) e preencha o valor, ou exporte a variável."
        )
    if mestre.startswith(PREFIXO_EXEMPLO):
        raise ErroConfiguracao(
            f"{VARIAVEL_MESTRE} ainda tem o valor de exemplo do .env.example. "
            'Gere um segredo com: python -c "import secrets; print(secrets.token_hex(32))"'
        )
    if len(mestre) < TAMANHO_MINIMO_MESTRE:
        raise ErroConfiguracao(
            f"{VARIAVEL_MESTRE} muito curto ({len(mestre)} caracteres); "
            f"use pelo menos {TAMANHO_MINIMO_MESTRE} "
            f"(ex.: python -c 'import secrets;print(secrets.token_hex(32))')."
        )
    return mestre


def derivar_segredo(mestre: str, consumer: str) -> str:
    return hmac.new(mestre.encode(), consumer.encode(), hashlib.sha256).hexdigest()


def _b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def _json_compacto(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def gerar_jwt(consumer: str, segredo: str, validade_dias: int, agora: int | None = None) -> str:
    """JWT HS256 com iss=sub=consumer (o Kong localiza o consumer pelo iss)."""
    agora = int(time.time()) if agora is None else agora
    cabecalho = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": consumer,
        "sub": consumer,
        "iat": agora,
        "exp": agora + validade_dias * 86400,
    }
    corpo = f"{_b64url(_json_compacto(cabecalho))}.{_b64url(_json_compacto(payload))}"
    assinatura = hmac.new(segredo.encode(), corpo.encode("ascii"), hashlib.sha256).digest()
    return f"{corpo}.{_b64url(assinatura)}"


def nomes_unidades(quantidade: int) -> list[str]:
    return [f"unidade-{i:03d}" for i in range(1, quantidade + 1)]


def nomes_consumers(quantidade: int) -> list[str]:
    return [*nomes_unidades(quantidade), CONSUMER_PAINEL]


def gerar_tokens(mestre: str, quantidade: int, validade_dias: int, agora: int | None = None) -> dict:
    return {
        nome: gerar_jwt(nome, derivar_segredo(mestre, nome), validade_dias, agora)
        for nome in nomes_consumers(quantidade)
    }


def _consumer_yml(nome: str, grupo: str, segredo: str) -> str:
    return (
        f'  - username: "{nome}"\n'
        f"    jwt_secrets:\n"
        f'      - key: "{nome}"\n'
        f'        secret: "{segredo}"\n'
        f"        algorithm: HS256\n"
        f"    acls:\n"
        f'      - group: "{grupo}"\n'
    )


def montar_kong_yml(
    mestre: str,
    quantidade: int = 50,
    limite_por_segundo: int = 20,
    limite_painel: int = 200,
) -> str:
    partes = [
        "# GERADO por scripts/gerar_tokens.py — não edite nem versione (contém segredos)\n"
        '_format_version: "3.0"\n'
        "\n"
        "services:\n"
        '  - name: ingestao\n'
        '    url: "http://ingestion:8000"\n'
        "    routes:\n"
        "      - name: notificacoes\n"
        "        methods: [POST]\n"
        '        paths: ["/api/v1/notificacoes"]\n'
        "        strip_path: false\n"
        "        plugins:\n"
        "          - name: acl\n"
        "            config:\n"
        f'              allow: ["{GRUPO_UNIDADES}"]\n'
        '  - name: consulta\n'
        '    url: "http://query:8000"\n'
        "    routes:\n"
        "      - name: consultas\n"
        "        methods: [GET]\n"
        '        paths: ["/api/v1/casos", "/api/v1/alertas"]\n'
        "        strip_path: false\n"
        "        plugins:\n"
        "          - name: acl\n"
        "            config:\n"
        f'              allow: ["{GRUPO_PAINEL}"]\n'
        "\n"
        "consumers:\n"
    ]
    for nome in nomes_unidades(quantidade):
        partes.append(_consumer_yml(nome, GRUPO_UNIDADES, derivar_segredo(mestre, nome)))
    partes.append(
        _consumer_yml(CONSUMER_PAINEL, GRUPO_PAINEL, derivar_segredo(mestre, CONSUMER_PAINEL))
    )
    partes.append(
        "\n"
        "plugins:\n"
        "  - name: jwt\n"
        "    config:\n"
        "      claims_to_verify: [exp]\n"
        "      # Só o cabeçalho Authorization: JWT na URL vazaria em logs e histórico.\n"
        "      uri_param_names: []\n"
        "      cookie_names: []\n"
        "  - name: rate-limiting\n"
        "    config:\n"
        f"      second: {limite_por_segundo}\n"
        "      limit_by: consumer\n"
        "      policy: local\n"
        "  # Escopado ao consumer: sobrepõe o limite global.\n"
        "  - name: rate-limiting\n"
        f'    consumer: "{CONSUMER_PAINEL}"\n'
        "    config:\n"
        f"      second: {limite_painel}\n"
        "      limit_by: consumer\n"
        "      policy: local\n"
        "  - name: prometheus\n"
        "    config:\n"
        "      per_consumer: true\n"
        "      status_code_metrics: true\n"
        "      latency_metrics: true\n"
        "      bandwidth_metrics: true\n"
        "      upstream_health_metrics: true\n"
    )
    return "".join(partes)


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Gera gateway/kong.yml e gateway/tokens.json (não versionados)."
    )
    parser.add_argument("--unidades", type=int, default=50)
    parser.add_argument("--saida-kong", type=Path, default=RAIZ / "gateway" / "kong.yml")
    parser.add_argument("--saida-tokens", type=Path, default=RAIZ / "gateway" / "tokens.json")
    parser.add_argument("--validade-dias", type=int, default=30)
    parser.add_argument("--limite-por-segundo", type=int, default=20)
    parser.add_argument("--limite-painel", type=int, default=200)
    args = parser.parse_args(argv)
    if min(args.unidades, args.validade_dias, args.limite_por_segundo, args.limite_painel) < 1:
        parser.error("todos os valores numéricos devem ser positivos")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    try:
        mestre = obter_segredo_mestre()
    except ErroConfiguracao as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 2

    kong = montar_kong_yml(mestre, args.unidades, args.limite_por_segundo, args.limite_painel)
    tokens = gerar_tokens(mestre, args.unidades, args.validade_dias)

    # kong.yml é 0644: o usuário `kong` do contêiner precisa lê-lo e, no runner do
    # CI, o uid do host é outro (o arquivo continua no .gitignore). Os tokens ficam 0600.
    for caminho, conteudo, modo in (
        (args.saida_kong, kong, 0o644),
        (args.saida_tokens, json.dumps(tokens, indent=2) + "\n", 0o600),
    ):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(conteudo, encoding="utf-8")
        caminho.chmod(modo)

    print(
        f"{len(tokens)} consumers ({args.unidades} unidades + painel), "
        f"tokens válidos por {args.validade_dias} dias.\n"
        f"  Kong:   {args.saida_kong}\n"
        f"  Tokens: {args.saida_tokens}\n"
        "Arquivos com segredos: não versionar."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
