# ADRs — Architecture Decision Records

Cada arquivo desta pasta registra uma decisão de arquitetura do AlertaSUS: o problema, as alternativas consideradas, a decisão tomada e suas consequências.

| ADR | Decisão | Status |
|---|---|---|
| [0001](0001-microsservicos-cqrs.md) | Microsserviços com CQRS | Aceito; em implementação no Projeto 03 |
| [0002](0002-rabbitmq-fanout-dlq.md) | RabbitMQ com fanout e Dead-Letter Queue | Aceito; implementado no Projeto 03 |
| [0003](0003-postgresql-redis-materialized-views.md) | PostgreSQL e Redis com Materialized Views | Aceito; tabelas dos Alertas e views da Agregação implementadas, leitura das views e cache em implementação |
| [0004](0004-docker-compose-ci.md) | Docker Compose para desenvolvimento e CI | Aceito |
| [0005](0005-api-gateway-kong.md) | API Gateway com Kong em modo DB-less | Aceito; implementado no Projeto 03 (Kong 3.9.5) |
| [0006](0006-idempotencia-notificacoes.md) | Idempotência das notificações em duas camadas | Aceito; camada 1 na Ingestão, camada 2 nos Alertas e na Agregação |
| [0007](0007-topologia-retry-dlq.md) | Topologia de retry e DLQ no RabbitMQ | Aceito; implementado no Projeto 03 |
| [0008](0008-refresh-materialized-views.md) | Atualização das Materialized Views | Aceito; implementado na Agregação |
| [0009](0009-banco-compartilhado-dono-unico.md) | Banco compartilhado com tabelas de dono único | Aceito; implementado em Alertas e Agregação, leitura das views pela Consulta pendente |
| [0010](0010-fonte-dados-grafana.md) | Fonte de dados do Grafana | Proposto; fallback PostgreSQL provisionado |
| [0011](0011-observabilidade-prometheus-grafana.md) | Observabilidade com Prometheus e Grafana | Proposto; containers e provisionamento implementados |

O status de cada linha resume o campo **Status** do próprio ADR. Quando um ADR mudar, atualize também esta tabela.

## Como registrar uma nova decisão

1. Crie o arquivo `NNNN-titulo-curto.md` com o próximo número livre.
2. Siga a mesma estrutura dos ADRs existentes: **Status**, **Contexto e problema**, **Forças**, **Decisão**, **Alternativas consideradas**, **Consequências** (positivas e negativas) e **Relação com a implementação**.
3. Acrescente a linha correspondente na tabela acima.
4. Se a decisão mudar um container ou um fluxo, atualize também os diagramas em [`../c4/`](../c4/).

Uma decisão aceita não é apagada. Se for revista, crie um novo ADR e marque o antigo como **Substituído por NNNN**.
