# Trade-offs

Tabela consolidada das principais decisões do AlertaSUS. Para cada uma: o que ganhamos, o que pagamos e em que situação mudaríamos. O raciocínio completo, com as alternativas descartadas, está nos [ADRs](adr/).

As linhas marcadas com **(proposta)** são decisões do plano da equipe cujos ADRs ainda estão sendo escritos pelas frentes responsáveis. Quando o ADR for aceito, a linha deve ser conferida e o marcador removido.

## Arquitetura e comunicação

| Decisão | Ganho | Custo | Quando mudaríamos |
|---|---|---|---|
| Microsserviços com CQRS ([0001](adr/0001-microsservicos-cqrs.md)) | Escrita e leitura escalam e falham separadamente. No T3, a Ingestão continuou aceitando 100% das notificações com o Serviço de Alertas fora do ar | Consistência eventual (o painel mostra os dados com atraso); quatro serviços para operar, observar e testar | Com uma equipe menor ou um volume que caiba num processo só, um monolito modular entregaria o mesmo com menos operação |
| Comunicação assíncrona por RabbitMQ com fanout ([0002](adr/0002-rabbitmq-fanout-dlq.md)) | A Ingestão não conhece os consumidores e responde sem esperar o processamento; cada consumidor tem fila e ritmo próprios | Mais uma peça de infraestrutura; entrega *at-least-once*, sem ordem garantida | Com retenção longa e releitura de eventos (*replay*) para novos consumidores, Kafka passaria a compensar |
| Alertas com contagem própria, sem ler as views da Agregação | Os alertas continuam funcionando com a Agregação fora do ar; o fanout é independente de fato | A mesma contagem existe em dois lugares e pode divergir por alguns segundos | Se a divergência entre painel e alertas virasse problema para a vigilância, os alertas leriam a view, aceitando o acoplamento |
| Cópia do código do consumidor em cada serviço, sem biblioteca compartilhada | Cada serviço é implantado e versionado sozinho; uma mudança num consumidor não exige atualizar todos | Duplicação de cerca de 230 linhas (`consumidor.py`); uma correção precisa ser aplicada nos dois serviços (por exemplo, a referência forte à fila, sem a qual o consumidor não volta depois de um restart do broker) | A partir de três consumidores, ou se o desenho do consumidor mudar com frequência, um pacote interno versionado sairia mais barato |

## Confiabilidade

| Decisão | Ganho | Custo | Quando mudaríamos |
|---|---|---|---|
| Retry por fila com TTL fixo de 5 s e até 5 tentativas ([0007](adr/0007-topologia-retry-dlq.md)) | Recursos nativos do RabbitMQ, sem plugin; a fila principal nunca fica bloqueada; uma queda curta do banco não manda nada para a DLQ | Espera fixa, sem backoff exponencial; o consumidor tolera cerca de 40 s de banco fora do ar, e uma queda maior manda as mensagens para a DLQ | Com quedas mais longas, várias filas de retry com TTLs crescentes (5 s, 30 s, 5 min) |
| Falha definitiva direto para a DLQ, sem retry | Mensagem inválida não ocupa o consumidor nem gera laço; o motivo vai no cabeçalho `x-motivo` | A DLQ precisa ser acompanhada e reprocessada manualmente | Com volume alto de inválidas, um serviço de triagem que corrija e republique automaticamente |
| Publicar a cópia (retry ou DLQ) com confirmação antes do `ack` da original | Nenhuma mensagem se perde, mesmo se o consumidor cair no meio do desvio | Pode haver entrega duplicada, então os consumidores precisam ser idempotentes | Não mudaríamos: a idempotência já é necessária pelo *at-least-once* do broker |
| Idempotência em duas camadas: Redis na Ingestão e chave primária nos consumidores ([0006](adr/0006-idempotencia-notificacoes.md)) | Reenvio da unidade não duplica casos; redelivery do broker também não | Uma escrita a mais por evento (a inbox) e um Redis no caminho da Ingestão | Com um broker que deduplica por ID (como Kafka com produtor idempotente), a camada da Ingestão poderia sair |
| Filas clássicas num único nó do RabbitMQ, com volume | Simples de operar no Compose; as mensagens sobrevivem a um restart (T3 com o broker parado por 30 s: nenhuma perda) | A perda do disco do broker perde as mensagens; não há alta disponibilidade | Em produção, um cluster de 3 nós com filas quorum |
| Topologia aplicada por um contêiner de execução única, em vez de `load_definitions` | Nenhum segredo versionado; o arquivo de topologia é revisável e a importação é idempotente | Um contêiner a mais no Compose; mudar argumentos de uma fila existente exige recriá-la | Com um gerenciador de segredos (Vault, SOPS), o arquivo poderia ser carregado na partida com o usuário incluído |

## Dados e leitura

| Decisão | Ganho | Custo | Quando mudaríamos |
|---|---|---|---|
| PostgreSQL com Materialized Views e Redis com cache-aside ([0003](adr/0003-postgresql-redis-materialized-views.md)) | Leitura de dados pré-agregados, com p95 baixo; o PostgreSQL continua sendo a fonte de verdade | Dados do painel desatualizados até o refresh da view e a expiração do cache | Se o painel precisasse de atualização instantânea, contadores atualizados por evento no lugar das views |
| Um PostgreSQL compartilhado com tabelas de dono único (proposta, ADR 0009) | Um banco a operar; cada serviço só escreve nas próprias tabelas (os Alertas criam e escrevem só em `alertas_*`) | Acoplamento de infraestrutura: uma queda do banco afeta Agregação, Alertas e Consulta ao mesmo tempo | Com equipes separadas por serviço ou cargas muito diferentes, um banco por serviço |
| Refresh periódico das views com `CONCURRENTLY` (proposta, ADR 0008) | A leitura não é bloqueada durante o refresh | Atraso de alguns segundos e custo de recalcular a view inteira | Com volume que torne o refresh caro, agregação incremental em tabelas |
| Grafana lendo pela API de Consulta, via Gateway (proposta, ADR 0010) | Preserva o CQRS, o cache e a autenticação | Mais saltos até o dado e dependência do plugin Infinity | Se o plugin não atendesse, o Grafana leria o PostgreSQL direto, como já previsto no plano B |

## Borda e operação

| Decisão | Ganho | Custo | Quando mudaríamos |
|---|---|---|---|
| Kong DB-less com JWT, ACL e rate limiting por unidade ([0005](adr/0005-api-gateway-kong.md)) | Autenticação e limite fora do código de negócio; no T6, a unidade abusiva recebeu 429 e as demais mantiveram o p95 | Mais memória e conceitos que um proxy simples; o `kong.yml` com os segredos é gerado e não versionado | Com o Kong replicado, a política de rate limiting passaria de `local` para `redis` |
| Docker Compose para executar e testar ([0004](adr/0004-docker-compose-ci.md)) | Ambiente reproduzível com um comando, também no CI | Sem alta disponibilidade nem autoscaling; todos os contêineres disputam a mesma máquina nos testes de carga | Em produção, Kubernetes, com os mesmos contêineres |
