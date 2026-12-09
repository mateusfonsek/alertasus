# Stack tecnológica

Este documento descreve a stack que está configurada no repositório e separa o que já pode ser executado localmente das tecnologias previstas para a arquitetura-alvo. A referência para a configuração executável é o [`docker-compose.yml`](../docker-compose.yml); decisões ainda em aberto devem ser registradas em ADRs em [`docs/adr/`](adr/).

> **Estado atual:** Projeto 03 em fase de validação final. Estão implementados:
>
> - os Serviços de Ingestão, Agregação, Alertas e Consulta;
> - o simulador de unidades, seguindo o [contrato da notificação](contratos/evento-notificacao.md);
> - o API Gateway (Kong 3.9.5), única entrada da API de negócio;
> - a topologia do RabbitMQ, com filas por consumidor, retry e DLQ ([ADR 0007](adr/0007-topologia-retry-dlq.md));
> - Prometheus e Grafana provisionados.
>
> O T1 ainda está parcial: o último ensaio mediu 497,43 req/s (meta ≥500) e
> p95 de 165,92 ms no patamar. Veja os resultados detalhados em
> [`docs/testes/resultados.md`](testes/resultados.md).

## Stack executável

| Camada | Tecnologia e versão/imagem | Uso atual |
|---|---|---|
| Linguagem dos serviços | Python 3.12 (`python:3.12-slim`) | Runtime dos quatro serviços. |
| Framework HTTP | FastAPI 0.115.5 | API mínima dos serviços. |
| Servidor ASGI | Uvicorn 0.32.1 | Expõe cada API na porta 8000 do container. |
| Gateway | Kong 3.9.5 (`kong:3.9.5`), modo DB-less | Única entrada da API na porta 8000: JWT por unidade, plugin `acl`, rate limiting por consumer e métricas do Prometheus em `kong:8100/metrics` (rede interna). Configuração gerada por `scripts/gerar_tokens.py` ([ADR 0005](adr/0005-api-gateway-kong.md)). |
| Broker | RabbitMQ 3.13 (`rabbitmq:3.13-management`) | Exchange fanout `notificacoes` e, para cada consumidor, fila principal, fila de retry (TTL de 5 s) e DLQ, declaradas em `infra/rabbitmq/definitions.json` e aplicadas pelo serviço `rabbitmq-topologia` ([ADR 0007](adr/0007-topologia-retry-dlq.md)). Volume `rabbitmq_data` e hostname fixo. Interface de gerenciamento na porta 15672 do host (o AMQP 5672 fica na rede interna). Plugin `rabbitmq_prometheus` ativo (porta 15692, rede interna). |
| Banco relacional | PostgreSQL 16 (`postgres:16-alpine`) | Serviço de infraestrutura; porta 5432 só na rede interna e volume persistente `pg_data`. |
| Cache | Redis 7 (`redis:7-alpine`) | Serviço de infraestrutura; porta 6379 só na rede interna. |
| Orquestração local | Docker Compose v2 | Constrói e executa os serviços e a infraestrutura na rede `alertasus-net`. |
| Validação do contrato | Pydantic 2.14.4 | Modelos da notificação e do evento na Ingestão; também geram os esquemas JSON em `docs/contratos/`. Versão fixada para o esquema gerado ser o mesmo em qualquer máquina. |
| Cliente AMQP | aio-pika 9.4.3 | Publicação confirmada pela Ingestão e consumo com `ack` manual, retry e DLQ por Agregação e Alertas. |
| Cliente PostgreSQL | psycopg 3.2.3 e psycopg-pool 3.2.4 | Pools assíncronos dos serviços de Agregação, Alertas e Consulta. |
| Cliente Redis | redis-py 5.2.0 (Ingestão), 5.2.1 (Consulta) | Idempotência da Ingestão ([ADR 0006](adr/0006-idempotencia-notificacoes.md)) e cache-aside da Consulta. |
| Métricas | prometheus-client 0.21.0 | Endpoint `/metrics` nos quatro serviços; histogramas HTTP com `method`, `route` e `status` na Ingestão e Consulta; métricas de domínio nos quatro serviços. |
| Simulador | Python 3.12 + HTTPX 0.27.2 | Gera notificações sintéticas em ritmo controlado (`simulator/`). |
| Testes de carga | k6 (`grafana/k6:0.54.0`) | Scripts em `tests/load/`: T1, T6, T7 (consulta) e T10 (cache-aside). |
| Testes | pytest 8.3.3 e HTTPX 0.27.2 | Testes unitários de cada serviço e testes de integração em `tests/integration/` (estes também usam pika 1.3.2 e psycopg 3.2.3). O T3 (resiliência) é um script em `tests/resilience/`. |
| Lint | Ruff 0.7.4 | Verificação estática dos serviços. |
| CI | GitHub Actions | Executa lint e testes por serviço, valida a configuração do Compose, roda os testes de integração em modo direto e pelo Gateway (job `integracao`) e um job informativo de segurança (`seguranca`: pip-audit, Trivy e SBOM). |

