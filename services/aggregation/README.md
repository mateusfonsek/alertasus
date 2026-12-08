# Serviço de Agregação

Lado de **escrita** do CQRS. Consome a fila `agregacao.notificacoes` (uma cópia de cada evento da exchange fanout `notificacoes`), valida o domínio contra a tabela `municipios`, grava cada notificação **uma única vez** na tabela `casos` e mantém atualizadas as duas **Materialized Views** que formam o modelo de leitura do painel.

Falhas transitórias passam pela fila de retry e falhas definitivas vão para a DLQ ([ADR 0007](../../docs/adr/0007-topologia-retry-dlq.md)). O refresh das views segue o [ADR 0008](../../docs/adr/0008-refresh-materialized-views.md), e a divisão das tabelas entre os serviços, o [ADR 0009](../../docs/adr/0009-banco-compartilhado-dono-unico.md).

## Endpoints

O serviço não recebe tráfego de negócio por HTTP. Os casos agregados são lidos pelo Serviço de Consulta e pelo Grafana.

| Método e rota | Uso |
|---|---|
| `GET /health` | *Liveness*: o processo está de pé |
| `GET /ready` | *Readiness*: `200` quando está consumindo do RabbitMQ e o PostgreSQL responde. Informa também o momento do último refresh |
| `GET /metrics` | Métricas no formato do Prometheus |
| `GET /` | Fila consumida e intervalo de refresh |

Com o `docker-compose.dev.yml`, o serviço fica acessível em `http://localhost:8002`.

## Processamento de um evento

```text
agregacao.notificacoes ─► valida o evento (contrato, seção 3)
                           │ JSON inválido, fora do contrato
                           │ ou município fora da tabela municipios ──► agregacao.dlq (sem retry)
                           ▼
                         INSERT INTO casos … ON CONFLICT (notificacao_id) DO NOTHING
                           │ já existia ──► descarta (reenvio ou reentrega) e confirma
                           │ erro (banco fora do ar, timeout)
                           │   x-tentativas + 1 < 5 ──────────────────► agregacao.retry ──5 s──► volta à fila
                           │   x-tentativas + 1 = 5 ──────────────────► agregacao.dlq
                           ▼
                         ack
```

O consumidor ([`app/consumidor.py`](app/consumidor.py)) é uma cópia do consumidor do Serviço de Alertas. A duplicação é um trade-off aceito: os serviços não compartilham biblioteca Python ([`docs/trade-offs.md`](../../docs/trade-offs.md)).

A lista de municípios válidos é lida da tabela `municipios` na partida. Se o banco recusar o município pela chave estrangeira (a tabela mudou depois da partida), o evento também vai para a DLQ com motivo `municipio_inexistente`.

## Refresh das views e atraso fim a fim

Uma tarefa periódica, a cada `REFRESH_INTERVALO_S` (3 s por padrão):

1. tenta a trava consultiva `pg_try_advisory_lock`; se outra réplica a detém, pula o ciclo;
2. lê os casos já gravados que ainda não apareceram nas views (`visivel_em IS NULL`);
3. faz `REFRESH MATERIALIZED VIEW CONCURRENTLY` nas duas views, sem bloquear quem está lendo;
4. marca esses casos com `visivel_em = clock_timestamp()` e registra `visivel_em − enviado_em` no histograma `atraso_fim_a_fim_segundos` (critério T2: p95 ≤ 10 s).

Como os casos do passo 2 já estavam confirmados antes do refresh começar, todos entram no snapshot do refresh: o atraso medido é o momento real em que o caso ficou visível para o painel. Uma falha no refresh (banco fora do ar) não derruba o serviço; o ciclo seguinte tenta de novo com uma conexão nova.

## Tabelas e views

Criadas pelo próprio serviço na partida, de forma idempotente e sob trava consultiva ([`app/esquema.sql`](app/esquema.sql)). Só este serviço escreve nelas.

