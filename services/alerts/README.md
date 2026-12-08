# Serviço de Alertas

Consome a fila `alertas.notificacoes` (uma cópia de cada evento da exchange fanout `notificacoes`), mantém a **própria contagem** de casos por agravo, região (município e bairro) e semana epidemiológica, e registra um **alerta único** quando a contagem atinge o limiar do agravo.

A contagem não depende das views da Agregação: com a Agregação fora do ar, os alertas continuam funcionando. Falhas transitórias passam pela fila de retry e falhas definitivas vão para a DLQ ([ADR 0007](../../docs/adr/0007-topologia-retry-dlq.md)).

## Endpoints

O serviço não recebe tráfego de negócio por HTTP. Os alertas são lidos da tabela `alertas` pelo Serviço de Consulta.

| Método e rota | Uso |
|---|---|
| `GET /health` | *Liveness*: o processo está de pé |
| `GET /ready` | *Readiness*: `200` quando está consumindo do RabbitMQ e o PostgreSQL responde |
| `GET /metrics` | Métricas no formato do Prometheus |
| `GET /` | Fila consumida e limiares em vigor |

Com o `docker-compose.dev.yml`, o serviço fica acessível em `http://localhost:8003`.

## Processamento de um evento

```text
alertas.notificacoes ─► valida o evento (contrato, seção 3)
                         │ JSON inválido, fora do contrato
                         │ ou município inexistente ───────────► alertas.dlq (sem retry)
                         ▼
                       transação no PostgreSQL:
                         1. INSERT em alertas_processadas ──já existe──► descarta (reenvio)
                         2. alertas_contagem.total + 1
                         3. total ≥ limiar ──► INSERT em alertas (UNIQUE: uma vez por região e semana)
                         │ erro (banco fora do ar, timeout)
                         │   x-tentativas + 1 < 5 ──────────────► alertas.retry ──5 s──► volta à fila
                         │   x-tentativas + 1 = 5 ──────────────► alertas.dlq
                         ▼
                       ack
```

Antes do `ack` da original, a cópia para o retry ou para a DLQ é publicada com confirmação do broker. Se o processo cair no meio, a mensagem volta à fila, e a inbox `alertas_processadas` impede que seja contada duas vezes.

Na DLQ, cada mensagem leva os cabeçalhos `x-motivo` (`json_invalido`, `fora_do_contrato`, `municipio_inexistente` ou `tentativas_esgotadas`), `x-erro`, `x-fila-origem` e `x-tentativas`.

## Tabelas

Criadas pelo próprio serviço na partida, de forma idempotente ([`app/esquema.sql`](app/esquema.sql)). Só este serviço escreve nelas.

| Tabela | Chave | Conteúdo |
|---|---|---|
| `alertas_processadas` | `notificacao_id` | Inbox do consumidor: segunda camada da idempotência ([ADR 0006](../../docs/adr/0006-idempotencia-notificacoes.md)) |
| `alertas_contagem` | `agravo, municipio_ibge, bairro, semana` | Total de casos da região na semana |
| `alertas` | `id`; `UNIQUE (agravo, municipio_ibge, bairro, semana)` | Alerta disparado, com `total_no_disparo`, `limiar` e `disparado_em` |

Consulta dos alertas disparados:

```bash
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT * FROM alertas ORDER BY disparado_em DESC"'
```

## Configuração

| Variável | Padrão | Descrição |
|---|---|---|
| `RABBITMQ_URL` | `amqp://alertasus:alertasus@rabbitmq:5672/` | Conexão com o broker |
| `DATABASE_URL` | `postgresql://alertasus:alertasus@postgres:5432/alertasus` | Conexão com o PostgreSQL |
| `LIMIARES` | `{"dengue":50,"chikungunya":30,"sindrome_gripal":80}` | Casos por agravo, região e semana que disparam o alerta. Vazio usa o padrão; valor inválido impede a partida |
| `FILA` / `FILA_RETRY` / `FILA_DLQ` | `alertas.notificacoes` / `alertas.retry` / `alertas.dlq` | Filas da topologia ([`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json)) |
| `PREFETCH` | `20` | Mensagens entregues sem `ack` ao mesmo tempo |
| `MAX_TENTATIVAS` | `5` | Tentativas antes da DLQ. Toleram cerca de 40 s de banco fora do ar |
| `POOL_MAX` | `10` | Conexões no pool do PostgreSQL |
| `POOL_TIMEOUT_S` | `5` | Espera máxima por uma conexão; depois disso, a falha segue para o retry |
| `CONEXAO_TENTATIVAS` / `CONEXAO_INTERVALO_S` | `30` / `2` | Tentativas de conexão na partida |
| `LOG_LEVEL` | `INFO` | Use `WARNING` nos testes de carga |
| `SERVICE_NAME` | `alerts` | Nome nos logs e no `/health` |

## Métricas

| Métrica | Tipo | Descrição |
|---|---|---|
| `alertasus_eventos_processados_total{resultado}` | contador | `ok`, `duplicada`, `retry`, `dlq` |
| `alertasus_eventos_dlq_total{motivo}` | contador | Mensagens enviadas à DLQ, por motivo |
| `alertasus_alertas_disparados_total{agravo}` | contador | Alertas de surto disparados |
| `alertasus_processamento_duracao_segundos` | histograma | Tempo do recebimento ao `ack` |

## Logs

Uma linha JSON por evento, com `notificacao_id`, no mesmo formato da Ingestão. Os casos que mais importam:

```json
{"nivel": "WARNING", "servico": "alerts", "msg": "alerta de surto disparado", "notificacao_id": "…", "agravo": "dengue", "municipio_ibge": "2507507", "bairro": "Mangabeira", "semana": "2026-49", "total": 50, "limiar": 50}
{"nivel": "WARNING", "servico": "alerts", "msg": "falha transitória; evento enviado à fila de retry", "tentativa": 1, "erro": "PoolTimeout: …"}
{"nivel": "ERROR", "servico": "alerts", "msg": "evento enviado à DLQ", "motivo": "municipio_inexistente", "erro": "…"}
```

## Testes

```bash
cd services/alerts
pip install -r requirements.txt
ruff check .
pytest -q
```

Os testes unitários usam implementações falsas do PostgreSQL e do RabbitMQ ([`tests/conftest.py`](tests/conftest.py)). Os testes contra o ambiente no ar (T3, T5 e T9) estão descritos em [`tests/README.md`](../../tests/README.md).

## Reaproveitamento na Agregação

[`app/consumidor.py`](app/consumidor.py) não conhece as regras dos alertas. Ele recebe uma função `processar(corpo) -> "ok" | "duplicada"`, e a exceção `FalhaDefinitiva(motivo, detalhe)` marca o que vai direto para a DLQ. A Agregação usa o mesmo arquivo, trocando as filas (`agregacao.*`) e a função de processamento. O `metricas.py` dela precisa definir `EVENTOS`, `DLQ` e `PROCESSAMENTO_SEGUNDOS` com os mesmos nomes de métrica, para os painéis valerem para os dois consumidores.
