"""Consumidor AMQP com retry e DLQ (ADR 0007).

Desenho comum aos consumidores do AlertaSUS (Alertas e Agregação). Cópia do
consumidor do Serviço de Alertas: a duplicação é um trade-off aceito (sem
biblioteca compartilhada entre serviços; ver docs/trade-offs.md):

- ack manual, só depois de o efeito estar gravado;
- falha definitiva (FalhaDefinitiva): direto para a DLQ, sem retry;
- outra falha (banco fora do ar, timeout): cópia para a fila de retry, que
  devolve a mensagem à fila principal depois do TTL. O cabeçalho x-tentativas
  conta as falhas; ao atingir max_tentativas, a mensagem vai para a DLQ;
- a cópia é publicada com confirmação do broker antes do ack da original.
  Se o processo cair entre os dois passos, a original volta (at-least-once)
  e a idempotência por notificacao_id evita a contagem em dobro.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import perf_counter

import aio_pika
from aio_pika.abc import (
    AbstractIncomingMessage,
    AbstractQueue,
    AbstractRobustConnection,
)

from app.metricas import DLQ, EVENTOS, PROCESSAMENTO_SEGUNDOS

log = logging.getLogger("alertasus.agregacao.consumidor")

CABECALHO_TENTATIVAS = "x-tentativas"
CABECALHO_MOTIVO = "x-motivo"
CABECALHO_ERRO = "x-erro"
CABECALHO_FILA_ORIGEM = "x-fila-origem"
MOTIVO_TENTATIVAS_ESGOTADAS = "tentativas_esgotadas"
TAMANHO_MAXIMO_ERRO = 500

Processar = Callable[[bytes], Awaitable[str]]
Publicar = Callable[[str, aio_pika.Message], Awaitable[None]]


class FalhaDefinitiva(Exception):
    """A mensagem nunca será processada com sucesso: vai para a DLQ sem retry."""

    def __init__(self, motivo: str, detalhe: str) -> None:
        super().__init__(f"{motivo}: {detalhe}")
        self.motivo = motivo
        self.detalhe = detalhe


def tentativas_anteriores(cabecalhos: dict | None) -> int:
    valor = (cabecalhos or {}).get(CABECALHO_TENTATIVAS, 0)
    try:
        return max(int(valor), 0)
    except (TypeError, ValueError):
        return 0


def copiar(mensagem: AbstractIncomingMessage, cabecalhos: dict) -> aio_pika.Message:
    """Cópia persistente da mensagem, com os cabeçalhos acrescentados.

    O x-death é removido: quem conta as tentativas é o x-tentativas.
    """
    herdados = {
        chave: valor
        for chave, valor in (mensagem.headers or {}).items()
        if chave != "x-death"
    }
    return aio_pika.Message(
        body=mensagem.body,
        headers={**herdados, **cabecalhos},
        content_type=mensagem.content_type,
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        message_id=mensagem.message_id,
        type=mensagem.type,
        timestamp=mensagem.timestamp,
    )


class ConsumidorComRetry:
    def __init__(
        self,
        processar: Processar,
        publicar: Publicar,
        fila: str,
        fila_retry: str,
        fila_dlq: str,
        max_tentativas: int,
    ) -> None:
        self._processar = processar
        self._publicar = publicar
        self._fila = fila
        self._fila_retry = fila_retry
        self._fila_dlq = fila_dlq
        self._max_tentativas = max_tentativas

    async def tratar(self, mensagem: AbstractIncomingMessage) -> None:
        inicio = perf_counter()
        contexto = {"notificacao_id": mensagem.message_id, "fila": self._fila}
        try:
            resultado = await self._processar(mensagem.body)
        except FalhaDefinitiva as falha:
            await self._para_dlq(mensagem, falha.motivo, falha.detalhe, contexto)
        except Exception as erro:  # qualquer outra falha é tratada como transitória
            await self._falha_transitoria(mensagem, erro, contexto)
        else:
            await mensagem.ack()
            EVENTOS.labels(resultado).inc()
        finally:
            PROCESSAMENTO_SEGUNDOS.observe(perf_counter() - inicio)

    async def _falha_transitoria(
        self, mensagem: AbstractIncomingMessage, erro: Exception, contexto: dict
    ) -> None:
        falhas = tentativas_anteriores(mensagem.headers) + 1
        detalhe = f"{type(erro).__name__}: {erro}"
        if falhas >= self._max_tentativas:
            await self._para_dlq(
                mensagem, MOTIVO_TENTATIVAS_ESGOTADAS, detalhe, contexto, falhas
            )
            return
        cabecalhos = {CABECALHO_TENTATIVAS: falhas, CABECALHO_ERRO: _resumo(detalhe)}
        if await self._desviar(mensagem, self._fila_retry, cabecalhos, contexto):
            EVENTOS.labels("retry").inc()
            log.warning(
                "falha transitória; evento enviado à fila de retry",
                extra={"contexto": {**contexto, "tentativa": falhas, "erro": detalhe}},
            )

    async def _para_dlq(
        self,
        mensagem: AbstractIncomingMessage,
        motivo: str,
        detalhe: str,
        contexto: dict,
        falhas: int | None = None,
    ) -> None:
        cabecalhos = {
            CABECALHO_MOTIVO: motivo,
            CABECALHO_ERRO: _resumo(detalhe),
            CABECALHO_FILA_ORIGEM: self._fila,
            CABECALHO_TENTATIVAS: falhas or tentativas_anteriores(mensagem.headers),
        }
        if await self._desviar(mensagem, self._fila_dlq, cabecalhos, contexto):
            EVENTOS.labels("dlq").inc()
            DLQ.labels(motivo).inc()
            log.error(
                "evento enviado à DLQ",
                extra={"contexto": {**contexto, "motivo": motivo, "erro": detalhe}},
            )

    async def _desviar(
        self,
        mensagem: AbstractIncomingMessage,
        destino: str,
        cabecalhos: dict,
        contexto: dict,
    ) -> bool:
        """Publica a cópia (com confirmação) e só então confirma a original."""
        try:
            await self._publicar(destino, copiar(mensagem, cabecalhos))
        except Exception as erro:
            # Sem a cópia confirmada, a original volta para a fila: nada se perde.
            log.error(
                "falha ao publicar no destino; evento devolvido à fila",
                extra={"contexto": {**contexto, "destino": destino, "erro": str(erro)}},
            )
            await mensagem.nack(requeue=True)
            return False
        await mensagem.ack()
        return True


def _resumo(texto: str) -> str:
    return texto[:TAMANHO_MAXIMO_ERRO]


class ConexaoRabbitMQ:
    """Conexão robusta (reconecta sozinha) que alimenta um ConsumidorComRetry."""

    def __init__(self, url: str, prefetch: int) -> None:
        self._url = url
        self._prefetch = prefetch
        self._conexao: AbstractRobustConnection | None = None
        self._canal = None
        self._fila: AbstractQueue | None = None

    async def conectar(self, tentativas: int, intervalo_s: float) -> None:
        for tentativa in range(1, tentativas + 1):
            try:
                self._conexao = await aio_pika.connect_robust(self._url)
                break
            except (aio_pika.exceptions.AMQPConnectionError, OSError) as erro:
                if tentativa == tentativas:
                    raise
                log.warning(
                    "RabbitMQ indisponível; nova tentativa",
                    extra={"contexto": {"tentativa": tentativa, "erro": str(erro)}},
                )
                await asyncio.sleep(intervalo_s)
        # Confirmações do broker e on_return_raises: a cópia para o retry ou a DLQ
        # só conta como publicada se chegou a uma fila.
        self._canal = await self._conexao.channel(
            publisher_confirms=True, on_return_raises=True
        )
        await self._canal.set_qos(prefetch_count=self._prefetch)

    async def publicar(self, fila: str, mensagem: aio_pika.Message) -> None:
        await self._canal.default_exchange.publish(
            mensagem, routing_key=fila, mandatory=True
        )

    async def consumir(self, fila: str, consumidor: ConsumidorComRetry) -> None:
        # ensure=True: falha na partida se a topologia (ADR 0007) não foi aplicada.
        # A referência em self._fila é obrigatória: o canal robusto guarda as filas
        # num WeakSet, e uma fila sem referência forte é coletada e deixa de ter o
        # consumidor restaurado quando a conexão com o broker volta.
        self._fila = await self._canal.get_queue(fila, ensure=True)
        await self._fila.consume(consumidor.tratar)

    def pronto(self) -> bool:
        return (
            self._fila is not None
            and self._conexao is not None
            and not self._conexao.is_closed
        )

    async def fechar(self) -> None:
        if self._conexao is not None:
            await self._conexao.close()
