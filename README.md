# AlertaSUS: Vigilância Epidemiológica Distribuída

Sistema distribuído, orientado a eventos, para receber notificações de agravos (dengue, chikungunya, síndrome gripal) de várias unidades de saúde e agregá-las por região e semana epidemiológica em painéis quase em tempo real.

> **Disciplina:** Engenharia de Sistemas Distribuídos (2026.2), UFPB
> **Entrega atual:** Projeto 03 (11/12/2026), código funcional com testes e documentação final, entregue.
> **Status:** o Docker Compose sobe o Gateway (Kong, com JWT, ACL e rate limiting), o Serviço de Ingestão, o Serviço de Alertas e a infraestrutura (RabbitMQ com filas, retry e DLQ; PostgreSQL e Redis). O simulador de unidades e o contrato da notificação estão implementados, e há testes de integração (T2, T4, T5, T8, T9 e T11), de resiliência (T3), de carga (T1, T6 e T7) e de cache (T10), com resultados de T1 a T11 em [docs/testes/resultados.md](docs/testes/resultados.md). O Serviço de Agregação grava os casos de forma idempotente e mantém as Materialized Views por bairro e município (refresh concorrente a cada 3 s), e o Serviço de Consulta expõe as leituras com cache-aside no Redis.
> **Stack:** veja [docs/stack.md](docs/stack.md) para tecnologias configuradas e instruções locais.
> **Documentação:** o índice está em [docs/README.md](docs/README.md). A entrega anterior ([entrega-2.2.md](docs/entrega-2/entrega-2.2.md)) é um registro histórico do Projeto 02.

Todos os dados usados no projeto são **sintéticos**. Nenhuma informação real de pacientes é usada.

## Equipe

| Integrante |
|---|
| Ana Clara Ferreira Epaminondas |
| Gleice Heloise de Araujo Silva |
| Icaro Oliveira de Andrade Fernandes Velasquez Solis |
| João Victor Dias Gonçalves |
| Mateus Fonseca Ferreira e Silva |

## Problema

As notificações de agravos chegam de muitas unidades de saúde e são consolidadas com atraso, o que retarda a detecção de surtos. Em epidemias, o volume de notificações dispara justamente quando o sistema mais precisa responder.

O AlertaSUS recebe as notificações em tempo quase real, separa o recebimento do processamento e agrega os casos por região e semana epidemiológica.

## Solução proposta

Arquitetura de microsserviços orientada a eventos, com escrita e leitura separadas (CQRS).

| Componente | Responsabilidade |
|---|---|
| **API Gateway** | Autentica as unidades (JWT) e aplica rate limiting por unidade |
| **Serviço de Ingestão** | Valida a notificação, garante idempotência pelo ID da notificação e publica o evento no broker |
| **Serviço de Agregação** | Consome os eventos e atualiza as Materialized Views por município, bairro e semana epidemiológica |
| **Serviço de Alertas** | Assina o mesmo tópico (fan-out) e dispara alerta quando uma região passa de um limiar configurável |
| **Serviço de Consulta + Painel** | Consulta casos e alertas, usa Redis com TTL de 5 s e alimenta o painel |
| **Simulador de unidades de saúde** | Gera notificações sintéticas para demo e testes de carga |

### Visão geral da arquitetura (resumo)

```mermaid
flowchart LR
    SIM[Simulador de unidades] -->|HTTP + JWT| GW[API Gateway]
    GW --> ING[Serviço de Ingestão]
    ING -->|evento| EX{{RabbitMQ<br/>fanout exchange}}
    EX --> QA[(fila agregação)]
    EX --> QL[(fila alertas)]
    QA --> AGG[Serviço de Agregação]
    QL --> ALR[Serviço de Alertas]
    QA -. falha definitiva .-> DLQ[(DLQ)]
    QL -. falha definitiva .-> DLQ
    AGG --> PG[(PostgreSQL<br/>Materialized Views)]
    ALR --> PG
    CON[Serviço de Consulta] --> RD[(Redis cache)]
    CON --> PG
    GW --> CON
    PAINEL[Painel] --> GW
```

Este diagrama é um resumo do fluxo. Os diagramas C4 (níveis 1 e 2) estão em [`docs/c4/`](docs/c4/) e consolidados na [seção 2.1 do `docs/entrega-3/entrega-3.md`](docs/entrega-3/entrega-3.md); eles detalham a observabilidade por Prometheus e Grafana já incluída no Compose. Os ADRs estão em [`docs/adr/`](docs/adr/).