As dependências Python acima estão declaradas nos `requirements.txt` de cada serviço; cada serviço instala apenas as bibliotecas de que precisa.

### Serviços e portas

Três serviços publicam portas no host por `docker compose up`: Kong, Grafana
(somente em `127.0.0.1`) e a interface de gerenciamento do RabbitMQ. Os demais
serviços se falam pelos nomes na rede interna `alertasus-net`.

| Serviço | Porta no host | Porta interna | Dependências declaradas no Compose |
|---|---:|---:|---|
| `kong` | 8000 | 8000 (proxy), 8100 (métricas) | `ingestion` saudável |
| `grafana` | 3000 (127.0.0.1) | 3000 | Prometheus iniciado; PostgreSQL saudável |
| `rabbitmq` | 15672 (Management UI) | 5672, 15672, 15692 (métricas) | — |
| `rabbitmq-topologia` | — | — | RabbitMQ saudável; aplica as filas e termina |
| `ingestion` | — | 8000 | Topologia aplicada e Redis saudável |
| `aggregation` | — | 8000 | Topologia aplicada e PostgreSQL saudável |
| `alerts` | — | 8000 | Topologia aplicada e PostgreSQL saudável |
| `query` | — | 8000 | PostgreSQL e Redis saudáveis |
| `postgres` | — | 5432 | — |
| `redis` | — | 6379 | — |
| `prometheus` | — | 9090 | Os quatro serviços de aplicação saudáveis |

O `docker-compose.dev.yml` publica em `127.0.0.1` as portas 5672, 5432 e
6379, além das APIs internas: Ingestão em 8001, Agregação em 8002, Alertas em
8003 e Consulta em 8004. Use apenas para depuração e testes locais; a porta
8001 acessa a Ingestão sem o Gateway.

As dependências com `condition: service_healthy` aguardam os health checks dos serviços de infraestrutura, e `service_completed_successfully` aguarda o `rabbitmq-topologia` terminar: sem filas ligadas à exchange, a Ingestão responderia `503`.

- **Ingestão:** usa RabbitMQ e Redis e oferece `POST /api/v1/notificacoes`, `GET /health`, `GET /ready` e `GET /metrics`. O healthcheck no Compose é baseado em `/ready`; como o Kong não expõe esse endpoint, ele só é acessível diretamente com o `docker-compose.dev.yml`.
- **Agregação:** consome `agregacao.notificacoes`, valida o município, grava idempotentemente em `casos`, atualiza as Materialized Views e expõe `/health`, `/ready` e `/metrics`.
- **Alertas:** consome `alertas.notificacoes`, mantém a própria inbox/contagem e grava alertas; expõe `/health`, `/ready` e `/metrics` ([README](../services/alerts/README.md)).
- **Consulta:** executa somente `SELECT` nas Materialized Views e na tabela `alertas`; usa cache-aside Redis de 5 s e expõe `GET /api/v1/casos/semanal`, `GET /api/v1/casos/ranking`, `GET /api/v1/alertas`, `/health`, `/ready` e `/metrics`.

O simulador fica no perfil `demo` do Compose e só sobe sob demanda: `docker compose --profile demo run --rm simulator --tokens /gateway/tokens.json --cenario surto --taxa 20 --duracao 120`. Ele passa pelo Gateway, com os tokens de `gateway/tokens.json`.

O PostgreSQL persiste dados no volume `pg_data` e o RabbitMQ, filas e mensagens persistentes, no volume `rabbitmq_data`. O Redis não tem volume; o registro de idempotência da Ingestão recomeça vazio quando ele é recriado, e a chave primária nos consumidores continua impedindo a contagem em dobro ([ADR 0006](adr/0006-idempotencia-notificacoes.md)).

## Arquitetura-alvo e itens pendentes

As tecnologias e padrões abaixo fazem parte da proposta, mas não devem ser confundidos com funcionalidades já disponíveis no Compose:

