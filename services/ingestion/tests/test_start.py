import app.start as start
from app.start import limpar_metricas_anteriores


def test_limpa_arquivos_multiprocesso_antigos(tmp_path, monkeypatch):
    (tmp_path / "counter_123.db").write_bytes(b"old metrics")
    (tmp_path / "histogram_123.db").write_bytes(b"old metrics")
    (tmp_path / "keep.txt").write_text("keep")
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))

    limpar_metricas_anteriores()

    assert not list(tmp_path.glob("*.db"))
    assert (tmp_path / "keep.txt").read_text() == "keep"


def test_sem_diretorio_multiprocesso_nao_faz_nada(monkeypatch):
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)

    limpar_metricas_anteriores()


def test_main_configura_keepalive_antes_de_iniciar_workers(monkeypatch):
    chamada = {}
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    monkeypatch.setattr(
        start.os,
        "execvp",
        lambda executavel, argumentos: chamada.update(
            executavel=executavel, argumentos=argumentos
        ),
    )

    start.main()

    assert chamada["executavel"] == "uvicorn"
    assert chamada["argumentos"][chamada["argumentos"].index("--timeout-keep-alive") + 1] == "75"