## Padrões arquiteturais e áreas técnicas

São cinco padrões da Seção 5 do enunciado, cobrindo quatro áreas. O mínimo exigido é de 3 padrões e 2 áreas.

| Padrão | Área | Aplicação no projeto |
|---|---|---|
| Queues, PubSub e Messaging Fanout | Escalabilidade | Um evento de notificação alimenta Agregação e Alertas de forma independente |
| Materialized View | Desempenho | Contagens pré-agregadas por região e semana para o painel |
| CQRS | Desempenho | Ingestão (escrita) separada da consulta (leitura) |
| Retry Pattern e DLQ | Confiabilidade | Reprocessamento de falhas transitórias; mensagens inválidas vão para a DLQ |
| API Gateway (autenticação, rate limiting) | Segurança | Uma unidade com excesso de envios não degrada as demais |

## Tecnologias

| Camada | Tecnologia | Situação |
|---|---|---|
| Serviços | Python 3.12 com FastAPI | Ingestão, Agregação, Alertas e Consulta implementados |
| Mensageria | RabbitMQ 3.13 (fanout exchange e DLQ nativas) | Topologia com fila, retry e DLQ por consumidor ([ADR 0007](docs/adr/0007-topologia-retry-dlq.md)) |
| Dados | PostgreSQL 16 (Materialized Views) e Redis 7 (cache de consultas) | Dados e views implementados pela Frente 3; cache-aside da Consulta implementado pela Frente 4 |
| Gateway | Kong 3.9.5 em modo DB-less ([ADR 0005](docs/adr/0005-api-gateway-kong.md)) | No Compose (JWT, ACL, rate limiting e métricas) |
| Painel e observabilidade | Grafana e Prometheus | Provisionados no Compose |
| Infra e CI | Docker Compose e GitHub Actions | Em uso |
| Testes de carga e resiliência | k6 e Python | Scripts T1 e T6 em `tests/load/`; T3 (zero perda) em `tests/resilience/` |

Versões, justificativas e a situação de cada item da arquitetura estão em [docs/stack.md](docs/stack.md).

## Critérios de sucesso e plano de testes

| Critério | Meta | Teste que valida |
|---|---|---|
| Vazão de ingestão | ≥ 500 notificações/s com p95 da API < 200 ms | Carga progressiva com k6 |
| Atraso fim a fim (notificação → painel) | p95 ≤ 10 s | Timestamps de envio vs. atualização da view |
| Zero perda de mensagens | Contagem agregada = total enviado | Resiliência: derrubar o Serviço de Agregação durante a carga |
| Idempotência | Reenvio não duplica casos | Integração: mesma notificação enviada 3 vezes |
| Tratamento de inválidas | 100% das inválidas na DLQ | Integração com payloads malformados |
| Isolamento por unidade | Excesso recebe HTTP 429; demais mantêm p95 | Carga com uma unidade abusiva |
| Leitura do painel | p95 < 100 ms sob carga | k6 nas consultas durante a ingestão |

## Cronograma

| Entrega | Conteúdo | Data | Status |
|---|---|---|---|
| Projeto 01 | Grupo, tema, proposta escrita e repositório com README inicial | 09/10/2026 | Entregue |
| Projeto 02 | C4 (níveis 1 e 2), ADRs iniciais, stack, padrões, Docker Compose + CI, divisão de tarefas | 06/11/2026 | Entregue |
| Projeto 03 | Código funcional com testes, documentação final, resultados de testes, apresentação | 11/12/2026 | Entregue |

## Documentação