| Item | Estado | Observação |
|---|---|---|
| RabbitMQ com fanout, filas de consumidores, retry e DLQ | Implementado | Topologia em `infra/rabbitmq/definitions.json` e consumidor com retry e DLQ no Serviço de Alertas ([ADR 0007](adr/0007-topologia-retry-dlq.md)). A Agregação (Frente 3) reaproveita o mesmo desenho. |
| PostgreSQL com dados de domínio e Materialized Views | Implementado pela Frente 3 | Tabelas do domínio, `casos` e as duas Materialized Views são usadas pela Agregação e pela Consulta. |
| Redis como cache-aside do serviço de consulta | Implementado | TTL de 5 s, chave derivada dos parâmetros, `X-Cache: HIT|MISS` e fallback sem Redis. |
| API Gateway | Implementado | Kong 3.9.5 em modo DB-less ([ADR 0005](adr/0005-api-gateway-kong.md)); a rota de Consulta também atende o consumer `painel`. |
| Painel | Implementado | Grafana usa Infinity via Kong/Consulta para a Vigilância e Prometheus para o painel Técnico ([ADR 0010](adr/0010-fonte-dados-grafana.md)). |
| Coleta de métricas | Implementado | Prometheus configura Ingestão, Agregação, Alertas, Consulta, RabbitMQ e Kong; os dashboards usam métricas reais exportadas pelos serviços. |
| Carga e simulação | Parcial | T3 (zero perda), T7 isolado e T10 têm resultados aprovados; T7 simultâneo com T1 não atingiu a taxa. O T1 atingiu a meta de p95, mas ficou em 497,43 req/s. Resultados e pendências estão em [`docs/testes/resultados.md`](testes/resultados.md). |
| Idempotência de notificações | Implementada em todas as frentes | Duas camadas ([ADR 0006](adr/0006-idempotencia-notificacoes.md)): Redis na Ingestão e chave primária em `notificacao_id` nos consumidores. |
| Persistência por serviço | Decisão arquitetural registrada | O Compose usa PostgreSQL compartilhado com tabelas de dono único ([ADR 0009](adr/0009-banco-compartilhado-dono-unico.md)); database-per-service não foi adotado. |

Detalhes dos containers, fluxos e padrões estão no [diagrama C4 nível 2](c4/nivel-2-containers.md). Quando uma decisão pendente for tomada, registre contexto, alternativas, decisão e consequências em um ADR e atualize este documento e o diagrama.

## Configuração e segurança

- As credenciais (RabbitMQ, PostgreSQL e Grafana) e o segredo mestre do Gateway ficam no `.env`, que não é versionado. O modelo é o `.env.example`, com valores de exemplo que devem ser trocados antes de executar.
- Do `JWT_SEGREDO_MESTRE` derivam os segredos JWT de cada unidade (HMAC-SHA256 do mestre com o nome da unidade). `gateway/kong.yml` e `gateway/tokens.json` são gerados por `scripts/gerar_tokens.py`, contêm segredos e não são versionados.
- A única entrada da API de negócio é o Gateway (porta 8000). Grafana fica em `127.0.0.1:3000` e a interface RabbitMQ em `:15672`; PostgreSQL, Redis, AMQP e métricas ficam na rede interna, salvo no `docker-compose.dev.yml` para depuração.
- Os dados do projeto devem ser sintéticos; não use dados pessoais ou dados reais de pacientes.

## Executar localmente

Requisitos: Docker, Docker Compose v2 e Python 3.12 (para gerar a configuração do Gateway).

Na raiz do repositório:

```bash
cp .env.example .env              # e troque os segredos
python3 scripts/gerar_tokens.py   # gera gateway/kong.yml e gateway/tokens.json
docker compose up --build -d --wait
docker compose ps
```

O passo a passo completo (envio de uma notificação, simulador e testes) está no [README principal](../README.md#como-executar). Para verificar o Gateway sem token (deve responder `401`):

```bash
curl -i -X POST http://localhost:8000/api/v1/notificacoes
```

Os endpoints dos serviços não estão publicados no host; com o `docker-compose.dev.yml`, a Ingestão responde em `http://localhost:8001`, a Agregação em `:8002`, os Alertas em `:8003` e a Consulta em `:8004`.

Para validar localmente o código Python, o CI usa Ruff e pytest em cada serviço:

```bash
for svc in ingestion aggregation alerts query; do
  (cd "services/$svc" && ruff check . && pytest -q)
done
```

Para encerrar os containers preservando o volume do PostgreSQL:

```bash
docker compose down
```

`docker compose down -v` também remove o volume `pg_data` e apaga os dados persistidos.
