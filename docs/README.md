# Documentação do AlertaSUS

Índice de toda a documentação do projeto. Para executar o sistema, comece pelo [README principal](../README.md).

## Arquitetura

| Documento | Conteúdo |
|---|---|
| [`c4/`](c4/) | Diagramas C4: [nível 1 (contexto)](c4/nivel-1-contexto.md) e [nível 2 (containers)](c4/nivel-2-containers.md), com legenda e decisões consolidadas |
| [`adr/`](adr/) | Decisões de arquitetura, um arquivo por decisão, com [índice](adr/README.md) |
| [`stack.md`](stack.md) | Tecnologias e versões configuradas (incluindo o Gateway Kong 3.9.5), portas, dependências e situação de cada item da arquitetura |
| [`contratos/`](contratos/) | [Contrato da notificação](contratos/evento-notificacao.md): API de envio, evento no RabbitMQ, obrigações dos consumidores e esquemas JSON |
| [`trade-offs.md`](trade-offs.md) | Tabela consolidada das decisões: ganho, custo e quando mudaríamos |

## Componentes

| Documento | Conteúdo |
|---|---|
| [`services/ingestion/`](../services/ingestion/README.md) | Serviço de Ingestão |
| [`services/aggregation/`](../services/aggregation/README.md) | Serviço de Agregação: gravação dos casos, refresh das Materialized Views e atraso fim a fim |
| [`services/alerts/`](../services/alerts/README.md) | Serviço de Alertas: consumidor com retry e DLQ, contagem e limiares |
| [`infra/rabbitmq/`](../infra/rabbitmq/README.md) | Topologia do RabbitMQ: filas, retry e DLQ |
| [`simulator/`](../simulator/README.md) | Simulador de unidades de saúde |

## Testes

| Documento | Conteúdo |
|---|---|
| [`testes/plano.md`](testes/plano.md) | Plano de testes: metas, ferramentas e forma de execução de T1 a T11 |
| [`testes/resultados.md`](testes/resultados.md) | Resultados de T1 a T11 (carga, resiliência e integração), com análise |
| [`testes/dados/`](testes/dados/) | Saídas brutas de cada execução e capturas dos painéis do Grafana |
| [`tests/`](../tests/README.md) | Como executar os testes de integração, carga e resiliência |

## Entregas

| Entrega | Documento |
|---|---|
| Projeto 01 — Definição do grupo e tema | [`entrega-1/proposta.md`](entrega-1/proposta.md) |
| Projeto 02 — Documentação inicial | [`entrega-2/entrega-2.2.md`](entrega-2/entrega-2.2.md) ([PDF](entrega-2/entrega-2.2.pdf)) |
| Projeto 03 — Documentação final | [`entrega-3/entrega-3.md`](entrega-3/entrega-3.md) ([PDF](entrega-3/entrega-3.pdf)) |

Os documentos de entrega são registros do que foi entregue em cada data e não são atualizados depois. O estado atual da arquitetura está nos documentos da seção **Arquitetura**.
