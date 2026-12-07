### ADR 0007 — Topologia de retry e DLQ no RabbitMQ

**Status:** Aceito — implementado no Projeto 03.

**Contexto e problema:** O [ADR 0002](0002-rabbitmq-fanout-dlq.md) decidiu usar uma exchange fanout com retry e Dead-Letter Queue, mas não definiu a forma. Faltava decidir:

- quais filas existem e quem as declara;
- como uma falha transitória espera antes de ser tentada de novo, sem bloquear a fila;
- como contar as tentativas e quando desistir;
- como separar a falha definitiva (que nunca vai dar certo) da transitória;
- como garantir que nenhuma mensagem se perca nesse caminho.

A Ingestão publica com `mandatory`: sem fila ligada à exchange, ela responde `503`. Por isso a topologia precisa existir **antes** de a Ingestão aceitar tráfego, e não só quando um consumidor sobe.

**Forças que influenciaram a decisão:**

- nenhuma notificação aceita (`202`) pode se perder, mesmo com um consumidor fora do ar ou caindo no meio do processamento;
- o banco fora do ar por alguns segundos não deve mandar mensagens válidas para a DLQ;
- uma mensagem inválida não pode ser repetida indefinidamente;
- Agregação e Alertas falham e se recuperam de forma independente;
- a topologia deve ser revisável por pull request e reproduzível com o Compose;
- nenhum segredo pode ser versionado.

**Decisão:**

