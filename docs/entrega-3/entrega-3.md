# Entrega 3 — Documentação Final do Projeto (Projeto 03)

## AlertaSUS — Vigilância Epidemiológica Distribuída

**Disciplina:** Engenharia de Sistemas Distribuídos — 2026.2, UFPB  
**Repositório:** [github.com/mateusfonsek/alertasus](https://github.com/mateusfonsek/alertasus)  
**Arquitetura:** Microsserviços orientados a eventos com CQRS  
**Dados:** 100% sintéticos, gerados por um simulador  
**Data da entrega:** 11/12/2026  
**Versão entregue:** tag [`v1.0-projeto-03`](https://github.com/mateusfonsek/alertasus/tree/v1.0-projeto-03)

## Equipe

- Ana Clara Ferreira Epaminondas
- Gleice Heloise de Araujo Silva
- Icaro Oliveira de Andrade Fernandes Velasquez Solis
- João Victor Dias Gonçalves
- Mateus Fonseca Ferreira e Silva

Este documento consolida a entrega do Projeto 03: a arquitetura implementada, onde cada um dos cinco padrões está no código e como é demonstrado, as decisões registradas em ADR, os resultados dos testes T1 a T11, a observabilidade, a segurança, a divisão do trabalho e as limitações conhecidas. Ele segue a estrutura do [`entrega-2.2.md`](../entrega-2/entrega-2.2.md), que continua como registro histórico do Projeto 02.

Os resultados citados aqui vêm das saídas brutas versionadas em [`docs/testes/dados/`](../testes/dados/) e do registro em [`docs/testes/resultados.md`](../testes/resultados.md). Todos os onze testes foram executados; os que não atingiram a meta aparecem como **não aprovados**, com a análise do motivo.

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Arquitetura implementada](#2-arquitetura-implementada)
3. [Serviços e responsabilidades](#3-serviços-e-responsabilidades)
4. [Fluxos de escrita e de leitura](#4-fluxos-de-escrita-e-de-leitura)
5. [Modelo de dados](#5-modelo-de-dados)
6. [Decisões de arquitetura (ADRs)](#6-decisões-de-arquitetura-adrs)
7. [Testes](#7-testes)
8. [Observabilidade](#8-observabilidade)
9. [Segurança](#9-segurança)
10. [Como executar](#10-como-executar)
11. [Integração contínua](#11-integração-contínua)
12. [Divisão do trabalho](#12-divisão-do-trabalho)
13. [Limitações e próximos passos](#13-limitações-e-próximos-passos)
14. [Ferramentas de IA utilizadas](#14-ferramentas-de-ia-utilizadas)

---

## 1. Visão geral

As notificações de agravos (dengue, chikungunya e síndrome gripal) chegam de muitas unidades de saúde e costumam ser consolidadas com atraso, o que retarda a detecção de surtos. O volume dispara justamente durante uma epidemia, quando o sistema mais precisa responder.

O AlertaSUS recebe as notificações em tempo quase real, separa o recebimento do processamento e agrega os casos por município, bairro e semana epidemiológica. Quando uma região atinge o limiar configurado para o agravo, um alerta de surto é registrado.

No Projeto 02 a base era um conjunto de esqueletos FastAPI com `/health`. No Projeto 03, o `docker-compose.yml` passou a subir o sistema completo:

| Grupo | Containers |
|---|---|
| Borda | Kong 3.9.5 (DB-less), única porta de entrada da API (8000) |
| Aplicação | Ingestão, Agregação, Alertas e Consulta (Python 3.12, FastAPI) |
| Infraestrutura | RabbitMQ 3.13, `rabbitmq-topologia` (execução única), PostgreSQL 16, Redis 7 |
| Observabilidade | Prometheus 2.55.1 e Grafana 11.6.11 (porta 3000) |
| Ferramenta (perfil `demo`) | Simulador de unidades de saúde |

O contrato da notificação (API de envio, evento no RabbitMQ e obrigações dos consumidores) está em [`docs/contratos/evento-notificacao.md`](../contratos/evento-notificacao.md) e é a fonte de verdade entre as frentes.

## 2. Arquitetura implementada

### 2.1 Diagrama de containers

Resumo do que o Compose sobe nesta entrega. Os diagramas C4 oficiais (níveis 1 e 2) ficam em [`docs/c4/`](../c4/).


```mermaid
flowchart TB
    sim["Simulador de unidades<br/>[Python, perfil demo]"]
    gestor("Equipe de vigilância<br/>[Pessoa]")

    subgraph alertasus["AlertaSUS"]
        direction TB
        kong["API Gateway<br/>[Kong 3.9.5 DB-less]<br/>JWT, ACL, rate limiting por unidade"]
        ing["Ingestão<br/>[FastAPI]<br/>valida, idempotência, publica"]
        redis[("Redis 7<br/>idempotência e cache")]
        ex{{"RabbitMQ<br/>exchange fanout notificacoes"}}
        qa[("agregacao.notificacoes<br/>+ retry + DLQ")]
        ql[("alertas.notificacoes<br/>+ retry + DLQ")]
        agg["Agregação<br/>[FastAPI]<br/>grava casos, refresh das views"]
        alr["Alertas<br/>[FastAPI]<br/>contagem própria, limiar"]
        pg[("PostgreSQL 16<br/>casos, Materialized Views, alertas")]
        qry["Consulta<br/>[FastAPI]<br/>somente leitura, cache-aside"]
        graf["Grafana 11.6.11"]
        prom[("Prometheus")]
    end

    sim -->|"POST + JWT"| kong
    kong -->|"POST /api/v1/notificacoes"| ing
    ing --> redis
    ing -->|"AMQP, publisher confirms"| ex
    ex --> qa --> agg
    ex --> ql --> alr
    agg -->|"INSERT ... ON CONFLICT<br/>REFRESH CONCURRENTLY"| pg
    alr -->|"inbox + contagem + alerta"| pg
    kong -->|"GET /api/v1/casos*, /api/v1/alertas*"| qry
    qry --> redis
    qry -->|"SELECT"| pg
    gestor --> graf
    graf -->|"Infinity + token painel<br/>(painel Vigilância)"| kong
    graf -.->|"PromQL (painel Técnico)"| prom
    graf -.->|"SQL (fallback, ADR 0010)"| pg
```

### 2.2 Os cinco padrões: onde estão e como são demonstrados

O enunciado exige que os padrões estejam implementados e demonstrados, e não apenas descritos. A tabela abaixo liga cada padrão ao código e à evidência.

| Padrão (área) | Onde está implementado | Como é demonstrado | Evidência |
|---|---|---|---|
| **Queues, Pub/Sub e Messaging Fanout** (escalabilidade) | Exchange `notificacoes` (fanout, durável) e uma fila por consumidor em [`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json), aplicadas pelo `rabbitmq-topologia`. A Ingestão publica com *publisher confirms* e `mandatory` ([`services/ingestion/`](../../services/ingestion/)). Agregação e Alertas consomem filas próprias e o Serviço de Alertas mantém **contagem própria**, sem ler as views da Agregação | T3: com um consumidor parado durante a carga, as mensagens ficam retidas na fila dele e o outro segue processando. Na apresentação: derrubar a Agregação, mostrar que os alertas continuam e conferir zero perda ao religar | T3 **aprovado** para os dois consumidores (12000 aceitas, 12000 gravadas em cada) e com o broker parado por 30 s ([`t3-zero-perda-alertas-atual.txt`](../testes/dados/t3-zero-perda-alertas-atual.txt), [`t3-zero-perda-agregacao.txt`](../testes/dados/t3-zero-perda-agregacao.txt), [`t3-zero-perda-broker.txt`](../testes/dados/t3-zero-perda-broker.txt)) |
| **Materialized View** (desempenho) | [`services/aggregation/app/esquema.sql`](../../services/aggregation/app/esquema.sql): `mv_casos_bairro_semana` e `mv_casos_municipio_semana`, com índice único. [`refresh.py`](../../services/aggregation/app/refresh.py) e [`repositorio.py`](../../services/aggregation/app/repositorio.py): `REFRESH MATERIALIZED VIEW CONCURRENTLY` a cada 3 s (`REFRESH_INTERVALO_S`), sob trava consultiva ([ADR 0008](../adr/0008-refresh-materialized-views.md)) | T2 mede, no histograma `atraso_fim_a_fim_segundos`, o tempo entre o envio pela unidade e o caso aparecer nas views. Na apresentação: cenário `surto` aparecendo no painel | T2 **aprovado**, p95 de 5,74 s ([`t2-atraso-fim-a-fim.txt`](../testes/dados/t2-atraso-fim-a-fim.txt)). A Consulta e o painel Vigilância leem as views |
| **CQRS** (desempenho) | Escrita: Kong → Ingestão → RabbitMQ → Agregação/Alertas. Leitura: Kong → Consulta ([`services/query/`](../../services/query/)), que só executa `SELECT` e nunca escreve. Cada lado tem serviço, imagem e escala próprios | T3: a Ingestão aceitou 100% das notificações com um consumidor fora do ar. T7: leitura sob carga junto com a ingestão. T10: leitura continua com o Redis parado | T3 aprovado; T7 aprovado isolado e não aprovado simultaneamente; T10 aprovado ([`t10-cache-aside-atual.txt`](../testes/dados/t10-cache-aside-atual.txt)) |
| **Retry Pattern e DLQ** (confiabilidade) | Para cada consumidor: fila principal, `<consumidor>.retry` (TTL de 5 s, devolve à principal) e `<consumidor>.dlq` ([ADR 0007](../adr/0007-topologia-retry-dlq.md)). Consumidor com `ack` manual, cabeçalho `x-tentativas`, até 5 tentativas, cópia publicada com confirmação antes do `ack`: [`services/alerts/app/consumidor.py`](../../services/alerts/app/consumidor.py) e [`services/aggregation/app/consumidor.py`](../../services/aggregation/app/consumidor.py) | T5: JSON malformado e município `9999999` vão para a DLQ com `x-motivo`. T11: com o PostgreSQL parado, as mensagens passam pelo retry e são gravadas quando ele volta. Teste manual registrado no ADR 0007: PostgreSQL parado por 18 s, nenhuma mensagem na DLQ | T5 aprovado para Alertas e Agregação; T11 aprovado ([`t5-t9-integracao.txt`](../testes/dados/t5-t9-integracao.txt), [`t4-t5-agregacao-integracao.txt`](../testes/dados/t4-t5-agregacao-integracao.txt), [`t11-retry-transitorio.txt`](../testes/dados/t11-retry-transitorio.txt)) |
| **API Gateway** (segurança) | Kong DB-less, configuração gerada por [`scripts/gerar_tokens.py`](../../scripts/gerar_tokens.py): um *consumer* JWT por unidade (`unidade-001` … `unidade-050`) e um `painel`; plugins `jwt` (só cabeçalho, `exp` verificado), `acl` (unidades só notificam; painel só consulta), `rate-limiting` por consumer (20 req/s por unidade, 200 req/s para o painel) e `prometheus` ([ADR 0005](../adr/0005-api-gateway-kong.md)) | T8: sem token, token inválido, expirado ou de outro segredo → `401`; painel tentando notificar → `403`; cabeçalho `X-Consumer-Username` falsificado é sobrescrito. T6: unidade abusiva recebe `429` e as demais mantêm o p95. Na apresentação: `401`, `403` e `429` pelo Gateway | T8 e T6 **aprovados**: [`t8-autenticacao.txt`](../testes/dados/t8-autenticacao.txt), [`t6-isolamento.txt`](../testes/dados/t6-isolamento.txt), [`t6-linha-de-base.txt`](../testes/dados/t6-linha-de-base.txt), [`t6-kong-metrics-429.txt`](../testes/dados/t6-kong-metrics-429.txt) |

### 2.3 Padrões complementares

| Padrão | Onde está | Para quê |
|---|---|---|
| Cache-aside | Consulta ↔ Redis (TTL de 5 s, `CACHE_TTL_S`) ↔ PostgreSQL; cabeçalho `X-Cache: HIT\|MISS` | Aliviar o banco em leituras repetidas do painel; com o Redis fora do ar a Consulta lê direto do PostgreSQL e conta o erro em `alertasus_consulta_cache_total{resultado="erro"}` |
| Idempotência em duas camadas ([ADR 0006](../adr/0006-idempotencia-notificacoes.md)) | Camada 1: Redis na Ingestão (`SET NX` com estados `pendente`/`publicada`). Camada 2: chave primária `notificacao_id` em `casos` (Agregação) e `alertas_processadas` (Alertas), com `INSERT … ON CONFLICT DO NOTHING` | Reenvio da unidade e redelivery do broker (*at-least-once*) não duplicam casos |
| Inbox do consumidor | `alertas_processadas` no Serviço de Alertas, na mesma transação que a contagem e o alerta | Alerta único por região e semana mesmo com reentregas |

## 3. Serviços e responsabilidades

| Container | Tecnologia | Responsabilidade | Escreve em | Métricas próprias | Porta no host |
|---|---|---|---|---|---|
| Kong | Kong 3.9.5, DB-less | Autenticação JWT, ACL, rate limiting por consumer, roteamento sem reescrever o caminho, injeção de `X-Consumer-Username` | — | `kong_http_requests_total{consumer,code}` e latências (`kong:8100`, rede interna) | 8000 |
| Ingestão | Python 3.12, FastAPI | Valida a notificação contra o contrato, calcula a semana epidemiológica, aplica a idempotência no Redis e publica o evento com confirmação. Responde `202`, `200` (duplicada), `409`, `422` ou `503` | Redis (chaves de idempotência) | `alertasus_notificacoes_recebidas_total{resultado}`, `alertasus_publicacao_duracao_segundos`, `alertasus_idempotencia_indisponivel_total`, `http_request_duration_seconds` | interna |
| Agregação | Python 3.12, FastAPI, aio-pika, psycopg 3 | Consome `agregacao.notificacoes`, valida o domínio (município na tabela `municipios`), grava em `casos` de forma idempotente, faz o refresh periódico das views e mede o atraso fim a fim | `municipios` (seed), `casos`, `mv_casos_*` | `alertasus_eventos_processados_total{resultado}`, `alertasus_eventos_dlq_total{motivo}`, `alertasus_processamento_duracao_segundos`, `atraso_fim_a_fim_segundos`, `alertasus_refresh_views_duracao_segundos`, `alertasus_refresh_views_total{resultado}`, `alertasus_refresh_views_ultimo_sucesso_timestamp` | interna |
| Alertas | Python 3.12, FastAPI, aio-pika, psycopg 3 | Consome `alertas.notificacoes`; em uma transação grava a inbox, incrementa a contagem própria e, ao atingir o limiar do agravo (`LIMIARES`, padrão `{"dengue":50,"chikungunya":30,"sindrome_gripal":80}`), registra um alerta único | `alertas_processadas`, `alertas_contagem`, `alertas` | `alertasus_eventos_processados_total{resultado}`, `alertasus_eventos_dlq_total{motivo}`, `alertasus_alertas_disparados_total{agravo}`, `alertasus_processamento_duracao_segundos` | interna |
| Consulta | Python 3.12, FastAPI, redis-py, psycopg 3 | `GET /api/v1/casos/semanal`, `GET /api/v1/casos/ranking` e `GET /api/v1/alertas`, com cache-aside e degradação sem Redis. Somente leitura | Redis (respostas em cache) | `alertasus_consulta_cache_total{resultado}`, `http_request_duration_seconds` | interna |
| RabbitMQ | 3.13-management | Exchange fanout, filas principais, retry e DLQ; volume `rabbitmq_data` e hostname fixo | — | plugin `rabbitmq_prometheus` (`rabbitmq:15692`) | 15672 (interface) |
| `rabbitmq-topologia` | 3.13-management | Importa a topologia pela API de gerenciamento e termina; os serviços que usam o broker dependem dele com `service_completed_successfully` | — | — | — |
| PostgreSQL | 16-alpine | Fonte de verdade: casos, views e alertas; volume `pg_data` | — | — | interna |
| Redis | 7-alpine | Idempotência da Ingestão e cache da Consulta | — | — | interna |
| Prometheus | v2.55.1 | Coleta a cada 15 s: 4 serviços, RabbitMQ e Kong | — | — | interna |
| Grafana | 11.6.11 | Painéis "Vigilância" e "Técnico", provisionados por arquivo | — | — | 3000 |
| Simulador | Python | Cenários `normal`, `surto`, `duplicadas`, `invalidas` e `unidade-abusiva`, pelo Gateway com os tokens gerados | — | — | — |

Todos os serviços de aplicação expõem `GET /health` (liveness), `GET /ready` (dependências; usado no healthcheck do Compose) e `GET /metrics`, escrevem logs em JSON com o `notificacao_id` e são configurados só por variáveis de ambiente.

## 4. Fluxos de escrita e de leitura

### 4.1 Escrita (notificação → views e alertas)

1. A unidade (ou o simulador) envia `POST /api/v1/notificacoes` com o JWT ao **Kong**.
2. O Kong valida o token e o grupo (`acl`), aplica o limite da unidade (`429` no excesso) e encaminha à **Ingestão** com o cabeçalho `X-Consumer-Username`, que sobrescreve qualquer valor enviado pelo cliente.
3. A Ingestão valida o corpo, reserva o `notificacao_id` no Redis, publica o evento na exchange `notificacoes` com *publisher confirms* e responde `202`. Sem fila ligada à exchange ou com o broker fora do ar, responde `503` para a unidade reenviar, em vez de perder a notificação.
4. A exchange fanout entrega uma cópia em `agregacao.notificacoes` e outra em `alertas.notificacoes`. Os dois consumidores trabalham de forma independente.
5. A **Agregação** grava o caso em `casos` com `ON CONFLICT (notificacao_id) DO NOTHING`. A cada 3 s, uma tarefa faz `REFRESH MATERIALIZED VIEW CONCURRENTLY` das duas views, marca `visivel_em` nos casos que passaram a aparecer e registra `visivel_em − enviado_em` no histograma `atraso_fim_a_fim_segundos`.
6. O **Serviço de Alertas**, em uma transação, grava a inbox, incrementa `alertas_contagem` e insere em `alertas` quando o total atinge o limiar.

### 4.2 Falhas no consumo (retry e DLQ)

- **Falha definitiva** (JSON malformado, evento fora do contrato, município fora da tabela de referência): direto para a DLQ na primeira entrega, com `x-motivo`, `x-erro`, `x-fila-origem` e `x-tentativas`.
- **Falha transitória** (banco fora do ar, timeout): cópia publicada em `<consumidor>.retry` com `x-tentativas` incrementado; após 5 s o broker devolve a mensagem à fila principal. Na quinta tentativa, a cópia vai para a DLQ com o motivo `tentativas_esgotadas`. A janela tolerada é de cerca de 40 s de banco fora do ar ([ADR 0007](../adr/0007-topologia-retry-dlq.md)).
- **Refresh das views:** uma falha no refresh não derruba o serviço; o ciclo seguinte tenta de novo e conta o erro em `alertasus_refresh_views_total{resultado="erro"}`.

### 4.3 Leitura (painel)

1. O cliente (por exemplo, o painel Vigilância do Grafana, pelo plugin Infinity, conforme o [ADR 0010](../adr/0010-fonte-dados-grafana.md)) chama `GET /api/v1/casos/*` ou `GET /api/v1/alertas` no **Kong** com o token do consumer `painel`.
2. A **Consulta** procura a resposta no **Redis** pela chave derivada dos parâmetros. Em `HIT`, responde do cache; em `MISS`, lê o PostgreSQL e grava o resultado com TTL de 5 s.
3. Com o Redis fora do ar, a Consulta lê direto do PostgreSQL e continua respondendo `200`.

O refresh de 3 s somado ao TTL de 5 s limita a defasagem do painel a cerca de 8 s, abaixo da meta de 10 s do T2 ([ADR 0008](../adr/0008-refresh-materialized-views.md)).

## 5. Modelo de dados

Um único PostgreSQL com **tabelas de dono único**: cada serviço cria e escreve só nas próprias tabelas, e a Consulta e o Grafana apenas leem ([ADR 0009](../adr/0009-banco-compartilhado-dono-unico.md)). Cada serviço aplica o próprio `esquema.sql` na partida, de forma idempotente (a Agregação sob trava consultiva, para várias réplicas não criarem o esquema ao mesmo tempo).

| Objeto | Dono (único que escreve) | Conteúdo |
|---|---|---|
| `municipios` | Agregação (seed) | Códigos IBGE da seção 4 do contrato (8 municípios da Paraíba) |
| `casos` | Agregação | Uma linha por notificação; PK `notificacao_id`; `enviado_em`, `recebido_em`, `processado_em` e `visivel_em` (usado no T2) |
| `mv_casos_bairro_semana` | Agregação (refresh) | `agravo, municipio_ibge, bairro, semana, total`; índice único exigido pelo `CONCURRENTLY` |
| `mv_casos_municipio_semana` | Agregação (refresh) | `agravo, municipio_ibge, semana, total`; índice único |
| `alertas_processadas` | Alertas | Inbox do consumidor; PK `notificacao_id` |
| `alertas_contagem` | Alertas | Contagem própria por `agravo, municipio_ibge, bairro, semana` |
| `alertas` | Alertas | Alerta disparado; único por `agravo, municipio_ibge, bairro, semana` |

## 6. Decisões de arquitetura (ADRs)

Cada decisão está em um arquivo próprio em [`docs/adr/`](../adr/), com contexto, forças, decisão, alternativas, consequências e relação com a implementação. A tabela consolidada de ganho, custo e "quando mudaríamos" está em [`docs/trade-offs.md`](../trade-offs.md).

| ADR | Decisão | Responsável | Status |
|---|---|---|---|
| [0001](../adr/0001-microsservicos-cqrs.md) | Microsserviços com CQRS | Equipe (Projeto 02); status atualizado por Mateus | Aceito; implementado |
| [0002](../adr/0002-rabbitmq-fanout-dlq.md) | RabbitMQ com fanout e Dead-Letter Queue | Equipe (Projeto 02); status atualizado por Mateus | Aceito; implementado |
| [0003](../adr/0003-postgresql-redis-materialized-views.md) | PostgreSQL e Redis com Materialized Views | Equipe (Projeto 02); status atualizado por Mateus | Aceito; implementado |
| [0004](../adr/0004-docker-compose-ci.md) | Docker Compose para desenvolvimento e CI | Equipe (Projeto 02) | Aceito; implementado (Compose e CI) |
| [0005](../adr/0005-api-gateway-kong.md) | API Gateway com Kong em modo DB-less | Ana Clara; implementação por Icaro | Aceito; implementado (Kong 3.9.5) |
| [0006](../adr/0006-idempotencia-notificacoes.md) | Idempotência das notificações em duas camadas | Ana Clara | Aceito; Ingestão, Alertas e Agregação |
| [0007](../adr/0007-topologia-retry-dlq.md) | Topologia de retry e DLQ no RabbitMQ | Mateus | Aceito; implementado |
| [0008](../adr/0008-refresh-materialized-views.md) | Atualização das Materialized Views (refresh concorrente periódico) | João Victor | Aceito; implementado na Agregação |
| [0009](../adr/0009-banco-compartilhado-dono-unico.md) | Banco compartilhado com tabelas de dono único | João Victor | Aceito; implementado em Alertas, Agregação e Consulta |
| [0010](../adr/0010-fonte-dados-grafana.md) | Fonte de dados do Grafana | Gleice | Aceito; vigilância pelo Kong/Consulta |
| [0011](../adr/0011-observabilidade-prometheus-grafana.md) | Observabilidade com Prometheus e Grafana | Gleice | Aceito; implementado |


## 7. Testes

### 7.1 Tipos de teste

| Tipo | Ferramenta | Onde roda | Situação |
|---|---|---|---|
| Unitário | pytest, com implementações falsas das dependências | CI, um job por componente | Ingestão (59, incluindo 2 pulados), Alertas (43), Consulta (21), simulador (25), Agregação (47) e gerador de tokens (20) |
| Integração | pytest + httpx + pika + psycopg | CI (modos direto e Gateway) e local | T4, T5, T8 e T9 |
| Carga | k6 0.54.0 em container, na rede do Compose | Local (T1, T6, T7, T10) e GitHub Actions (T2, no workflow `testes-agregacao.yml`) | T1, T2, T6, T7, T10 |
| Resiliência | scripts Python em `tests/resilience/` | T3 local; T11 no GitHub Actions (`testes-agregacao.yml`) | T3 e T11 executados; resultados registrados |

Os comandos de cada teste estão em [`tests/README.md`](../../tests/README.md). O plano está em [`docs/testes/plano.md`](../testes/plano.md) e o registro dos resultados em [`docs/testes/resultados.md`](../testes/resultados.md).

### 7.2 Matriz T1–T11: meta × situação

| # | Critério | Meta | Responsável | Situação | Resultado e evidência |
|---|---|---|---|---|---|
| T1 | Vazão de ingestão | ≥ 500 notif/s com p95 < 200 ms | Ana Clara | **Não aprovado** | Na repetição isolada após drenar as filas: 56.924 aceitas/120 s (474,37/s), p95 868,08 ms e 99,765% checks; 134 timeouts de confirmação RabbitMQ na janela. A tentativa anterior havia chegado a 497,43 req/s e p95 165,92 ms, também abaixo da vazão mínima ([`t1-isolado-apos-drenagem.txt`](../testes/dados/t1-isolado-apos-drenagem.txt), [`t1-ingestao-4-workers-sem-access-log.txt`](../testes/dados/t1-ingestao-4-workers-sem-access-log.txt)) |
| T2 | Atraso fim a fim | p95 ≤ 10 s | João Victor | **Aprovado** | Durante a carga do T1 (k6, patamar de 500/s), 120018 casos: p50 2,80 s, **p95 5,74 s**, p99 8,21 s, 100% ≤ 10 s no histograma `atraso_fim_a_fim_segundos`; no SQL, p95 5,60 s e máximo 9,85 s. GitHub Actions, 4 vCPU ([`t2-atraso-fim-a-fim.txt`](../testes/dados/t2-atraso-fim-a-fim.txt)) |
| T3 | Zero perda | Contagem gravada = total aceito | Mateus | **Aprovado — Alertas e Agregação** | Alertas: 12000 aceitas, 4979 retidas no pico, 12000 gravadas em `alertas_processadas`, 0 perdidas. Agregação: 12000 aceitas, 5466 retidas no pico, 12000 gravadas em `casos`, 0 perdidas ([`t3-zero-perda-alertas-atual.txt`](../testes/dados/t3-zero-perda-alertas-atual.txt), [`t3-zero-perda-agregacao.txt`](../testes/dados/t3-zero-perda-agregacao.txt)) |
| T4 | Idempotência | Reenvio não duplica | Ana Clara | **Aprovado** | Broker: `test_t4_reenvio_nao_gera_novo_evento` ([`t5-t9-integracao.txt`](../testes/dados/t5-t9-integracao.txt)). Banco: `test_t4_caso_contado_uma_unica_vez_no_banco` passou nos modos direto e Gateway com a Agregação no ar, e o CI agora reprova se ele for pulado ([`t4-t5-agregacao-integracao.txt`](../testes/dados/t4-t5-agregacao-integracao.txt)) |
| T5 | Inválidas na DLQ | 100% na DLQ | Mateus | **Aprovado** | JSON malformado, evento fora do contrato e município `9999999` terminaram em `alertas.dlq` ([`t5-t9-integracao.txt`](../testes/dados/t5-t9-integracao.txt)) e em `agregacao.dlq` com o `x-motivo` certo, nos modos direto e Gateway ([`t4-t5-agregacao-integracao.txt`](../testes/dados/t4-t5-agregacao-integracao.txt)) |
| T6 | Isolamento por unidade | Abusiva recebe 429; demais mantêm p95 | Icaro | **Aprovado** | 60 s pelo Kong (Intel i5-10300H, 05/12): abusiva a 200 req/s recebeu 10794 × `429` e 1207 × `202` (~20/s, o limite); normais (245/s) com 0% de `429` e 100% de `202`. p95 das normais: 6,46 ms sem a abusiva e 16,79 ms com ela, ambos bem abaixo de 200 ms ([`t6-linha-de-base.txt`](../testes/dados/t6-linha-de-base.txt), [`t6-isolamento.txt`](../testes/dados/t6-isolamento.txt), [`t6-kong-metrics-429.txt`](../testes/dados/t6-kong-metrics-429.txt)) |
| T7 | Leitura do painel | 100 req/s e p95 < 100 ms | Gleice | **Aprovado isoladamente; não aprovado com T1** | Via Kong isolado após a carga conjunta: 5989 requisições/60 s, 99,81 req/s, p95 8,45 ms, 100% checks e 12 descartadas. Na nova execução simultânea com T1: 65,02 req/s reportados, p95 9,28 s, 37 falhas e 1498 descartadas; não atingiu a meta ([`t7-isolado-apos-concorrencia.txt`](../testes/dados/t7-isolado-apos-concorrencia.txt), [`t1-t7-concorrente-otimizado-t7.txt`](../testes/dados/t1-t7-concorrente-otimizado-t7.txt)) |
| T8 | Autenticação | Sem token ou token inválido → 401 | Icaro | **Aprovado** | 9 casos pelo Gateway: sem `Authorization`, JWT na query string, Bearer malformado, outro segredo, expirado e consumer inexistente → `401`; token de unidade → aceito; token do painel → `403`; cabeçalho de consumer falsificado sobrescrito ([`t8-autenticacao.txt`](../testes/dados/t8-autenticacao.txt), repetido em [`t5-t9-integracao.txt`](../testes/dados/t5-t9-integracao.txt)) |
| T9 | Alerta de surto | Alerta único ao atingir o limiar | Mateus | **Aprovado** | Integração: alerta único no limiar e nenhum abaixo dele. Simulador, cenário `surto` pelo Gateway (600 envios): 1 alerta (dengue, Mangabeira, 2026-49, total 50 = limiar), embora a região tenha chegado a 291 casos ([`t9-surto-simulador.txt`](../testes/dados/t9-surto-simulador.txt)) |
| T10 | Cache-aside | 2ª chamada `HIT`; sem Redis ainda `200` | Gleice | **Aprovado** | 10 s: 4217 iterações, 12651/12651 checks, p95 de 1,54 ms e zero falhas HTTP. Com Redis parado, a consulta respondeu `200` com `X-Cache: MISS` pelo PostgreSQL ([`t10-cache-aside-atual.txt`](../testes/dados/t10-cache-aside-atual.txt), [`t10-fallback-redis-atual.txt`](../testes/dados/t10-fallback-redis-atual.txt), [`resultados.md`](../testes/resultados.md)) |
| T11 | Retry transitório | Processada após o PostgreSQL voltar, sem ir à DLQ | João Victor | **Aprovado** | PostgreSQL parado ~10 s durante o envio de 300 notificações: 300 aceitas e 300 gravadas em `casos`, 100 passagens pela fila de retry, `agregacao.dlq` 0 → 0. Os Alertas, no mesmo banco, também gravaram as 300 sem DLQ ([`t11-retry-transitorio.txt`](../testes/dados/t11-retry-transitorio.txt)) |

Resumo: dos onze critérios, **T2, T4, T5, T6, T8, T9, T10 e T11 estão aprovados** e **T3 está aprovado para os Alertas e para a Agregação**. **T7 está aprovado isoladamente pelo Gateway, mas não em carga conjunta com T1**. **T1 não atingiu a meta**, mesmo sem T7: a última execução aceitou 474,37 notificações/s no patamar e teve p95 de 868,08 ms.

### 7.3 Ambiente das medições

As medições rodaram em máquinas diferentes, sempre com o gerador de carga na mesma máquina do ambiente: Apple M5 com Docker de 10 CPUs e 7936 MiB (T3, T5, T9), Intel i5-10300H com 15 GiB (T6, T8), Linux Mint 22.3 (T7, T10), AMD Ryzen 7 5700U com Linux (T1) e GitHub Actions com 4 vCPU (T2, T11). Os números não devem ser comparados entre máquinas. As saídas brutas registram, em geral, o comando e a data; nem todas trazem o commit ou a máquina.

## 8. Observabilidade

- **Prometheus** ([`infra/prometheus/prometheus.yml`](../../infra/prometheus/prometheus.yml)) coleta a cada 15 s: `ingestion:8000`, `aggregation:8000`, `alerts:8000`, `query:8000`, `rabbitmq:15692` e `kong:8100` ([ADR 0011](../adr/0011-observabilidade-prometheus-grafana.md)).
- **Grafana** ([`infra/grafana/provisioning/`](../../infra/grafana/provisioning/)), com datasources e painéis provisionados por arquivo:
  - **Técnico** (Prometheus): vazão da Ingestão, p95 HTTP por rota, mensagens por fila, mensagens nas DLQs, eventos enviados às DLQs por motivo, cache da Consulta, respostas `429` no Kong e p95 do atraso fim a fim;
  - **Vigilância** (Infinity → Kong → Consulta; PostgreSQL provisionado como fallback): casos por semana, ranking de bairros e alertas disparados.
- **Logs** em JSON em todos os serviços, com o `notificacao_id`, o que permite seguir um evento da Ingestão até a Agregação e os Alertas.
- **Prontidão:** `/ready` de cada serviço verifica as dependências; o da Agregação também informa o momento do último refresh bem-sucedido.

As capturas dos painéis Técnico e Vigilância validados estão versionadas em
[`docs/testes/dados/`](../testes/dados/). Elas registram a configuração e os
dados exibidos durante a validação, não uma execução de surto.

## 9. Segurança

| Controle | Implementação |
|---|---|
| Ponto único de entrada | Só o Kong (8000), o Grafana (3000) e a interface do RabbitMQ (15672) são publicados no host; serviços, AMQP, PostgreSQL, Redis e métricas ficam na rede interna. O `docker-compose.dev.yml` re-publica portas internas apenas em `127.0.0.1`, para depuração |
| Autenticação | JWT HS256 por unidade, aceito só no cabeçalho `Authorization` (não na URL nem em cookie), com `exp` verificado; validade de 30 dias |
| Autorização | Plugin `acl`: unidades só acessam `POST /api/v1/notificacoes`; o consumer `painel` só acessa as rotas de consulta |
| Identidade confiável | A Ingestão identifica a unidade pelo `X-Consumer-Username` injetado pelo Kong, nunca pelo corpo; um valor falsificado pelo cliente é sobrescrito (T8) |
| Isolamento por unidade | `rate-limiting` contado por consumer: 20 req/s por unidade e 200 req/s para o painel (T6) |
| Segredos | `.env` fora do Git, a partir do `.env.example`; segredos de cada unidade derivados de `JWT_SEGREDO_MESTRE`; `gateway/kong.yml` e `gateway/tokens.json` gerados e não versionados; o gerador recusa o segredo de exemplo; a topologia do RabbitMQ é aplicada sem versionar senha (ADR 0007) |
| Cadeia de suprimentos | Job de CI com `pip-audit`, Trivy (imagens do Kong e da Ingestão) e SBOM SPDX da Ingestão; actions fixadas por hash de commit |
| Dados | 100% sintéticos; nenhum dado identificável de paciente |

## 10. Como executar

As instruções completas estão na seção [**Como executar** do README](../../README.md#como-executar). Em resumo:

```bash
cp .env.example .env                       # troque os valores troque-...
python3 scripts/gerar_tokens.py            # gera gateway/kong.yml e gateway/tokens.json
docker compose up -d --build --wait        # sobe todo o ambiente
docker compose --profile demo run --rm simulator --tokens /gateway/tokens.json --cenario surto --taxa 20 --duracao 120
```

- API: `http://localhost:8000` (sempre com `Authorization: Bearer <token>`);
- Grafana: `http://localhost:3000`;
- RabbitMQ: `http://localhost:15672`;
- testes de integração, carga e resiliência: [`tests/README.md`](../../tests/README.md).

Para zerar o banco: `docker compose down -v`.

## 11. Integração contínua

O workflow [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) tem quatro jobs:

1. **Lint e testes** em matriz: `services/ingestion`, `services/aggregation`, `services/alerts`, `services/query`, `simulator` e `scripts`, com `ruff check .` e `pytest -q`;
2. **Validação do Compose** com `docker compose config -q`;
3. **Integração**: cria um `.env` com segredos aleatórios, gera os tokens, sobe o ambiente e roda `tests/integration` nos modos direto e Gateway, falhando se testes obrigatórios forem pulados;
4. **Segurança** (informativo): `pip-audit`, Trivy e SBOM.

Um segundo workflow, [`.github/workflows/testes-agregacao.yml`](../../.github/workflows/testes-agregacao.yml), sobe o Compose e executa o T2 e o T11. Ele roda em PRs que alteram a Agregação, a Consulta ou os testes de resiliência, e também sob demanda.

## 12. Divisão do trabalho

Cada integrante foi dono de uma fatia vertical, com código, testes, ADR, documentação e um bloco da apresentação.

| Integrante | Frente | Código | Testes | ADRs | Documentação | Na apresentação |
|---|---|---|---|---|---|---|
| Ana Clara | 1. Contrato, Ingestão e simulador | Contrato da notificação, Serviço de Ingestão, simulador com 5 cenários | T1, T4 | 0005, 0006 | Contrato, C4 final | Contexto, arquitetura e porta de entrada |
| Mateus | 2. Mensageria, confiabilidade e Alertas | Topologia do RabbitMQ e `rabbitmq-topologia`, Serviço de Alertas, ajuste do job de integração | T3, T5, T9 | 0007; status de 0001–0004 e 0006 | `trade-offs.md`, READMEs dos Alertas e da topologia | Fanout, retry, DLQ e alertas |
| João Victor | 3. Dados e Agregação | Esquema de dados, Serviço de Agregação (consumidor com retry/DLQ, refresh das views, métrica de atraso fim a fim) | T2, T11 | 0008, 0009 | Este documento, consolidação da seção de IA | Dados, Materialized Views e CQRS |
| Gleice | 4. Consulta e observabilidade | Serviço de Consulta com cache-aside, Prometheus, Grafana | T7, T10 | 0010, 0011 | `docs/testes/` | Leitura, observabilidade, resultados e lições |
| Icaro | 5. Gateway, segurança e CI | Kong no Compose, `scripts/gerar_tokens.py`, `.env.example`, `docker-compose.dev.yml`, jobs de integração e segurança | T6, T8 | Relação do 0005 com a implementação | Seção "Como executar" do README | Gateway, segurança e CI |

O histórico de commits de cada integrante está no repositório.

## 13. Limitações e próximos passos

### 13.1 Diferenças em relação ao plano e ajustes feitos

Verificados no código na data desta versão:

1. **A Consulta lê as Materialized Views.** Na primeira versão, ela lia a tabela `casos`. Agora `casos_semanais` e `ranking`, em [`services/query/app/repositorio.py`](../../services/query/app/repositorio.py), leem `mv_casos_bairro_semana`, e a tabela `casos` fica só para o lado de escrita.
2. **O painel "Vigilância" usa Infinity pelo Kong.** Os painéis consultam `GET /api/v1/casos/semanal`, `GET /api/v1/casos/ranking` e `GET /api/v1/alertas` com o consumer `painel`; a integração foi validada pela API do Grafana e visualmente no navegador. O datasource PostgreSQL permanece provisionado como diagnóstico/fallback, não como fonte principal do painel. O ADR 0010 registra a decisão.
3. **O painel de DLQs distingue Agregação e Alertas.** A consulta PromQL agrupa por `job` e `motivo`, pois os dois serviços exportam `alertasus_eventos_dlq_total`.
4. **Esquema SQL na partida de cada serviço, e não em `infra/postgres/init/`.** O plano previa scripts montados em `docker-entrypoint-initdb.d`; a implementação aplica o `esquema.sql` de cada serviço na partida, de forma idempotente. Isso mantém o dono de cada tabela junto do código que a usa (ADR 0009), mas significa que a tabela `casos` só existe depois de a Agregação subir uma vez.
5. **A Ingestão roda com quatro processos Uvicorn**, sem access log por requisição, e usa diretório multiprocesso do `prometheus-client`, permitindo somar as métricas dos workers. As duas últimas execuções T1 não atingiram a meta. Na repetição isolada, 56.924 notificações foram aceitas em 120 s (474,37/s), p95 868,08 ms; houve 134 timeouts de confirmação RabbitMQ e aumento de filas. Não se deve remover publisher confirms nem aumentar o timeout como substituto para reduzir a latência.
6. **O job de integração do CI sobe a Consulta** nos modos direto e pelo Gateway e adiciona testes HTTP de integração.
7. **Credenciais do Grafana:** Compose agora exige `GRAFANA_ADMIN_USER` e `GRAFANA_ADMIN_PASSWORD` do `.env`; a porta é limitada a `127.0.0.1`.

### 13.2 Limitações de projeto (aceitas e registradas)

- **Ambiente de um nó só:** RabbitMQ com filas clássicas, um PostgreSQL e um Redis, sem réplica. A perda do disco do broker perde mensagens; em produção seriam um cluster de 3 nós com filas quorum (ver `trade-offs.md`).
- **Banco compartilhado:** uma queda do PostgreSQL afeta Agregação, Alertas e Consulta ao mesmo tempo, ainda que cada um só escreva nas próprias tabelas (ADR 0009).
- **Consistência eventual:** o painel fica alguns segundos atrás da escrita (refresh de 3 s + TTL de 5 s), e a contagem dos Alertas pode divergir da contagem das views por alguns segundos.
- **Retry com espera fixa:** 5 s × 5 tentativas toleram cerca de 40 s de banco fora do ar; uma queda maior manda mensagens válidas para a DLQ, que é reprocessada manualmente.
- **Refresh completo das views:** `REFRESH … CONCURRENTLY` recalcula a view inteira; com muito mais volume, a agregação incremental seria necessária (ADR 0008).
- **Código do consumidor duplicado** entre Agregação e Alertas (cerca de 230 linhas), por decisão registrada em `trade-offs.md`.
- **Medições em máquina única**, com o k6 disputando CPU com o ambiente; o T3 foi feito em modo direto, sem o Gateway.
- **Vulnerabilidades apontadas pelo job de segurança** nas dependências dos serviços (Starlette 0.41.3) e na imagem base da Ingestão, ainda não corrigidas.

### 13.3 Próximos passos

1. Isolar e corrigir a latência de confirmação RabbitMQ sob carga; a última execução T1 isolada registrou 134 timeouts, 474,37 notificações aceitas/s e p95 de 868,08 ms. Reexecutar T1 e T7 simultâneos somente após reduzir a latência e confirmar a drenagem das filas.
2. Capturar os painéis do Grafana durante um surto: as capturas versionadas registram a validação visual, não a execução de um surto.
3. Corrigir as vulnerabilidades apontadas pelo job de segurança (Starlette 0.41.3 e imagem base da Ingestão).
4. Fora do escopo desta entrega: backoff exponencial com várias filas de retry, réplicas do broker e do banco, rate limiting com política `redis` para o Kong replicado e reprocessamento assistido da DLQ.

## 14. Ferramentas de IA utilizadas

Declaração de uso de IA do Projeto 03, copiada da seção [**Ferramentas de IA utilizadas** do README](../../README.md#ferramentas-de-ia-utilizadas), onde também estão as declarações dos Projetos 01 e 02. Cada integrante registrou o uso de IA na própria frente, com as quatro informações exigidas pelo enunciado: ferramentas, onde atuaram, como foram orientadas e avaliação honesta. A consolidação foi feita por João Victor.

### 14.1 Frente 1 — Ana Clara: contrato, Ingestão e simulador

- **Ferramentas:** Claude Code (Anthropic), com o modelo Claude Opus 5.5, na extensão do VS Code, numa única sessão de agente, sem subagentes, usada pela Ana Clara.
- **Onde atuou:**
  - **planejamento:**
    - a primeira versão do plano da equipe para o Projeto 03, com o escopo, as decisões em aberto e a divisão do trabalho entre as cinco frentes;
    - a revisão desse plano, para mostrar o que já estava pronto e deixar claras as atribuições de cada integrante;
    - a análise das partes de que as outras dependiam, que levou a Frente 1 a começar antes pelo contrato do evento;
  - **pesquisa:** a comparação entre Kong e Traefik para o API Gateway;
  - **geração de código:**
    - o contrato da notificação (`docs/contratos/`): os modelos Pydantic, os esquemas JSON gerados a partir deles e o cálculo da semana epidemiológica;
    - o Serviço de Ingestão (`services/ingestion`): validação, idempotência no Redis, publicação com confirmação do broker, `/ready`, `/metrics` e logs em JSON;
    - o simulador de unidades de saúde (`simulator/`), com os 5 cenários;
    - no Compose, a ligação da Ingestão ao Redis e o simulador no perfil `demo`; no CI, o simulador na matriz de lint e testes;
  - **testes:**
    - os testes unitários da Ingestão (57) e do simulador (25);
    - o teste de integração T4;
    - o script k6 do T1;
  - **execução e diagnóstico:** subida do ambiente no Docker, execução dos testes de integração e dos cenários do simulador, e uma prévia do T1;
  - **redação:**
    - os ADRs 0005 (Kong) e 0006 (idempotência) e o documento do contrato;
    - os READMEs da Ingestão, do simulador e dos testes;
    - as atualizações do C4 nível 2 e do `stack.md`, e a correção dos links da entrega 2.
- **Como foi orientada:**
  - **contexto:** a Ana Clara deu ao agente o enunciado do projeto, com os trechos de entregáveis, formato da apresentação e critérios de avaliação destacados, e o repositório com a entrega 2 já na `main`;
  - **instruções:**
    - escrever um plano do Projeto 03 que dividisse o trabalho de forma igualitária entre os cinco integrantes;
    - fazer toda a parte da Frente 1 numa branch própria (`feature/p3-contrato-evento`);
    - rodar os testes no Docker antes de considerar o trabalho pronto;
  - **decisões da integrante:** a Ana Clara aceitou a recomendação do Kong, separou ela mesma os ADRs em arquivos e retirou o template de PR com o campo de uso de IA, trocando-o pela declaração consolidada neste README.
- **Avaliação honesta:**
  - **O que funcionou:**
    - o contrato ficou pronto antes das outras frentes e serviu de base para os Alertas e a Agregação; um teste falha se o código e os esquemas JSON divergirem;
    - os testes unitários passaram, e os 4 testes de integração passaram contra RabbitMQ e Redis reais;
    - com uma fila temporária ligada à exchange, os cenários do simulador receberam as respostas esperadas (`200` nos reenvios, `422` nas inválidas), e o número de eventos publicados bateu com o de aceitos (130 de 130 e 120 de 120).
  - **O que precisou ser corrigido:**
    - **RabbitMQ que não subia:** o primeiro `docker compose up` falhou com `eacces`. O healthcheck rodava como `root` e criava o `.erlang.cookie` com o dono errado. O defeito era anterior à Frente 1 e afetava toda a equipe; o healthcheck passou a rodar como o usuário `rabbitmq`.
    - **reenvio antes do original:** como o simulador envia em paralelo, um reenvio podia chegar à Ingestão antes do original, e o relatório trocava os dois. O reenvio passou a sair só depois que a tentativa anterior termina, como numa unidade real. Um teste novo falha na versão antiga e passa na corrigida.
    - **teste dependente de `docs/`:** um teste da Ingestão procurava `docs/contratos`, que não vai para a imagem, e quebrava dentro do contêiner. Passou a ser pulado nesse caso.
    - **saída inventada:** a primeira versão do README do simulador trazia um exemplo de saída com latências inventadas pelo agente. O próprio agente apontou o problema e trocou o exemplo por uma execução real do cenário `duplicadas`.
    - **links quebrados:** a mudança do `entrega-2.2.md` para `docs/entrega-2/` quebrou os links do README e 9 links internos do documento; todos foram corrigidos.
  - **O que foi descartado:**
    - o Traefik como Gateway, em favor do Kong (ADR 0005);
    - na idempotência, as alternativas registradas no ADR 0006: só nos consumidores, só no Redis, tabela de IDs consultada pela Ingestão, Redis em modo *fail-closed*, um único estado gravado antes de publicar e deduplicação pelo conteúdo;
    - o template de PR com o campo de uso de IA.
  - **Limitações reconhecidas:**
    - a prévia do T1 ficou longe da meta de 500 notificações/s com p95 abaixo de 200 ms. Com um processo da Ingestão, chegou a cerca de 270/s, com p95 de 5,0 s; num experimento com 4 processos, fora do repositório, a cerca de 464/s, com p95 de 1,4 s. O k6 e o ambiente dividiram a mesma máquina e a fila temporária não tinha consumidor, por isso a prévia não foi registrada em `docs/testes/`;
    - o simulador satura por volta de 150 notificações/s, então a carga do T1 fica com o k6;
    - a verificação do T4 no banco (uma única linha em `casos`) ficou pulada, porque a tabela dependia da Frente 3.

### 14.2 Frente 2 — Mateus: mensageria, confiabilidade e Alertas

- **Ferramentas:** Claude Code (Anthropic), com o modelo Claude Opus 5.5, numa única sessão de agente, usada pelo Mateus.
- **Onde atuou:**
  - **pesquisa:** leitura do enunciado no SIGAA, do plano da equipe e do código da Ingestão, usado como referência de padrões;
  - **geração de código:**
    - a topologia em `infra/rabbitmq/definitions.json` e o serviço `rabbitmq-topologia` no Compose;
    - o Serviço de Alertas (`services/alerts`): consumidor com retry e DLQ, processador, repositório, esquema SQL e métricas;
    - o ajuste no job de integração do CI;
  - **testes:**
    - os testes unitários dos Alertas (43);
    - o T5 e o T9 em pytest;
    - o script do T3;
  - **execução e diagnóstico:**
    - testes manuais de retry (PostgreSQL parado) e de restart do broker;
    - execução do T3, do T5 e do T9, e registro das saídas em `docs/testes/dados/`;
  - **redação:**
    - o ADR 0007 e a atualização dos ADRs 0001 a 0004 e 0006;
    - o `docs/trade-offs.md`;
    - os READMEs do serviço e da topologia;
    - as seções de testes, o `stack.md` e as linhas do C4 referentes ao broker e aos Alertas.
- **Como foi orientada:**
  - **contexto:** o Mateus deu ao agente:
    - acesso ao SIGAA, com o login feito por ele no navegador, para ler o enunciado e o prazo;
    - o plano da equipe para o Projeto 03, com as atribuições da Frente 2 (topologia, Serviço de Alertas, T3, T5, T9, ADR 0007 e trade-offs);
  - **instruções:**
    - seguir os padrões do repositório e manter o código limpo;
    - trabalhar numa branch própria, com commits pequenos e sem coautoria, e abrir um PR;
    - validar tudo ponta a ponta antes de considerar pronto;
  - **autonomia:** o agente decidiu sozinho, escolhendo a alternativa mais recomendada e registrando no ADR 0007 as decisões que divergiram do plano.
- **Avaliação honesta:**
  - **O que funcionou:**
    - a topologia passou a existir antes de a Ingestão subir, e a Ingestão parou de responder `503` por falta de fila;
    - no T3, com o Serviço de Alertas parado por 60 s a 100 notificações/s, as 12000 aceitas foram gravadas, sem perda;
    - com o RabbitMQ parado por 30 s, as 8492 aceitas também foram gravadas;
    - o T5 levou 100% das inválidas à DLQ com o motivo certo;
    - o T9 disparou um único alerta ao atingir o limiar;
    - os testes T4 e T8 continuaram passando nos modos direto e Gateway.
  - **O que precisou ser corrigido:**
    - **topologia na partida:** o plano previa carregar o `definitions.json` na partida do RabbitMQ, com o usuário no arquivo. O teste com a imagem mostrou que, nesse modo, o broker não cria o vhost nem o usuário do `.env`, o que obrigaria a versionar a senha. A topologia passou a ser aplicada por um contêiner de execução única, pela API de gerenciamento.
    - **retry que não acontecia:** o primeiro teste de retry mostrou que o pool do PostgreSQL esperava até 30 s por uma conexão. As mensagens ficavam presas no consumidor, sem `ack`, e nunca passavam pela fila de retry. O tempo de espera caiu para 5 s.
    - **número de tentativas:** o plano previa 3 tentativas. Com o TTL de 5 s, a janela seria de cerca de 10 s, igual à queda prevista no T11 (Frente 3). Passou para 5 tentativas, que cobrem cerca de 40 s.
    - **consumidor perdido após restart do broker:** a demonstração com o simulador revelou o defeito mais sério. Depois de um restart do RabbitMQ, o serviço reconectava sem consumidor, as mensagens ficavam paradas na fila e o `/ready` continuava respondendo `200`. A causa: o aio-pika guarda as filas a restaurar num `WeakSet`, e a fila era uma variável local. Foi corrigido mantendo a referência, e o T3 ganhou a opção `--parar rabbitmq` para cobrir esse caso.
    - **interpolação no Compose:** o valor padrão de `LIMIARES` em JSON dentro de `${...:-...}` arriscava quebrar a interpolação do Compose por causa das chaves. O padrão foi para o código.
    - **afirmações sem evidência:** a primeira versão do ADR 0007 afirmava coisas que não tinham sido verificadas: o comportamento do `x-death` no RabbitMQ 4 e o Prometheus já coletando as métricas. Os trechos foram reescritos para o que é verificável.
  - **O que foi descartado:**
    - carregar a topologia na partida do broker, porque exigiria versionar a senha;
    - filas quorum, que num nó só não replicam;
    - o plugin de mensagens atrasadas, por ser da comunidade e não vir na imagem;
    - uma biblioteca Python compartilhada para o consumidor, porque o plano da equipe preferiu a cópia, registrada em `trade-offs.md`.
  - **Limitações reconhecidas:**
    - todos os testes rodaram numa única máquina, com o gerador de carga disputando CPU com o ambiente;
    - o T3 foi executado em modo direto (porta 8001), sem o Gateway;
    - como a Agregação ainda não existe, o T5 da DLQ da Agregação fica pulado e o T3 foi feito só com os Alertas. O script já aceita `--consumidor aggregation`;
    - numa das execuções, o Kong devolveu um `404` porque usou o IP antigo da Ingestão, recriada por um `docker compose run` sem o `docker-compose.dev.yml`. A causa foi registrada para a Frente 5, e o `tests/README.md` orienta a usar os mesmos arquivos `-f`.

### 14.3 Frente 3 — João Victor: dados, Agregação e Materialized Views

- **Ferramentas:** Claude Code (Anthropic), com o modelo Claude Opus 5.5, no aplicativo desktop, usado pelo João Victor. A sessão principal dividiu o trabalho com quatro subagentes em paralelo (testes unitários, ADRs, scripts do T2 e do T11, e o rascunho do `entrega-3.md`) e revisou o que cada um entregou.
- **Onde atuou:**
  - **pesquisa:** leitura do plano da equipe, do contrato da notificação e do código já existente (Ingestão, Alertas, Consulta, Grafana e CI), para manter os nomes de colunas e métricas que as outras frentes já usavam;
  - **geração de código:**
    - o esquema `services/aggregation/app/esquema.sql`: `municipios` (com o seed do contrato), `casos` e as duas Materialized Views com índice único;
    - o Serviço de Agregação (`services/aggregation`): processador, repositório, tarefa de refresh, métricas e configuração; o consumidor com retry e DLQ é uma cópia do consumidor dos Alertas;
    - o healthcheck da Agregação no Compose, a porta de depuração `8002` no `docker-compose.dev.yml` e a inclusão da Agregação no job de integração do CI;
    - a troca das consultas da Consulta e do painel Vigilância para as views, e o workflow `testes-agregacao.yml`, que executa o T2 e o T11 no GitHub Actions (a máquina do integrante não tinha Docker);
  - **testes:**
    - os testes unitários da Agregação (47), escritos por um subagente a partir dos testes dos Alertas;
    - os scripts do T2 e do T11 e o teste de integração da Agregação;
  - **execução e diagnóstico:** validação do esquema e do repositório contra um PostgreSQL real (local, fora do Docker): idempotência, DLQ por município inexistente (inclusive pela chave estrangeira), refresh com inserções concorrentes, trava entre réplicas e queda e retorno do banco;
  - **redação:** os ADRs 0008 e 0009, o status dos ADRs 0003 e 0006, o README do serviço, o `entrega-3.md` e esta seção.
- **Como foi orientada:**
  - **contexto:** o João Victor deu ao agente o plano da equipe para o Projeto 03 e o endereço do repositório, pediu que o clonasse, entendesse o projeto inteiro e finalizasse as tarefas da Frente 3;
  - **instruções:** dividir o trabalho em agentes como achasse melhor, trabalhar numa branch própria a partir da `main` atualizada (que já trazia a Consulta da Frente 4) e commitar com a conta do próprio integrante;
  - **autonomia:** as decisões D3 e D5 foram tomadas pelo agente seguindo a proposta do plano, e registradas nos ADRs 0008 e 0009 junto com o que divergiu dele.
- **Avaliação honesta:**
  - **O que funcionou:**
    - o consumidor dos Alertas foi reaproveitado sem mudanças de comportamento, só trocando as filas e a função de processamento;
    - na validação local, 306 notificações (com reenvios, inválidas e 300 gravadas durante refreshes simultâneos) terminaram com `COUNT(*)` em `casos` igual à soma das views e nenhum caso sem `visivel_em`;
    - com o PostgreSQL parado, a gravação falhou como transitória (iria para a fila de retry) e o refresh se recuperou sozinho quando o banco voltou.
    - no ambiente completo (GitHub Actions), o T2 deu p95 de 5,74 s no atraso fim a fim durante a carga do T1 (meta ≤ 10 s) e o T11 gravou as 300 notificações com o PostgreSQL parado por 10 s, com 100 passagens pelo retry e nenhuma na DLQ; o T4 no banco e o T5 da Agregação passaram no CI.
  - **O que precisou ser corrigido:**
    - **local do esquema:** o plano previa scripts em `infra/postgres/init/`. Como esses scripts só rodam com o volume vazio e os Alertas já aplicavam o próprio esquema na partida, a Agregação seguiu o mesmo padrão. O desvio está no ADR 0009;
    - **nomes já usados por outras frentes:** a Consulta e o painel Vigilância já liam `casos.semana_epidemiologica`, e o painel Técnico esperava `atraso_fim_a_fim_segundos` sem prefixo. O esquema e a métrica foram ajustados a esses nomes, em vez dos do rascunho;
    - **medição do atraso:** a primeira ideia marcava como visíveis os casos gravados antes do início do refresh, o que erraria para casos confirmados no meio dele. A versão final lê os pendentes antes do refresh (só os já confirmados) e marca exatamente esses depois;
    - **revisão dos subagentes:** o subagente de testes apontou que, com a conexão perdida, a liberação da trava mascarava o erro original no log; foi corrigido. O subagente dos ADRs deu outro nome ao arquivo do ADR 0009, e os links foram ajustados.
  - **O que foi descartado:**
    - refresh a cada evento ou por trigger, e refresh sem `CONCURRENTLY` (ADR 0008);
    - uma tabela de agregados incrementada pelo consumidor, porque concentraria escrita numa linha quente e não demonstraria o padrão Materialized View;
    - um PostgreSQL por serviço (ADR 0009).
  - **Limitações reconhecidas:**
    - a máquina do integrante não tinha Docker durante esta sessão: o serviço foi validado contra um PostgreSQL local, sem o RabbitMQ real; a integração completa foi validada no CI, e o T2 e o T11 rodaram no GitHub Actions (workflow `testes-agregacao.yml`), numa máquina de 4 vCPU com k6 e ambiente juntos;
    - a primeira versão deixou a Consulta e o painel Vigilância lendo a tabela `casos`; a troca para as views foi feita depois, no PR seguinte, com aviso à Frente 4;
    - a lista de municípios é carregada na partida: um município novo na tabela só vale depois de reiniciar o serviço.

### 14.4 Frente 4 — Gleice: Consulta, cache e observabilidade

- **Ferramentas:** Copilot SDK em VS Code, usando o agente de programação disponibilizado pelo ambiente.
- **Onde atuou:** implementação do Serviço de Consulta, cache Redis, endpoints, métricas
  HTTP e de cache, logs JSON, Prometheus, dashboards Grafana, testes unitários e de
  carga, ADRs 0010/0011 e consolidação dos resultados.
- **Como foi orientada:** pelas atribuições da Frente 4 no documento
  `status-projeto-03-sd.md`, pelo contrato da notificação, pelos padrões dos serviços
  existentes e pela exigência de validar contra o repositório antes de concluir.
- **Avaliação honesta:** a implementação cobre consulta e observabilidade independentes
  das dependências de escrita da Frente 3. Os testes unitários passaram (21); o T10
  passou em carga real, inclusive com Redis interrompido; e o T7 isolado pelo Kong
  passou com 99,81 req/s e p95 de 5,01 ms.
  O T7 simultâneo com o T1 não atingiu a meta de 100 req/s (49,27 req/s), portanto
  não foi registrado como aprovado nesse cenário.
  O Grafana atual usa o datasource Infinity pelo Kong para os três painéis de
  Vigilância; o painel foi corrigido e validado visualmente. O PostgreSQL permanece
  provisionado como fallback diagnóstico, não como fonte principal da Vigilância.

### 14.5 Frente 5 — Icaro: Gateway, segurança e CI

- **Ferramentas:** Claude Code (aplicativo desktop), com o modelo Claude Opus 5.5 como agente orquestrador e subagentes com Claude Sonnet 5.5.
- **Onde atuou:**
  - geração de código: `scripts/gerar_tokens.py`, o serviço `kong` no Compose, o `.env.example`, o `docker-compose.dev.yml` e os jobs de CI `integracao` e `seguranca`;
  - testes: o T8 em pytest, o T6 em k6 e os testes unitários do gerador de tokens;
  - pesquisa na documentação oficial do Kong e no código-fonte, para definir a versão da imagem e os plugins da edição aberta;
  - execução e diagnóstico dos testes manuais e de carga;
  - redação: a seção "Como executar", a relação do [ADR 0005](../adr/0005-api-gateway-kong.md) com a implementação e a atualização de stack, C4 e contrato.
- **Como foi orientada:** o Icaro forneceu o plano da equipe (seções de atribuição, contrato, gateway, testes e forma de trabalho), o contrato da API, o ADR 0005 e a lista de 8 tarefas em ordem. As regras eram: branch própria, commits pequenos no padrão do repositório, nenhum segredo no repositório, mostrar a saída dos comandos antes de afirmar que algo funciona e confirmar a versão do Kong na documentação oficial, não na memória. Uma sessão principal dividiu o trabalho em subagentes, com instruções detalhadas por etapa, e conferiu a saída bruta de cada uma antes do commit. As decisões de desenho (segredos derivados de um segredo mestre com `kong.yml` fora do Git, plugin `acl`, portas fechadas no host) foram explicadas e revisadas pelo Icaro.
- **Avaliação honesta:**
  - **O que funcionou:** os requisitos foram atendidos e verificados com execução real: `401` sem token, `202` com token, `403` para o painel, `429` acima do limite, cabeçalho falsificado sobrescrito pelo Kong, T6 e T8 aprovados.
  - **O que precisou ser corrigido:**
    - o `kong.yml` era gravado com permissão 600 e poderia ficar ilegível para o contêiner do Kong no CI (passou a 644);
    - o teste do token válido do T8 recebia `503` por não haver fila ligada à exchange; foi corrigido com a fila espiã, sem afrouxar a asserção;
    - a checagem de prontidão dos testes de integração não funcionava pelo Gateway (o Kong não expõe `/ready`) e ganhou a variável `INGESTAO_PRONTIDAO_URL`;
    - o workflow tinha quatro avisos do shellcheck;
    - no primeiro CI no GitHub, o job de segurança falhou porque a versão do `trivy-action` escolhida (v0.28.0) dependia de uma versão do `setup-trivy` que tinha sido removida; a IA conferiu que a tag existia, mas não a dependência interna. Foi trocada pela v0.36.0, fixada pelo hash do commit, depois de consultar os avisos de segurança do repositório da action;
    - no segundo CI, o passo do `pip-audit` saía com erro ao encontrar vulnerabilidades e interrompia o job, impedindo que o Trivy e o SBOM rodassem. Passou a só avisar e a publicar os achados no resumo da execução, com `set -o pipefail` para o aviso não se perder no `tee`;
    - no T6, iterações perdidas pelo k6 exigiram mais VUs, e um `502` isolado do Kong ficou sem causa identificada;
    - a ideia inicial de usar a versão mais recente do Kong foi descartada, porque a partir da 3.10 não há imagem aberta.
  - **O que foi descartado:** versionar o `kong.yml` (exporia os segredos das unidades), as alternativas de segredos em 51 variáveis de ambiente e de RS256 (mais complexas para o escopo) e o README antigo com as portas 8001 a 8004 publicadas.
  - **Limitações reconhecidas:** os jobs de CI só puderam ser testados de fato no GitHub; os dois erros acima não apareceram na validação local (`actionlint` e reprodução do job de integração). O T6 rodou numa única máquina, com o k6 disputando CPU com o ambiente. O job de segurança apontou vulnerabilidades altas na imagem e nas dependências dos serviços (Starlette 0.41.3 e a imagem base da Ingestão; nenhuma no `kong:3.9.5`), que não foram corrigidas nesta frente por pertencerem a outras frentes.
