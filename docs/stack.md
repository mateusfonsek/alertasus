# Stack tecnológica

Este documento descreve a stack que está configurada no repositório e separa o que já pode ser executado localmente das tecnologias previstas para a arquitetura-alvo. A referência para a configuração executável é o [`docker-compose.yml`](../docker-compose.yml); decisões ainda em aberto devem ser registradas em ADRs em [`docs/adr/`](adr/).

> **Estado atual:** Projeto 03 em andamento. O Serviço de Ingestão e o simulador de unidades estão implementados, seguindo o [contrato da notificação](contratos/evento-notificacao.md). O API Gateway (Kong 3.9.5) está implementado e é a única entrada da API. Agregação, Alertas e Consulta ainda são esqueletos com endpoints de health check.

## Stack executável

| Camada | Tecnologia e versão/imagem | Uso atual |
|---|---|---|
| Linguagem dos serviços | Python 3.12 (`python:3.12-slim`) | Runtime dos quatro serviços. |
| Framework HTTP | FastAPI 0.115.5 | API mínima dos serviços. |
| Servidor ASGI | Uvicorn 0.32.1 | Expõe cada API na porta 8000 do container. |
| Gateway | Kong 3.9.5 (`kong:3.9.5`), modo DB-less | Única entrada da API na porta 8000: JWT por unidade, plugin `acl`, rate limiting por consumer e métricas do Prometheus em `kong:8100/metrics` (rede interna). Configuração gerada por `scripts/gerar_tokens.py` ([ADR 0005](adr/0005-api-gateway-kong.md)). |
| Broker | RabbitMQ 3.13 (`rabbitmq:3.13-management`) | Serviço de infraestrutura no Compose; interface de gerenciamento na porta 15672 do host (o AMQP 5672 fica na rede interna). |
| Banco relacional | PostgreSQL 16 (`postgres:16-alpine`) | Serviço de infraestrutura; porta 5432 só na rede interna e volume persistente `pg_data`. |
| Cache | Redis 7 (`redis:7-alpine`) | Serviço de infraestrutura; porta 6379 só na rede interna. |
| Orquestração local | Docker Compose v2 | Constrói e executa os serviços e a infraestrutura na rede `alertasus-net`. |
| Validação do contrato | Pydantic 2.14.4 | Modelos da notificação e do evento na Ingestão; também geram os esquemas JSON em `docs/contratos/`. Versão fixada para o esquema gerado ser o mesmo em qualquer máquina. |
| Cliente AMQP | aio-pika 9.4.3 | Publicação na exchange `notificacoes` com *publisher confirms* (Ingestão). |
| Cliente Redis | redis-py 5.2.0 | Registro de idempotência da Ingestão ([ADR 0006](adr/0006-idempotencia-notificacoes.md)). |
| Métricas | prometheus-client 0.21.0 | Endpoint `GET /metrics` da Ingestão. |
| Simulador | Python 3.12 + HTTPX 0.27.2 | Gera notificações sintéticas em ritmo controlado (`simulator/`). |
| Testes de carga | k6 (`grafana/k6:0.54.0`) | Scripts em `tests/load/`: T1 (vazão de ingestão) e T6 (isolamento por unidade, pelo Gateway). |
| Testes | pytest 8.3.3 e HTTPX 0.27.2 | Testes unitários de cada serviço e testes de integração em `tests/integration/` (estes também usam pika 1.3.2 e psycopg 3.2.3). |
| Lint | Ruff 0.7.4 | Verificação estática dos serviços. |
| CI | GitHub Actions | Executa lint e testes por serviço, valida a configuração do Compose, roda os testes de integração em modo direto e pelo Gateway (job `integracao`) e um job informativo de segurança (`seguranca`: pip-audit, Trivy e SBOM). |

As dependências Python acima estão declaradas nos `requirements.txt` de cada serviço; cada serviço instala apenas as bibliotecas de que precisa.

### Serviços e portas

Só duas portas são publicadas no host por `docker compose up`. Os serviços se falam pelos nomes na rede interna `alertasus-net`.

| Serviço | Porta no host | Porta interna | Dependências declaradas no Compose |
|---|---:|---:|---|
| `kong` | 8000 | 8000 (proxy), 8100 (métricas) | `ingestion` saudável |
| `rabbitmq` | 15672 (Management UI) | 5672, 15672 | — |
| `ingestion` | — | 8000 | RabbitMQ e Redis |
| `aggregation` | — | 8000 | RabbitMQ e PostgreSQL |
| `alerts` | — | 8000 | RabbitMQ e PostgreSQL |
| `query` | — | 8000 | PostgreSQL e Redis |
| `postgres` | — | 5432 | — |
| `redis` | — | 6379 | — |

