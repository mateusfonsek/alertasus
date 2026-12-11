# C4 Nível 2: Diagrama de Containers

Abre a caixa do AlertaSUS e mostra as aplicações e os armazenamentos que o compõem, com as tecnologias e os protocolos entre eles.

```mermaid
flowchart TB
    unidade["<b>Unidade de saúde</b><br/>[Sistema externo]<br/><br/>Envia notificações de agravos"]
    simulador["<b>Simulador de unidades de saúde</b><br/>[Python / k6]<br/><br/>Gera notificações sintéticas para demo e testes de carga"]
    gestor("<b>Equipe de vigilância epidemiológica</b><br/>[Pessoa]")

    subgraph alertasus["AlertaSUS [Sistema de software]"]
        direction TB

        gateway["<b>API Gateway</b><br/>[Kong 3.9.5, modo DB-less]<br/><br/>Única entrada da API: autentica as unidades e o painel (JWT), aplica ACL e rate limiting por unidade e roteia as requisições"]

        ingestion["<b>Serviço de Ingestão</b><br/>[Python, FastAPI]<br/><br/>Valida a notificação, garante idempotência pelo ID e publica o evento no broker"]

        broker[("<b>Broker de mensagens</b><br/>[RabbitMQ 3.13]<br/><br/>Exchange fanout com uma fila por consumidor + retry e DLQ")]

        aggregation["<b>Serviço de Agregação</b><br/>[Python, FastAPI]<br/><br/>Consome eventos e atualiza as Materialized Views por município, bairro e semana epidemiológica"]

        alerts["<b>Serviço de Alertas</b><br/>[Python, FastAPI]<br/><br/>Consome os mesmos eventos e registra alerta quando uma região passa do limiar configurado"]

        postgres[("<b>Banco de dados</b><br/>[PostgreSQL 16]<br/><br/>Casos processados, Materialized Views e alertas")]

        query["<b>Serviço de Consulta</b><br/>[Python, FastAPI]<br/><br/>Expõe as agregações e os alertas; lê apenas as views agregadas"]

        redis[("<b>Cache</b><br/>[Redis 7]<br/><br/>Respostas de consulta (cache-aside) e IDs de notificações já vistas (idempotência)")]

        painel["<b>Painel</b><br/>[Grafana]<br/><br/>Gráficos de casos por região e semana; lista de alertas"]

        prometheus[("<b>Métricas</b><br/>[Prometheus]<br/><br/>Coleta /metrics dos 4 serviços, do RabbitMQ e do Kong: vazão, latência e tamanho das filas")]
    end

    %% Entrada de notificações (lado de escrita)
    unidade -->|"Envia notificações<br/>[HTTP/JSON + JWT]"| gateway
    simulador -->|"Envia notificações sintéticas<br/>[HTTP/JSON + JWT]"| gateway
    gateway -->|"Encaminha POST de notificação<br/>[HTTP/JSON]"| ingestion
    ingestion -->|"Reserva o ID da notificação<br/>[RESP]"| redis
    ingestion -->|"Publica evento de notificação<br/>[AMQP]"| broker

    %% Fan-out para os consumidores
    broker -->|"Entrega da fila de agregação<br/>[AMQP]"| aggregation
    broker -->|"Entrega da fila de alertas<br/>[AMQP]"| alerts
    aggregation -->|"Grava casos e atualiza views<br/>[SQL]"| postgres
    alerts -->|"Grava alertas disparados<br/>[SQL]"| postgres

    %% Leitura (lado de consulta)
    gestor -->|"Visualiza painéis<br/>[HTTP]"| painel
    painel -->|"Consulta agregações e alertas<br/>[HTTP/JSON]"| gateway
    gateway -->|"Encaminha GET de consulta<br/>[HTTP/JSON]"| query
    query -->|"Lê e grava respostas em cache<br/>[RESP]"| redis
    query -->|"Lê views e alertas em cache miss<br/>[SQL]"| postgres

    %% Observabilidade (as setas de coleta do Prometheus para cada serviço
    %% foram omitidas para não cruzar o fluxo principal; ver descrição da caixa)
    painel -.->|"Consulta métricas<br/>[PromQL]"| prometheus

    classDef person fill:#08427b,stroke:#052e56,color:#fff
    classDef container fill:#438dd5,stroke:#2e6295,color:#fff
    classDef planned fill:#438dd5,stroke:#0b2e52,color:#fff,stroke-width:2px,stroke-dasharray:6 4
    classDef external fill:#999999,stroke:#6b6b6b,color:#fff
    classDef externalPlanned fill:#999999,stroke:#3d3d3d,color:#fff,stroke-width:2px,stroke-dasharray:6 4

    class gestor person
    class gateway,ingestion,aggregation,alerts,query,broker,postgres,redis container
    class painel,prometheus container
    class unidade,simulador external

    style alertasus fill:transparent,stroke:#1168bd,stroke-width:2px,stroke-dasharray:3 3
```