| Documento | Conteúdo |
|---|---|
| [`docs/entrega-3/entrega-3.md`](docs/entrega-3/entrega-3.md) | **Ponto de partida do Projeto 03.** Documento consolidado: arquitetura implementada, os cinco padrões e como são demonstrados, ADRs, testes T1–T11, observabilidade, segurança, divisão do trabalho e limitações |
| [`docs/adr/`](docs/adr/) | ADRs 0001 a 0011 em arquivos individuais, com contexto, alternativas, consequências e relação com a implementação |
| [`docs/c4/`](docs/c4/) | Diagramas C4 níveis 1 (contexto) e 2 (containers), atualizados com tudo o que foi implementado |
| [`docs/trade-offs.md`](docs/trade-offs.md) | Tabela consolidada das decisões: ganho, custo e quando mudaríamos |
| [`docs/testes/plano.md`](docs/testes/plano.md) | Plano de testes: metas, ferramentas e forma de execução de T1 a T11 |
| [`docs/testes/resultados.md`](docs/testes/resultados.md) | Resultados de T1 a T11 (carga, resiliência e integração): meta, resultado, análise e link para a saída bruta |
| [`docs/testes/dados/`](docs/testes/dados/) | Saídas brutas de cada execução, com, em geral, o comando e a data (alguns também registram a máquina), e capturas dos painéis do Grafana |
| [`tests/README.md`](tests/README.md) | Como executar cada teste de integração, carga (k6) e resiliência |
| [`docs/contratos/`](docs/contratos/) | Contrato da notificação: API de envio, evento no RabbitMQ e obrigações dos consumidores |
| [`docs/stack.md`](docs/stack.md) | Stack configurado, portas, dependências e situação de cada item da arquitetura |
| [`services/ingestion/`](services/ingestion/README.md), [`services/aggregation/`](services/aggregation/README.md), [`services/alerts/`](services/alerts/README.md) | READMEs dos serviços: endpoints, configuração, fluxo e métricas |
| [`infra/rabbitmq/`](infra/rabbitmq/README.md) | Topologia do RabbitMQ: exchange, filas, retry e DLQ |
| [`simulator/`](simulator/README.md) | Simulador de unidades de saúde: cenários e opções |
| [`docs/entrega-2/entrega-2.2.md`](docs/entrega-2/entrega-2.2.md) | Registro histórico do Projeto 02: C4, ADRs, stack, padrões, setup, divisão de responsabilidades e uso de IA |

## Como executar

### Pré-requisitos

