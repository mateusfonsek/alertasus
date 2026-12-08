# Topologia do RabbitMQ

[`definitions.json`](definitions.json) declara a exchange, as filas e os bindings do AlertaSUS. A decisão e as alternativas estão no [ADR 0007](../../docs/adr/0007-topologia-retry-dlq.md).

```text
exchange "notificacoes" (fanout, durável)
 ├── agregacao.notificacoes ──falha transitória──► agregacao.retry (TTL 5 s) ──► volta à fila
 │                          ──falha definitiva───► agregacao.dlq
 └── alertas.notificacoes   ──falha transitória──► alertas.retry   (TTL 5 s) ──► volta à fila
                            ──falha definitiva───► alertas.dlq
```

## Como é aplicada

O serviço `rabbitmq-topologia` do Compose importa o arquivo pela API de gerenciamento (`rabbitmqadmin import`) e termina. Ingestão, Agregação e Alertas só sobem depois que ele termina com sucesso.

O arquivo **não** é carregado na partida do broker (`load_definitions`). Com essa opção, o RabbitMQ deixa de criar o vhost e o usuário do `.env`, e a senha teria de ser versionada.

Para reaplicar depois de alterar o arquivo:

```bash
docker compose up rabbitmq-topologia
```

## Regras para alterar

- A exchange `notificacoes` precisa ter **exatamente** os parâmetros que a Ingestão declara (fanout, durável, sem `auto_delete`). Se forem diferentes, o RabbitMQ recusa a declaração e a Ingestão não sobe.
- A importação só cria o que não existe. Mudar os argumentos de uma fila que já existe (por exemplo, o TTL) faz o RabbitMQ recusar a importação. Nesse caso, apague a fila pela interface de gerenciamento ou recrie o volume com `docker compose down -v` (isso apaga as mensagens).
- Um consumidor novo ganha o mesmo trio de filas: `<nome>.notificacoes` ligada à exchange, `<nome>.retry` e `<nome>.dlq`.

## Inspecionar as filas

Interface de gerenciamento em [http://localhost:15672](http://localhost:15672), com o `RABBITMQ_USER` e o `RABBITMQ_PASS` do `.env`. Pela linha de comando:

```bash
docker compose exec rabbitmq rabbitmqctl list_queues name messages consumers
```