A borda tracejada delimita o sistema AlertaSUS. O Kong escuta HTTP na porta 8000; TLS está fora do escopo do projeto. O Gateway é o único container com porta de tráfego da API publicada no host (8000); os demais serviços só são alcançáveis pela rede interna do Compose. Grafana publica a porta 3000 e Prometheus é interno. Setas pontilhadas são tráfego de observabilidade.

## Containers

| Container | Tecnologia | Responsabilidade | Porta local | Status |
|---|---|---|---|---|
| API Gateway | Kong 3.9.5 (modo DB-less) | Ponto único de entrada. Valida o JWT de cada unidade, restringe as rotas por papel (plugin `acl`: unidades só notificam, painel só consulta) e aplica rate limiting por consumer (20 req/s por unidade, 200 para o painel; HTTP 429 no excesso). Expõe métricas em `kong:8100/metrics`, só na rede interna. A configuração é gerada por `scripts/gerar_tokens.py`. | 8000 | Implementado |
| Serviço de Ingestão | Python 3.12, FastAPI | Valida o payload conforme o [contrato](../contratos/evento-notificacao.md), descarta reenvios pelo ID da notificação (Redis) e publica o evento com confirmação do broker. Responde rápido porque não processa nada além disso. | interna (8001 só com `docker-compose.dev.yml`) | Implementado |
| Broker de mensagens | RabbitMQ 3.13 | Exchange fanout copia cada evento para uma fila por consumidor. Cada fila tem uma fila de retry (TTL de 5 s) e uma DLQ ([ADR 0007](../adr/0007-topologia-retry-dlq.md)); a topologia é aplicada pelo contêiner `rabbitmq-topologia` antes de os serviços subirem. | 15672 (UI); 5672 interna | Implementado |
| Serviço de Agregação | Python 3.12, FastAPI | Consome a fila de agregação e mantém as contagens por município, bairro e semana epidemiológica. | interna (8002 no modo dev) | Implementado |
| Serviço de Alertas | Python 3.12, FastAPI | Consome a fila de alertas com retry e DLQ, mantém a própria contagem por agravo, região e semana (não depende da Agregação) e registra um alerta único quando o limiar do agravo é atingido ([README](../../services/alerts/README.md)). | interna (8003 só com `docker-compose.dev.yml`) | Implementado |
| Banco de dados | PostgreSQL 16 | Armazena os casos processados, as Materialized Views e os alertas. | interna | No compose |
| Serviço de Consulta | Python 3.12, FastAPI | API de leitura do painel. Só lê as views agregadas, com cache-aside no Redis. | interna (8004 no modo dev) | Implementado |
| Cache | Redis 7 | Guarda respostas de consulta com TTL curto para aliviar o Postgres e os IDs de notificações já vistas pela Ingestão ([ADR 0006](../adr/0006-idempotencia-notificacoes.md)). | interna | No compose |
| Painel | Grafana 11.6.11 + Infinity | Interface da vigilância: casos por região e semana, alertas e métricas técnicas. | 3000 | Implementado |
| Métricas | Prometheus 2.55.1 | Coleta métricas dos 4 serviços, do RabbitMQ e do Kong. | interna | Implementado |
| Simulador de unidades | Python / k6 | Fora da fronteira do sistema. Faz o papel das unidades de saúde na demo ([`simulator/`](../../simulator/)) e nos testes de carga ([`tests/load/`](../../tests/load/)). | — | Implementado (perfil `demo` do compose; entra pelo Gateway) |

