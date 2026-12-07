import base64
import hashlib
import hmac
import json

import pytest
import yaml

import gerar_tokens as gt

MESTRE = "m" * 40


def _b64url_decodifica(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


@pytest.fixture
def kong() -> dict:
    return yaml.safe_load(gt.montar_kong_yml(MESTRE))


def _plugins(kong: dict, nome: str) -> list[dict]:
    return [p for p in kong["plugins"] if p["name"] == nome]


def test_derivar_segredo_e_deterministico_e_difere_por_consumer():
    assert gt.derivar_segredo(MESTRE, "unidade-001") == gt.derivar_segredo(MESTRE, "unidade-001")
    assert gt.derivar_segredo(MESTRE, "unidade-001") != gt.derivar_segredo(MESTRE, "unidade-002")
    esperado = hmac.new(MESTRE.encode(), b"painel", hashlib.sha256).hexdigest()
    assert gt.derivar_segredo(MESTRE, "painel") == esperado


def test_jwt_verificavel_e_com_claims_corretos():
    segredo = gt.derivar_segredo(MESTRE, "unidade-007")
    token = gt.gerar_jwt("unidade-007", segredo, validade_dias=30, agora=1_000)
    cabecalho, payload, assinatura = token.split(".")

    recalculada = hmac.new(segredo.encode(), f"{cabecalho}.{payload}".encode(), hashlib.sha256)
    assert _b64url_decodifica(assinatura) == recalculada.digest()
    assert "=" not in token
    assert json.loads(_b64url_decodifica(cabecalho)) == {"alg": "HS256", "typ": "JWT"}
    claims = json.loads(_b64url_decodifica(payload))
    assert claims == {"iss": "unidade-007", "sub": "unidade-007", "iat": 1_000, "exp": 1_000 + 30 * 86400}


def test_tokens_json_tem_unidades_e_painel_com_segredos_distintos():
    tokens = gt.gerar_tokens(MESTRE, 50, 30)
    assert len(tokens) == 51
    assert tokens.keys() == {*(f"unidade-{i:03d}" for i in range(1, 51)), "painel"}
    assert len(set(tokens.values())) == 51
    assert tokens["unidade-001"].split(".")[2] != tokens["unidade-002"].split(".")[2]


def test_kong_yml_servicos_e_rotas(kong):
    assert kong["_format_version"] == "3.0"
    servicos = {s["name"]: s for s in kong["services"]}
    assert servicos["ingestao"]["url"] == "http://ingestion:8000"
    assert servicos["consulta"]["url"] == "http://query:8000"

    rota_n = servicos["ingestao"]["routes"][0]
    assert rota_n["name"] == "notificacoes"
    assert rota_n["methods"] == ["POST"]
    assert rota_n["paths"] == ["/api/v1/notificacoes"]
    assert rota_n["strip_path"] is False
    assert rota_n["plugins"] == [{"name": "acl", "config": {"allow": ["unidades"]}}]

    rota_c = servicos["consulta"]["routes"][0]
    assert rota_c["name"] == "consultas"
    assert rota_c["methods"] == ["GET"]
    assert rota_c["paths"] == ["/api/v1/casos", "/api/v1/alertas"]
    assert rota_c["strip_path"] is False
    assert rota_c["plugins"] == [{"name": "acl", "config": {"allow": ["painel"]}}]


def test_kong_yml_consumers(kong):
    consumers = {c["username"]: c for c in kong["consumers"]}
    assert len(consumers) == 51
    unidade = consumers["unidade-003"]
    assert unidade["acls"] == [{"group": "unidades"}]
    assert unidade["jwt_secrets"] == [
        {"key": "unidade-003", "secret": gt.derivar_segredo(MESTRE, "unidade-003"), "algorithm": "HS256"}
    ]
    assert consumers["painel"]["acls"] == [{"group": "painel"}]
    assert consumers["painel"]["jwt_secrets"][0]["key"] == "painel"


def test_kong_yml_plugins_globais_e_do_painel(kong):
    assert _plugins(kong, "jwt")[0]["config"] == {
        "claims_to_verify": ["exp"],
        "uri_param_names": [],  # JWT só pelo cabeçalho Authorization, nunca pela URL
        "cookie_names": [],
    }

    globais = [p for p in _plugins(kong, "rate-limiting") if "consumer" not in p]
    assert globais[0]["config"] == {"second": 20, "limit_by": "consumer", "policy": "local"}
    do_painel = [p for p in _plugins(kong, "rate-limiting") if p.get("consumer") == "painel"]
    assert do_painel[0]["config"]["second"] == 200

    prom = _plugins(kong, "prometheus")[0]["config"]
    assert all(prom[k] is True for k in (
        "per_consumer", "status_code_metrics", "latency_metrics",
        "bandwidth_metrics", "upstream_health_metrics",
    ))


def test_kong_yml_parametros_e_determinismo():
    texto = gt.montar_kong_yml(MESTRE, 3, limite_por_segundo=5, limite_painel=50)
    assert texto == gt.montar_kong_yml(MESTRE, 3, limite_por_segundo=5, limite_painel=50)
    assert texto.startswith("# GERADO por scripts/gerar_tokens.py")
    dados = yaml.safe_load(texto)
    assert len(dados["consumers"]) == 4
    assert _plugins(dados, "rate-limiting")[0]["config"]["second"] == 5


def test_mestre_ausente_orienta_copiar_env_example(tmp_path):
    with pytest.raises(gt.ErroConfiguracao, match=r"\.env\.example"):
        gt.obter_segredo_mestre({}, tmp_path / ".env")


def test_mestre_curto_e_recusado(tmp_path):
    with pytest.raises(gt.ErroConfiguracao, match="curto"):
        gt.obter_segredo_mestre({"JWT_SEGREDO_MESTRE": "curto"}, tmp_path / ".env")


def test_mestre_vem_do_env_ignorando_comentarios_e_aspas(tmp_path):
    arquivo = tmp_path / ".env"
    arquivo.write_text(f'# comentário\nOUTRA=1\nJWT_SEGREDO_MESTRE="{MESTRE}"\n', encoding="utf-8")
    assert gt.obter_segredo_mestre({}, arquivo) == MESTRE


def test_mestre_de_exemplo_do_env_example_e_recusado(tmp_path):
    exemplo = "troque-por-um-segredo-aleatorio-de-64-caracteres"
    with pytest.raises(gt.ErroConfiguracao, match="secrets.token_hex"):
        gt.obter_segredo_mestre({"JWT_SEGREDO_MESTRE": exemplo}, tmp_path / ".env")
    arquivo = tmp_path / ".env"
    arquivo.write_text(f"JWT_SEGREDO_MESTRE={exemplo}\n", encoding="utf-8")
    with pytest.raises(gt.ErroConfiguracao, match="secrets.token_hex"):
        gt.obter_segredo_mestre({}, arquivo)


@pytest.mark.parametrize(
    "linha, esperado",
    [
        ('X="abc" # c', "abc"),
        ("X='abc'   # c", "abc"),
        ('X="abc"', "abc"),
        ('X="a # b"', "a # b"),
        ("X=abc # c", "abc"),
        ("export X=abc", "abc"),
    ],
)
def test_ler_valor_env_aspas_e_comentario(tmp_path, linha, esperado):
    arquivo = tmp_path / ".env"
    arquivo.write_text(linha + "\n", encoding="utf-8")
    assert gt._ler_valor_env(arquivo, "X") == esperado


def test_ambiente_tem_precedencia_sobre_env(tmp_path):
    arquivo = tmp_path / ".env"
    arquivo.write_text(f"JWT_SEGREDO_MESTRE={'a' * 40}\n", encoding="utf-8")
    assert gt.obter_segredo_mestre({"JWT_SEGREDO_MESTRE": MESTRE}, arquivo) == MESTRE


def test_main_grava_arquivos_em_tmp_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JWT_SEGREDO_MESTRE", MESTRE)
    kong = tmp_path / "g" / "kong.yml"
    tokens = tmp_path / "g" / "tokens.json"
    codigo = gt.main(["--unidades", "5", "--saida-kong", str(kong), "--saida-tokens", str(tokens)])
    assert codigo == 0
    assert len(json.loads(tokens.read_text())) == 6
    assert yaml.safe_load(kong.read_text())["_format_version"] == "3.0"
    assert "6 consumers" in capsys.readouterr().out


def test_main_permissoes_kong_legivel_e_tokens_restritos(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SEGREDO_MESTRE", MESTRE)
    kong = tmp_path / "kong.yml"
    tokens = tmp_path / "tokens.json"
    gt.main(["--unidades", "2", "--saida-kong", str(kong), "--saida-tokens", str(tokens)])
    # kong.yml precisa ser legível pelo usuário `kong` do contêiner; tokens, só pelo dono
    assert kong.stat().st_mode & 0o777 == 0o644
    assert tokens.stat().st_mode & 0o777 == 0o600