- [Docker](https://docs.docker.com/get-docker/) com [Compose v2](https://docs.docker.com/compose/install/)
- Python 3.12, só para o script que gera os tokens do Gateway
- `curl`, para testar a API manualmente

### Subir o ambiente

Na raiz do repositório, crie o `.env` a partir do exemplo:

```bash
cp .env.example .env
```

**Troque os segredos do `.env`:** os valores que começam com `troque-...` (`JWT_SEGREDO_MESTRE`, `RABBITMQ_PASS`, `POSTGRES_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`) são só exemplos e precisam ser substituídos; o script de tokens recusa o `JWT_SEGREDO_MESTRE` de exemplo. O `GRAFANA_ADMIN_USER` (padrão `admin`) pode ficar como está. Para gerar um valor aleatório:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Gere a configuração do Gateway e os tokens das unidades:

```bash
python3 scripts/gerar_tokens.py
```

O script cria `gateway/kong.yml` (consumers, plugins e segredos derivados de `JWT_SEGREDO_MESTRE`) e `gateway/tokens.json` (um JWT por unidade e um para o painel). Os dois contêm segredos e **não devem ser commitados** (já estão no `.gitignore`). Sem eles o Kong não sobe (o Compose acusa que o arquivo não existe).

O Grafana consulta a API pelo Gateway com o token do consumer `painel` (datasource Infinity "Consulta", [ADR 0010](docs/adr/0010-fonte-dados-grafana.md)). Copie esse token de `gateway/tokens.json` para o `GRAFANA_QUERY_TOKEN` do `.env`:

```bash
sed -i "s|^GRAFANA_QUERY_TOKEN=.*|GRAFANA_QUERY_TOKEN=$(python3 -c "import json; print(json.load(open('gateway/tokens.json'))['painel'])")|" .env
```

Sem esse passo, o painel Vigilância mostra erro 401. O teste de saúde ("Save & test") do datasource "Consulta" no Grafana diz OK mesmo com o token errado, então ele não serve de diagnóstico.

Suba os containers e espere ficarem saudáveis:

```bash
docker compose up -d --build --wait
```

Os tokens expiram em 30 dias (`--validade-dias`). Antes de uma demonstração, com o ambiente no ar, regenere-os, reinicie o Kong para ele reler o `kong.yml` e atualize o token do Grafana. O `docker compose up -d grafana` recria o contêiner e relê o `.env`; o `restart` não relê:

```bash
python3 scripts/gerar_tokens.py
docker compose restart kong
sed -i "s|^GRAFANA_QUERY_TOKEN=.*|GRAFANA_QUERY_TOKEN=$(python3 -c "import json; print(json.load(open('gateway/tokens.json'))['painel'])")|" .env
docker compose up -d grafana
```

### Enviar uma notificação

Todo o tráfego entra pelo Gateway, na porta 8000. Pegue o token de uma unidade em `gateway/tokens.json`:

```bash
TOKEN=$(python3 -c "import json; print(json.load(open('gateway/tokens.json'))['unidade-001'])")
```

Envie a notificação de exemplo:

```bash
curl -i -X POST http://localhost:8000/api/v1/notificacoes \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "notificacao_id": "3f1c9a2e-5b7d-4e8a-9c1f-2a6b8d4e0f11",
        "agravo": "dengue",
        "municipio_ibge": "2507507",
        "bairro": "Mangabeira",
        "data_inicio_sintomas": "2026-11-15",
        "data_notificacao": "2026-11-17",
        "enviado_em": "2026-11-17T14:03:12.123Z"
      }'
```

A resposta é `202`. Sem token ou com token inválido, é `401`. Se o RabbitMQ estiver fora do ar, a Ingestão responde `503` de propósito, para a unidade reenviar em vez de a notificação se perder. As filas ligadas à exchange `notificacoes` são criadas pelo serviço `rabbitmq-topologia` antes de a Ingestão subir ([ADR 0007](docs/adr/0007-topologia-retry-dlq.md)).

### Consultar os casos por semana

A leitura também passa pelo Gateway. O token do consumer `painel` dá acesso às rotas de consulta:

```bash
TOKEN_PAINEL=$(python3 -c "import json; print(json.load(open('gateway/tokens.json'))['painel'])")
curl -s http://localhost:8000/api/v1/casos/semanal -H "Authorization: Bearer $TOKEN_PAINEL"
```

### Ver os alertas disparados

O cenário `surto` do simulador (abaixo) concentra casos de dengue em Mangabeira e dispara um alerta quando a região atinge o limiar (50, por padrão). Para ver os alertas:

```bash
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT * FROM alertas ORDER BY disparado_em DESC"'
```

Na interface do RabbitMQ, as filas `alertas.dlq` e `agregacao.dlq` guardam as mensagens que não puderam ser processadas, com o motivo no cabeçalho `x-motivo`. Os limiares, o retry e a DLQ estão descritos no [README do Serviço de Alertas](services/alerts/README.md).

### Simulador de unidades

O simulador fica no perfil `demo`, passa pelo Gateway e usa os tokens de `gateway/tokens.json`. O `command` do compose já traz um cenário padrão (`normal`, 10 notificações/s por 30 s):

```bash
docker compose --profile demo run --rm simulator
```

Para outro cenário, informe sempre `--tokens`, pois os argumentos substituem o `command` padrão:

```bash
docker compose --profile demo run --rm simulator --tokens /gateway/tokens.json --cenario surto --taxa 20 --duracao 120
```

### Portas no host

| Serviço | Porta | Descrição |
|---|---|---|
| Gateway (Kong) | 8000 | Única entrada da API (JWT e rate limiting) |
| RabbitMQ | 15672 | Management UI |
| Grafana | 3000 | Painéis Vigilância e Técnico, em [http://localhost:3000](http://localhost:3000), com o `GRAFANA_ADMIN_USER` e o `GRAFANA_ADMIN_PASSWORD` do `.env`. Publicado só em `127.0.0.1` |

As demais portas (Ingestão, Agregação, Alertas, Consulta, AMQP, PostgreSQL, Redis, métricas do Kong) ficam só na rede interna do Compose.

O `docker-compose.dev.yml` re-publica portas internas (5672, 5432, 6379, a Ingestão direta em 8001 e o `/ready` e `/metrics` da Agregação em 8002 e do Serviço de Alertas em 8003, além da Consulta direta em 8004) para depuração e testes. **Não use na demonstração:** a porta 8001 acessa a Ingestão sem o Gateway e permite falsificar o cabeçalho `X-Consumer-Username`.

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
```

### Interface do RabbitMQ

Acesse [http://localhost:15672](http://localhost:15672/) no navegador, com o `RABBITMQ_USER` e o `RABBITMQ_PASS` definidos no `.env`.

### Rodar os testes

Os testes de integração (T4, T5, T8 e T9), de resiliência (T3, que derruba um contêiner durante a carga) e de carga (T1, T6 e T7, com k6) ficam em `tests/`; T2 e T11 rodam no workflow `testes-agregacao.yml` do GitHub Actions e T10 verifica o cache da Consulta. Os comandos estão em [`tests/README.md`](tests/README.md); os do T7 e do T10 estão em [`docs/testes/plano.md`](docs/testes/plano.md).

Os testes unitários de cada serviço rodam localmente com um ambiente virtual:

```bash
python3 -m venv .venv
source .venv/bin/activate

cd services/ingestion      # ou services/aggregation, services/alerts, services/query
pip install -r requirements.txt
ruff check .
pytest -q
```

### Derrubar o ambiente

```bash
docker compose down        # para os containers, preserva os dados do Postgres
docker compose down -v     # para os containers e apaga também o volume (zera o banco)
```

### Estrutura de pastas (relevante para execução)

```text
alertasus/
├── docker-compose.yml           # 10 serviços de longa duração + rabbitmq-topologia (execução única) + simulador (perfil demo)
├── docker-compose.dev.yml       # portas internas para depuração (não usar na demonstração)
├── .env.example                 # modelo do .env (segredos não versionados)
├── gateway/                     # kong.yml e tokens.json gerados (não versionados)
├── infra/                       # rabbitmq (topologia), prometheus e grafana

├── scripts/gerar_tokens.py      # gera kong.yml e os JWT das unidades
├── .github/workflows/ci.yml     # pipeline de CI
├── services/
│   ├── ingestion/               # cada serviço é independente
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   ├── app/main.py
│   │   └── tests/
│   ├── aggregation/
│   ├── alerts/
│   └── query/
├── simulator/                   # simulador de unidades de saúde (dados sintéticos)
├── tests/
│   ├── integration/             # testes contra o ambiente do Compose
│   ├── load/                    # scripts k6
│   └── resilience/              # T3: derruba contêineres durante a carga
└── docs/
    ├── c4/                      # diagramas C4 níveis 1 e 2
    ├── adr/                     # ADRs, um arquivo por decisão
    ├── contratos/               # contrato da notificação e esquemas JSON
    ├── entrega-2/               # documentação consolidada do Projeto 02
    ├── entrega-3/               # documento consolidado do Projeto 03
    ├── testes/plano.md          # plano de testes (T1 a T11)
    ├── testes/resultados.md     # resultados de T1 a T11
    ├── testes/dados/            # saídas brutas e capturas dos painéis
    ├── stack.md                 # stack configurado e situação dos itens
    └── trade-offs.md            # decisões: ganho, custo e quando mudaríamos
```

## Ferramentas de IA utilizadas

Esta seção é atualizada a cada entrega.

**Projeto 01**

- **Ferramenta:** Claude Code (Anthropic).
- **Onde atuou:** redação deste README e criação do repositório. O texto foi montado a partir da proposta escrita pela equipe e do enunciado do projeto.
- **Como foi orientada:** recebeu o PDF do enunciado e o documento da proposta do grupo, com a instrução de criar o repositório com o README inicial do Projeto 01.
- **Avaliação:** o conteúdo técnico (problema, arquitetura, padrões, tecnologias e critérios) foi definido pela equipe na proposta; a IA reorganizou esse material no formato de README e esboçou o diagrama preliminar em Mermaid. O diagrama preliminar serviu como ponto de partida e foi substituído pelos diagramas C4 do Projeto 02.

**Projeto 02**

O grupo usou Claude Code (Anthropic) e GitHub Copilot, conforme a disponibilidade de cada integrante. A IA atuou como assistente de pesquisa, redação, geração de estruturas iniciais e diagnóstico de problemas, sem substituir as decisões da equipe, a leitura do código ou a validação do ambiente.

| Frente de trabalho | Onde a IA atuou | Revisão e validação do grupo |
|---|---|---|
| Documentação | Organização do conteúdo da entrega, padronização de títulos, tabelas, listas e explicações técnicas | Conferência contra o enunciado, o README, o Compose e os arquivos versionados |
| Docker Compose | Estrutura inicial para RabbitMQ, PostgreSQL, Redis e os quatro serviços | Revisão das imagens, portas, volumes, rede, variáveis de ambiente e dependências |
| Microsserviços | Esqueletos FastAPI, endpoints básicos e estrutura inicial de testes | Execução dos serviços, conferência dos endpoints de health check e revisão dos arquivos de cada serviço |
| Integração contínua | Estrutura do workflow com matriz para `ingestion`, `aggregation`, `alerts` e `query` | Verificação de `ruff`, `pytest`, `docker compose config -q` e compatibilidade com o repositório |
| Arquitetura C4 | Sugestões de organização textual e de representação dos componentes e fluxos | Revisão dos níveis de contexto e containers, incluindo a distinção entre componentes implementados e planejados |
| Stack tecnológico | Descrição das tecnologias, versões, responsabilidades e comandos locais | Conferência dos `requirements.txt`, Dockerfiles, imagens e configuração efetiva do Compose |
| Diagnóstico do ambiente | Sugestões para problemas como `externally-managed-environment` no Linux | Escolha entre `venv` e execução via Docker, seguida de testes no ambiente local |

- **Como foi orientada:** recebeu o enunciado, a proposta do grupo e o estado do repositório, com pedidos para:
  - transformar a proposta da equipe em documentação Markdown organizada;
  - criar uma configuração inicial executável para os serviços e suas dependências;
  - explicar a finalidade de healthchecks, `depends_on`, redes internas e volumes;
  - estruturar uma matriz de lint e testes no GitHub Actions;
  - revisar inconsistências entre a arquitetura proposta e o que realmente está implementado;
  - sugerir correções para erros de instalação e execução sem alterar as decisões técnicas sem aprovação do grupo.
- **Avaliação:** o uso de IA reduziu o tempo gasto em tarefas repetitivas, como boilerplate, formatação, documentação inicial e configuração de CI. Também ajudou a identificar pontos que precisavam ser documentados, como a diferença entre arquitetura-alvo e funcionalidades já implementadas.
- **O que precisou ser corrigido:** as sugestões não foram aceitas automaticamente. O grupo revisou manualmente nomes de serviços e hostnames internos (que não podem ser substituídos por `localhost` entre containers), portas publicadas e internas, comandos dos healthchecks, dependências `service_healthy`, imagens, versões e dependências Python, sintaxe do Mermaid e coerência dos diagramas C4.
- **Limitações:** a IA pode propor configurações plausíveis, mas incorretas para a versão de uma imagem, para a rede local ou para o estado real do código. Nenhuma saída de IA foi considerada evidência suficiente sem confronto com os arquivos e a execução do projeto. A equipe manteve a responsabilidade por contexto, seleção de alternativas, revisão, testes, ajustes finais e decisões arquiteturais.

Mais detalhes do Projeto 02 na seção 7 do [`docs/entrega-2/entrega-2.2.md`](docs/entrega-2/entrega-2.2.md#7-ferramentas-de-ia-utilizadas).

**Projeto 03**

Cada integrante registra abaixo o uso de IA na sua frente de trabalho, nos quatro itens exigidos pelo enunciado: ferramentas, onde atuaram, como foram orientadas e avaliação honesta.

### Frente 1 — Ana Clara: contrato, Ingestão e simulador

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

### Frente 2 — Mateus: mensageria, confiabilidade e Alertas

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

### Frente 3 — João Victor: dados, Agregação e Materialized Views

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

### Frente 4 — Gleice: Consulta, cache e observabilidade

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

### Frente 5 — Icaro: Gateway, segurança e CI

- **Ferramentas:** Claude Code (aplicativo desktop), com o modelo Claude Opus 5.5 como agente orquestrador e subagentes com Claude Sonnet 5.5.
- **Onde atuou:**
  - geração de código: `scripts/gerar_tokens.py`, o serviço `kong` no Compose, o `.env.example`, o `docker-compose.dev.yml` e os jobs de CI `integracao` e `seguranca`;
  - testes: o T8 em pytest, o T6 em k6 e os testes unitários do gerador de tokens;
  - pesquisa na documentação oficial do Kong e no código-fonte, para definir a versão da imagem e os plugins da edição aberta;
  - execução e diagnóstico dos testes manuais e de carga;
  - redação: a seção "Como executar", a relação do [ADR 0005](docs/adr/0005-api-gateway-kong.md) com a implementação e a atualização de stack, C4 e contrato.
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