| Objeto | Chave | Conteúdo |
|---|---|---|
| `municipios` | `codigo_ibge` | Municípios de referência da seção 4 do contrato (semeados pelo esquema) |
| `casos` | `notificacao_id` | Uma linha por notificação: segunda camada da idempotência ([ADR 0006](../../docs/adr/0006-idempotencia-notificacoes.md)). Guarda `enviado_em`, `recebido_em`, `processado_em` e `visivel_em` |
| `mv_casos_bairro_semana` | único: `agravo, municipio_ibge, bairro, semana` | Total de casos por agravo, bairro e semana epidemiológica |
| `mv_casos_municipio_semana` | único: `agravo, municipio_ibge, semana` | Total de casos por agravo, município e semana epidemiológica |

Conferência rápida:

```bash
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT * FROM mv_casos_bairro_semana ORDER BY total DESC LIMIT 10"'
```

Os scripts só são aplicados com `CREATE … IF NOT EXISTS`. Para recriar o banco do zero, use `docker compose down -v`.

## Configuração

| Variável | Padrão | Descrição |
|---|---|---|
| `RABBITMQ_URL` | `amqp://alertasus:alertasus@rabbitmq:5672/` | Conexão com o broker |
| `DATABASE_URL` | `postgresql://alertasus:alertasus@postgres:5432/alertasus` | Conexão com o PostgreSQL |
| `FILA` / `FILA_RETRY` / `FILA_DLQ` | `agregacao.notificacoes` / `agregacao.retry` / `agregacao.dlq` | Filas da topologia ([`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json)) |
| `PREFETCH` | `50` | Mensagens entregues sem `ack` ao mesmo tempo |
| `MAX_TENTATIVAS` | `5` | Tentativas antes da DLQ. Toleram cerca de 40 s de banco fora do ar |
| `POOL_MAX` | `10` | Conexões no pool do PostgreSQL |
| `POOL_TIMEOUT_S` | `5` | Espera máxima por uma conexão; depois disso, a falha segue para o retry |
| `CONEXAO_TENTATIVAS` / `CONEXAO_INTERVALO_S` | `30` / `2` | Tentativas de conexão na partida |
| `REFRESH_INTERVALO_S` | `3` | Intervalo entre os refreshes das views |
| `REFRESH_LOTE_MAX` | `50000` | Máximo de casos marcados como visíveis por refresh |
| `LOG_LEVEL` | `INFO` | Use `WARNING` nos testes de carga |
| `SERVICE_NAME` | `aggregation` | Nome nos logs e no `/health` |

## Métricas

| Métrica | Tipo | Descrição |
|---|---|---|
| `alertasus_eventos_processados_total{resultado}` | contador | `ok`, `duplicada`, `retry`, `dlq` (mesmo nome dos Alertas; o rótulo `job` separa os dois) |
| `alertasus_eventos_dlq_total{motivo}` | contador | Mensagens enviadas à DLQ, por motivo |
| `alertasus_processamento_duracao_segundos` | histograma | Tempo do recebimento ao `ack` |
| `atraso_fim_a_fim_segundos` | histograma | Do envio pela unidade até o caso aparecer nas views (T2) |
| `alertasus_refresh_views_duracao_segundos` | histograma | Duração do refresh das duas views |
| `alertasus_refresh_views_total{resultado}` | contador | `ok`, `ignorado` (outra réplica tinha a trava), `erro` |
| `alertasus_refresh_views_ultimo_sucesso_timestamp` | gauge | Momento do último refresh bem-sucedido |

## Testes

```bash
cd services/aggregation
pip install -r requirements.txt
ruff check .
pytest -q
```

Os testes unitários usam implementações falsas do PostgreSQL e do RabbitMQ ([`tests/conftest.py`](tests/conftest.py)). Os testes contra o ambiente no ar (T2, T4 completo, T5 da Agregação e T11) estão descritos em [`tests/README.md`](../../tests/README.md).