O `docker-compose.dev.yml` re-publica 5672, 5432, 6379 e a Ingestão direta em 8001, só para depuração e testes locais. Não o use na demonstração: a porta 8001 acessa a Ingestão sem o Gateway.

As dependências com `condition: service_healthy` aguardam os health checks dos serviços de infraestrutura. A Ingestão já usa RabbitMQ e Redis, oferece `POST /api/v1/notificacoes`, `GET /health`, `GET /ready` e `GET /metrics`, e tem healthcheck próprio no Compose (baseado em `/ready`; o Kong não expõe esse endpoint, então ele só é acessível diretamente com o `docker-compose.dev.yml`). Nos demais serviços, os clientes de RabbitMQ, PostgreSQL e Redis ainda não estão implementados; eles oferecem apenas `GET /health` e `GET /`.

O simulador fica no perfil `demo` do Compose e só sobe sob demanda: `docker compose --profile demo run --rm simulator --tokens /gateway/tokens.json --cenario surto --taxa 20 --duracao 120`. Ele passa pelo Gateway, com os tokens de `gateway/tokens.json`.

O PostgreSQL persiste dados no volume nomeado `pg_data`. RabbitMQ e Redis não têm volumes configurados; não conte com a preservação de seus dados ao recriar os containers.

## Arquitetura-alvo e itens pendentes

As tecnologias e padrões abaixo fazem parte da proposta, mas não devem ser confundidos com funcionalidades já disponíveis no Compose:

| Item | Estado | Observação |
|---|---|---|
| RabbitMQ com fanout, filas de consumidores, retry e DLQ | Planejado | O broker está no Compose; topologia, consumidores e política de retry/DLQ ainda precisam ser implementados. |
| PostgreSQL com dados de domínio e Materialized Views | Planejado | O banco está no Compose; esquema, migrações e views não estão definidos no código atual. |
| Redis como cache-aside do serviço de consulta | Planejado | Redis está no Compose; integração e política de expiração ainda não foram implementadas. |
| API Gateway | Implementado | Kong 3.9.5 em modo DB-less ([ADR 0005](adr/0005-api-gateway-kong.md)). Pendente: a rota de consulta aponta para o serviço `query`, ainda esqueleto, e a política `local` do rate limiting precisaria virar `redis` se o Kong fosse replicado. |
| Painel | Planejado | Grafana é a tecnologia prevista; não há container configurado. |
| Coleta de métricas | Planejado | Prometheus é a tecnologia prevista; não há container nem endpoints `/metrics` configurados. |
| Carga e simulação | Parcial | Simulador implementado em `simulator/`; scripts k6 do T1 e do T6 em `tests/load/`. Os demais testes de carga pertencem às outras frentes. |
| Idempotência de notificações | Decidido; camada 1 implementada | Duas camadas ([ADR 0006](adr/0006-idempotencia-notificacoes.md)): Redis na Ingestão (implementado) e chave primária em `notificacao_id` nos consumidores (pendente). |
| Persistência por serviço | Decisão arquitetural pendente | O Compose atual prevê um PostgreSQL compartilhado; registrar o trade-off frente a database-per-service em ADR. |

Detalhes dos containers, fluxos e padrões estão no [diagrama C4 nível 2](c4/nivel-2-containers.md). Quando uma decisão pendente for tomada, registre contexto, alternativas, decisão e consequências em um ADR e atualize este documento e o diagrama.

## Configuração e segurança

- As credenciais (RabbitMQ, PostgreSQL) e o segredo mestre do Gateway ficam no `.env`, que não é versionado. O modelo é o `.env.example`, com valores de exemplo que não devem ser usados em nenhum ambiente real.
- Do `JWT_SEGREDO_MESTRE` derivam os segredos JWT de cada unidade (HMAC-SHA256 do mestre com o nome da unidade). `gateway/kong.yml` e `gateway/tokens.json` são gerados por `scripts/gerar_tokens.py`, contêm segredos e não são versionados.
- A única entrada da API é o Gateway (porta 8000). As portas de PostgreSQL, Redis, AMQP e dos serviços ficam na rede interna; só o `docker-compose.dev.yml` as publica, para depuração.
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

Os endpoints `/health` dos serviços não estão mais publicados no host; com o `docker-compose.dev.yml`, a Ingestão responde em `http://localhost:8001/health`.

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