## Fluxos principais

**Escrita (notificação → painel):**

1. A unidade (ou o simulador) envia `POST` com a notificação e o JWT ao **API Gateway**.
2. O Gateway valida o token, verifica a permissão (ACL) e o limite da unidade e encaminha à **Ingestão**, com a unidade autenticada no cabeçalho `X-Consumer-Username` (o valor enviado pelo cliente é sobrescrito).
3. A Ingestão valida o payload e reserva o ID da notificação no **Redis**; se o ID já foi visto, responde `duplicada` sem publicar. Caso contrário, publica o evento no **RabbitMQ**, espera a confirmação do broker e responde `202` à unidade.
4. A exchange fanout entrega uma cópia à fila da **Agregação** e outra à fila de **Alertas**. Os dois consomem de forma independente: se um cair, o outro continua e as mensagens dele ficam retidas na fila.
5. A Agregação atualiza as contagens no **PostgreSQL**. O Serviço de Alertas atualiza a própria contagem e registra um alerta único quando a região atinge o limiar.
6. Falhas transitórias vão para a fila de retry e voltam depois de 5 s, até 5 tentativas. Mensagens inválidas vão direto para a **DLQ**, assim como as que esgotam as tentativas.

**Leitura (painel):**

1. O **Grafana** consulta o **Serviço de Consulta** pelo Gateway, com o token do consumer `painel`.
2. A Consulta procura a resposta no **Redis**. Em cache miss, lê as views no PostgreSQL e grava o resultado no cache.

## Onde cada padrão aparece no diagrama

| Padrão (Seção 5 do enunciado) | Onde aparece |
|---|---|
| Queues, PubSub e Messaging Fanout | Ingestão → exchange fanout → filas de Agregação e Alertas |
| CQRS | Escrita entra pela Ingestão; leitura sai pelo Serviço de Consulta, que nunca escreve |
| Materialized View | Agregação mantém as views no PostgreSQL; Consulta só lê as views |
| Retry Pattern e DLQ | Fila de retry com TTL e DLQ por consumidor, dentro do broker ([ADR 0007](../adr/0007-topologia-retry-dlq.md)) |
| API Gateway (autenticação, rate limiting) | Gateway entre unidades/painel e os serviços |
| Cache-Aside (complementar) | Consulta ↔ Redis ↔ PostgreSQL |

## Decisões consolidadas

1. **Gateway:** O Kong 3.9.5 em modo DB-less está no Compose ([ADR 0005](../adr/0005-api-gateway-kong.md)).
2. **Idempotência:** duas camadas ([ADR 0006](../adr/0006-idempotencia-notificacoes.md)): Redis na Ingestão e chave primária nos consumidores.
3. **Banco compartilhado:** Agregação, Alertas e Consulta usam o mesmo PostgreSQL com tabelas de dono único ([ADR 0009](../adr/0009-banco-compartilhado-dono-unico.md)).
4. **Origem dos dados do Grafana:** Vigilância usa Grafana → Infinity → Kong → Consulta ([ADR 0010](../adr/0010-fonte-dados-grafana.md)); PostgreSQL fica como fallback diagnóstico.
5. **Observabilidade:** Prometheus coleta os serviços, RabbitMQ e Kong; Grafana usa esse datasource e o datasource de Consulta ([ADR 0011](../adr/0011-observabilidade-prometheus-grafana.md)).
