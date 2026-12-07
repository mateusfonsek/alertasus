### ADR 0002 — RabbitMQ com fanout e Dead-Letter Queue

**Status:** Aceito — implementado no Projeto 03; o desenho de retry e DLQ está detalhado no [ADR 0007](0007-topologia-retry-dlq.md).

**Contexto e problema:** Cada notificação deve alimentar pelo menos dois processamentos independentes: a atualização das agregações e a verificação de limiares para geração de alertas. O produtor não deve precisar conhecer a implementação ou a disponibilidade de cada consumidor. Além disso, uma falha temporária não deve descartar o evento, enquanto uma mensagem inválida não deve ser repetida indefinidamente e bloquear a fila.

**Forças que influenciaram a decisão:**

- distribuição de um mesmo evento para múltiplos consumidores;
- desacoplamento temporal entre produtor e consumidores;
- possibilidade de cada consumidor ter sua própria fila e ritmo de processamento;
- confirmação de entrega e retenção durante indisponibilidades;
- tratamento explícito de falhas permanentes por meio da DLQ.

**Decisão:** Adotar RabbitMQ como broker assíncrono. O Serviço de Ingestão publicará notificações em uma exchange `fanout`; essa exchange distribuirá cópias para uma fila de Agregação e uma fila de Alertas. Mensagens com falhas transitórias deverão passar por retry controlado. Mensagens inválidas ou que excederem o limite de tentativas deverão ser encaminhadas para uma Dead-Letter Queue, preservando o conteúdo para investigação e possível reprocessamento.

**Alternativas consideradas:**

1. **Chamadas HTTP síncronas entre Ingestão, Agregação e Alertas:** simplificariam o fluxo inicial, mas aumentariam o acoplamento e fariam a disponibilidade do produtor depender dos consumidores.
2. **Redis Streams:** poderia atender a parte do fluxo, mas RabbitMQ oferece recursos mais diretamente alinhados a exchanges, filas, confirmações e DLQs.
3. **Kafka:** seria adequado para alto volume e retenção de eventos, porém adicionaria complexidade operacional desnecessária para o escopo atual.
4. **Uma única fila compartilhada:** não permitiria que Agregação e Alertas recebessem independentemente a mesma notificação.

**Consequências positivas:**

- Agregação e Alertas podem parar ou escalar de forma independente;
- mensagens podem aguardar enquanto um consumidor está indisponível;
- a DLQ evita perda silenciosa e facilita diagnóstico;
- o produtor permanece desacoplado da lógica dos consumidores.

**Consequências negativas e riscos:**

- a topologia precisa ser configurada corretamente, incluindo exchange, filas, bindings e políticas;
- retry mal configurado pode causar tempestade de mensagens ou reprocessamento infinito;
- consumidores precisam ser idempotentes para lidar com redelivery;
- é necessário monitorar tamanho das filas, idade das mensagens e volume da DLQ;
- a ordem global dos eventos não é garantida entre consumidores independentes.

**Relação com a implementação:**

- **Exchange:** a Ingestão publica na exchange fanout `notificacoes` com *publisher confirms* e `mandatory`.
- **Filas:** a exchange entrega uma cópia a `agregacao.notificacoes` e outra a `alertas.notificacoes`. Cada uma tem a própria fila de retry (TTL de 5 s) e a própria DLQ, declaradas em [`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json) e aplicadas pelo serviço `rabbitmq-topologia` do Compose ([ADR 0007](0007-topologia-retry-dlq.md)).
- **Consumidores:** o Serviço de Alertas consome a fila dele com `ack` manual, retry e DLQ. O Serviço de Agregação (Frente 3) segue o mesmo desenho.
- **Independência comprovada:** no T3, o Serviço de Alertas ficou 60 s fora do ar durante a carga. As mensagens ficaram retidas na fila dele, a Ingestão continuou respondendo `202`, e nada se perdeu quando ele voltou ([resultado](../testes/dados/t3-zero-perda-alertas.txt)).
- **Inválidas:** o T5 confere que 100% das mensagens inválidas terminam na DLQ, com o motivo no cabeçalho.