Topologia declarada em [`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json):

```text
exchange "notificacoes" (fanout, durável)
 ├── agregacao.notificacoes ──falha transitória──► agregacao.retry (TTL 5 s) ──► volta à fila
 │                          ──falha definitiva───► agregacao.dlq
 └── alertas.notificacoes   ──falha transitória──► alertas.retry   (TTL 5 s) ──► volta à fila
                            ──falha definitiva───► alertas.dlq
```

| Fila | Argumentos | Papel |
|---|---|---|
| `<consumidor>.notificacoes` | DLX `""` com routing key `<consumidor>.dlq` | Fila principal, ligada à exchange. O DLX é uma rede de segurança: um `reject` sem `requeue` também termina na DLQ |
| `<consumidor>.retry` | `x-message-ttl: 5000`, DLX `""` com routing key `<consumidor>.notificacoes` | Espera de 5 s. Ao expirar, o próprio broker devolve a mensagem à fila principal |
| `<consumidor>.dlq` | — | Guarda a mensagem para investigação e reprocessamento manual |

Todas as filas são clássicas, duráveis e não exclusivas, e as mensagens são persistentes. O RabbitMQ tem volume próprio e hostname fixo, então filas e mensagens sobrevivem a um restart.

Comportamento do consumidor ([`services/alerts/app/consumidor.py`](../../services/alerts/app/consumidor.py)), o mesmo para Alertas e Agregação:

1. `ack` manual e `prefetch` de 20.
2. **Falha definitiva**, sem retry, direto para a DLQ: JSON malformado, evento fora do contrato (`tipo`, `versao` ou campos inválidos) e município fora da tabela de referência.
3. **Falha transitória** (qualquer outra exceção: banco fora do ar, timeout): o consumidor publica uma cópia na fila de retry com o cabeçalho `x-tentativas` incrementado. Ao atingir **5 tentativas**, a cópia vai para a DLQ com o motivo `tentativas_esgotadas`.
4. A cópia é publicada **com confirmação do broker** (*publisher confirms* e `mandatory`), e só depois a original recebe o `ack`. Se a publicação falhar, a original volta para a fila (`nack` com `requeue`).
5. Toda mensagem na DLQ leva os cabeçalhos `x-motivo`, `x-erro`, `x-fila-origem` e `x-tentativas`.

**A topologia é aplicada por um contêiner de execução única**, o `rabbitmq-topologia`, que importa o arquivo pela API de gerenciamento (`rabbitmqadmin import`) e termina. Ingestão, Agregação e Alertas dependem dele com `service_completed_successfully`. A importação é idempotente: rodar de novo não altera filas que já existem com os mesmos argumentos.

**Alternativas consideradas:**

1. **`nack` com `requeue` imediato:** a mensagem volta na hora, sem espera. Com o banco fora do ar, vira um laço que consome CPU e não conta tentativas.
2. **Esperar dentro do consumidor (`sleep` antes de tentar de novo):** segura a mensagem sem `ack` e ocupa uma vaga do `prefetch`. Com muitas falhas, o consumidor para de receber mensagens novas.
3. **Contar as tentativas pelo cabeçalho `x-death` do broker:** dispensaria o cabeçalho próprio, mas o `x-death` é preenchido pelo broker, mistura a passagem pela fila de retry com outras formas de dead-lettering e seu formato depende da versão. O `x-tentativas` é explícito e pode ser testado sem RabbitMQ.
4. **Plugin `rabbitmq_delayed_message_exchange`:** daria espera configurável por mensagem, mas é um plugin da comunidade, fora da imagem oficial, e a fila de retry com TTL resolve com recursos nativos.
5. **Filas quorum com `x-delivery-limit`:** o broker contaria as entregas e mandaria para a DLQ sozinho, mas sem espera entre as tentativas. Com um único nó, não trazem a replicação, que é a principal vantagem delas, e consomem mais recursos.
6. **Cada consumidor declarar as próprias filas no código:** as filas só existiriam depois de o consumidor subir, e até lá a Ingestão responderia `503`. A topologia também ficaria espalhada pelo código dos serviços.
7. **Carregar o arquivo na partida do broker (`load_definitions`):** é a forma mais comum. Testado com a imagem `rabbitmq:3.13-management`: com definições a carregar, o RabbitMQ registra *"Will not seed default virtual host and user: have definitions to load"* e **não cria** o vhost nem o usuário do `.env`. Sem o vhost no arquivo, o boot falha; com ele, seria preciso versionar o usuário e a senha (ou o hash dela), contrariando a regra de não versionar segredos.

**Consequências positivas:**

- uma queda curta do banco não manda mensagens válidas para a DLQ: elas voltam depois de 5 s, até 5 vezes;
- uma mensagem inválida vai para a DLQ na primeira entrega, com o motivo no cabeçalho;
- a fila principal nunca fica bloqueada por uma mensagem problemática;
- com o consumidor fora do ar, as mensagens ficam retidas na fila durável e são processadas quando ele volta;
- a Ingestão só fica pronta depois de a topologia existir, então nunca responde `503` por falta de fila;
- a topologia é um arquivo JSON revisável, sem segredos.

**Consequências negativas e riscos:**

- **entrega *at-least-once*:** se o processo cair entre a publicação da cópia e o `ack` da original, a mensagem é entregue duas vezes. Os consumidores precisam ser idempotentes ([ADR 0006](0006-idempotencia-notificacoes.md));
- a espera é fixa (5 s), sem backoff exponencial. Cada falha custa até 5 s esperando uma conexão do banco (`POOL_TIMEOUT_S`) mais os 5 s da fila de retry; com 5 tentativas, o consumidor tolera cerca de 40 s de banco fora do ar. Uma queda maior manda as mensagens para a DLQ, de onde precisam ser reprocessadas manualmente;
- a DLQ cresce sem limite e precisa ser monitorada. O plugin `rabbitmq_prometheus`, já ativo na imagem, expõe o tamanho das filas; o serviço expõe `alertasus_eventos_dlq_total{motivo}`. A coleta e o painel são da Frente 4;
- a ordem dos eventos não é preservada: uma mensagem que passou pelo retry volta depois das outras. Os consumidores não dependem de ordem (seção 3 do contrato);
- um contêiner a mais no Compose (`rabbitmq-topologia`), que sobe, aplica e termina;
- com um único nó e filas clássicas, a perda do disco do broker perde as mensagens. Num ambiente com vários nós, as filas principais deveriam ser quorum.

**Relação com a implementação:**

- **Topologia:** [`infra/rabbitmq/definitions.json`](../../infra/rabbitmq/definitions.json), aplicada pelo serviço `rabbitmq-topologia` do [`docker-compose.yml`](../../docker-compose.yml). O RabbitMQ ganhou o volume `rabbitmq_data` e o hostname fixo `rabbitmq`, porque o diretório de dados depende do nome do nó.
- **Consumidor:** [`services/alerts/app/consumidor.py`](../../services/alerts/app/consumidor.py) não depende das regras do Serviço de Alertas: recebe a função de processamento e a exceção `FalhaDefinitiva` define o que vai direto para a DLQ. A Agregação usa o mesmo desenho; o código é copiado, e não compartilhado como biblioteca, como registrado em [`trade-offs.md`](../trade-offs.md).
- **Configuração:** `PREFETCH` (20), `MAX_TENTATIVAS` (5) e `POOL_TIMEOUT_S` (5) são variáveis de ambiente do serviço.
- **Testes:**
  - os testes unitários cobrem `ack`, retry, DLQ, tentativas esgotadas e falha ao publicar a cópia;
  - o T5 confere que 100% das mensagens inválidas chegam à DLQ com o motivo certo;
  - o T3 derruba o Serviço de Alertas por 60 s durante a carga e confere que nada se perdeu;
  - também foi feito um teste manual: com o PostgreSQL parado por 18 s, 5 notificações passaram 15 vezes pela fila de retry e foram todas gravadas quando o banco voltou, sem nenhuma na DLQ.

  Comandos e resultados em [`tests/README.md`](../../tests/README.md) e [`docs/testes/dados/`](../testes/dados/).
