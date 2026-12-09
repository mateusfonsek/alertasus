"""Prepare per-container Prometheus metrics before starting Uvicorn workers."""

import os
from pathlib import Path


def limpar_metricas_anteriores() -> None:
    diretorio = os.getenv("PROMETHEUS_MULTIPROC_DIR")
    if not diretorio:
        return

    caminho = Path(diretorio)
    if not caminho.is_dir():
        raise RuntimeError(f"Diretório multiprocesso ausente: {caminho}")

    for arquivo in caminho.glob("*.db"):
        arquivo.unlink()


def main() -> None:
    limpar_metricas_anteriores()
    os.execvp(
        "uvicorn",
        [
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--workers",
            "4",
            # Keep Kong's reusable upstream sockets from outliving Uvicorn's timeout.
            "--timeout-keep-alive",
            "75",
            "--no-access-log",
        ],
    )


if __name__ == "__main__":
    main()
