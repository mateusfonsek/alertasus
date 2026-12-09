# Resultados dos testes

Este registro preserva apenas resultados reais já disponíveis no repositório.
Não são inferidos resultados para testes não executados.

## Frente 4

Máquina desta execução: Linux Mint 22.3, kernel 6.8.0-110-generic, Docker Engine
29.1.3. Commit base: `37cb1cc`; as verificações abaixo incluem alterações ainda
não commitadas no worktree.

| Teste | Resultado | Evidência |
|---|---|---|
| T1 — vazão de ingestão, 1 worker | Não aprovado: 500/s configurados no patamar, p95 1,75 s, 81,64% checks no patamar; 27,92% falhas HTTP na execução completa | [`t1-ingestao.txt`](dados/t1-ingestao.txt), [`t1-maquina.txt`](dados/t1-maquina.txt) |
| T1 — vazão de ingestão, 4 workers | Não aprovado: p95 336,75 ms no patamar, 99,94% checks no patamar, 0,42% falhas HTTP na execução completa | [`t1-ingestao-4-workers.txt`](dados/t1-ingestao-4-workers.txt), [`t1-maquina.txt`](dados/t1-maquina.txt) |
| T1 — 4 workers sem access log por requisição | Parcial: patamar em 497,43 req/s, p95 165,92 ms e 99,98% checks; melhora de latência, mas vazão abaixo de 500 req/s | [`t1-ingestao-4-workers-sem-access-log.txt`](dados/t1-ingestao-4-workers-sem-access-log.txt) |
| T1 — repetição isolada após drenagem | Não aprovado: patamar com 56.924 aceitas/120 s (474,37/s), p95 868,08 ms e 99,77% checks; 8.514 iterações descartadas e 244 falhas na execução completa; código 99 | [`t1-isolado-apos-drenagem.txt`](dados/t1-isolado-apos-drenagem.txt) |
| T1 + T7 — execução concorrente após ajustes | Não aprovado: T1 aceitou 51.244 notificações no patamar (427,03/s), p95 2,35 s e 97,29% checks; T7 reportou 65,02 req/s e p95 9,28 s | [`t1-t7-concorrente-otimizado-t1.txt`](dados/t1-t7-concorrente-otimizado-t1.txt), [`t1-t7-concorrente-otimizado-t7.txt`](dados/t1-t7-concorrente-otimizado-t7.txt) |
| T3 — zero perda, Alertas | Aprovado: 12000/12000 respostas `202`, 12000 gravadas em `alertas_processadas`, 4979 retidas no pico, 0 perdidas | [`t3-zero-perda-alertas-atual.txt`](dados/t3-zero-perda-alertas-atual.txt) |
| T3 — zero perda, Agregação | Aprovado: 12000/12000 respostas `202`, 12000 gravadas em `casos`, 5466 retidas no pico, 0 perdidas | [`t3-zero-perda-agregacao.txt`](dados/t3-zero-perda-agregacao.txt) |
| Testes unitários da Consulta | 21 testes passaram após a auditoria de 2026-12-08; 1 aviso de depreciação Starlette | Imagem Docker de validação, construída com o código do worktree |
| T7 — leitura isolada via Gateway | Aprovado após a carga conjunta: 99,81 req/s por 60 s; p95 8,45 ms; checks 100%; 12 iterações descartadas | [`t7-isolado-apos-concorrencia.txt`](dados/t7-isolado-apos-concorrencia.txt) |
| T7 — leitura simultânea com T1 | Não aprovado: 4503 requisições em 69,3 s; 65,02 req/s reportados, p95 9,28 s, 99,17% checks, 37 falhas e 1498 iterações descartadas | [`t1-t7-concorrente-otimizado-t7.txt`](dados/t1-t7-concorrente-otimizado-t7.txt) |
| T10 — cache-aside | Aprovado em 10 s: 100% dos checks, zero falhas HTTP, p95 1,54 ms | [`t10-cache-aside-atual.txt`](dados/t10-cache-aside-atual.txt) |
| T10 — fallback sem Redis | Aprovado: resposta HTTP 200 com `X-Cache: MISS`; `/ready` voltou a indicar PostgreSQL e Redis prontos após restauração | [`t10-fallback-redis-atual.txt`](dados/t10-fallback-redis-atual.txt) |
| Grafana → Kong → Consulta | Aprovado: os 3 painéis consultaram a API; a validação visual confirmou casos semanais e ranking; não havia alertas no período capturado | [`grafana-infinity-kong.txt`](dados/grafana-infinity-kong.txt), [`grafana-vigilancia.png`](dados/grafana-vigilancia.png), [`grafana-tecnico.png`](dados/grafana-tecnico.png) |

### Execução atual — 08/12/2026

Validação final das imagens da Ingestão e da Consulta:

```text
docker build -t alertasus-ingestion:audit services/ingestion
docker run --rm alertasus-ingestion:audit python -m pytest -q /app/tests
docker run --rm alertasus-ingestion:audit ruff check /app/app /app/tests
docker build -t alertasus-query:validation services/query
docker run --rm alertasus-query:validation python -m pytest -q /app/tests
docker run --rm alertasus-query:validation ruff check /app/app /app/tests
```

Resultado real:

```text
Ingestão: 57 passed, 2 skipped, 1 warning
Consulta: 21 passed, 1 warning
All checks passed!
```

`docker compose --env-file .env.example config -q`, `promtool check config`,
validação JSON dos dois dashboards e `git diff --check` também passaram. O
Compose foi aplicado somente à Ingestão, Consulta e Grafana usando as
credenciais lidas dos containers ativos, sem exibi-las nem recriar PostgreSQL,
RabbitMQ ou os consumidores. A Ingestão e a Consulta ficaram saudáveis; Grafana
respondeu `/api/health` com 200 e publica `3000` apenas em `127.0.0.1`. Os seis
targets do Prometheus ficaram `up`. Não foi criado `.env` local. As capturas dos
dashboards estão em `docs/testes/dados/`.

O teste real pós-merge confirmou:

- T1 pelo Kong com 50 JWTs: no patamar de 500/s, p95 de 1,75 s e 81,64%
  de checks; na execução completa houve 128137 requisições, 27,92% de falhas
  HTTP e 5358 iterações descartadas. A meta não foi atingida.
- T1 repetido com a Ingestão em quatro processos Uvicorn: p95 de 336,75 ms no
  patamar, 99,94% checks no patamar e 0,42% falhas HTTP. Melhorou muito a
  confiabilidade, mas ainda não atingiu o p95 menor que 200 ms.
- T1 após reduzir logs por requisição: no patamar, 59.691 requisições em 120 s
  (497,43 req/s), p95 165,92 ms e 99,98% checks; os limiares de p95/checks do
  script passaram. A execução completa teve 132.627 requisições, 132.351
  respostas aceitas, 276 falhas HTTP (0,20%) e 869 iterações descartadas.
  Nos logs do Kong: 253 respostas `429` e 23 `502`. A configuração limita
  cada consumer de unidade a 20 req/s, compatível com os `429`; a origem dos
  `502` não foi isolada.
  O container da Ingestão foi reconstruído com quatro workers e
  `--no-access-log`; a notificação aceita já é logada em `DEBUG`, e a
  verificação posterior não encontrou linhas de access log nem de sucesso por
  requisição. A meta total do T1 continua **não aprovada**, pois a vazão
  observada no patamar ficou abaixo de 500 req/s.
- T3 com o consumidor Agregação parado por 60 s: 12000 respostas `202`,
  máximo de 5466 mensagens na fila e 12000 linhas gravadas em `casos`, sem
  perdas. T3 com os Alertas parado: 12000 respostas `202`, máximo de 4979
  mensagens na fila e 12000 linhas em `alertas_processadas`, sem perdas.
- T7 isolado via Kong: 5989 requisições em 60 s (99,81 req/s), 100% checks,
  zero falhas HTTP, p95 de 5,01 ms e 12 iterações descartadas (0,2%). A taxa
  efetiva superou o limite de 99 req/s do script. O teste usa `casos/semanal`
  e os dados reais das views da Frente 3.
- T7 simultâneo com T1: 5913 requisições em 120 s (49,27 req/s), checks 99,22%,
  46 falhas HTTP, 87 iterações descartadas e p95 de 30,03 ms. p95 e checks
  atenderam aos respectivos limites, mas a taxa configurada de 100 req/s não
  foi entregue; portanto, o cenário simultâneo não é aprovado.
- T10 em 10 s: 4217 iterações, 8434 requisições, 12651/12651 checks, zero
  falhas HTTP e p95 de 1,54 ms. Cada iteração confirmou primeira resposta e
  segunda resposta `HIT`.
- Redis interrompido: consulta de alertas respondeu `200` com `X-Cache: MISS`
  pelo PostgreSQL; após reiniciar Redis, `/ready` respondeu `200` com ambas as
  dependências prontas.
- Grafana foi atualizado para 11.6.11 e carregou Infinity 4.1.8. O dashboard
  Vigilância consultou semanal, ranking e alertas pelo Kong e recebeu um frame
  em cada painel. A inspeção visual confirmou os três painéis renderizados; o
  painel semanal agrupa as linhas por `semana` e soma `total` (4.514 casos na
  semana 2026-49 durante esta validação). O `promtool check config` também
  aprovou a configuração ativa.
- O teste de fallback encontrou e reproduziu um erro de serialização de
  `datetime` na resposta do PostgreSQL. A Consulta agora aplica
  `jsonable_encoder` antes de responder e cachear; o teste de regressão foi
  acrescentado. A suíte final tem 21 testes aprovados.

### Execuções adicionais de T1/T7 após a atualização — 08/12/2026

Na execução conjunta sincronizada, o T1 aceitou 51.244 notificações durante os
120 s do patamar (427,03/s), com p95 de 2.347 ms e 97,29% de checks. O T7
registrou 4.503 requisições em 69,3 s (65,02 req/s reportados), p95 de 9,28 s,
99,17% de checks, 37 falhas HTTP e 1.498 iterações descartadas. Os dois k6
terminaram com código 99; portanto, a execução conjunta não atingiu os
critérios.

Depois que as filas RabbitMQ drenaram a zero, o T7 isolado passou: 5.989
requisições em 60 s (99,81 req/s), p95 de 8,45 ms, checks 100%, zero falhas e
12 iterações descartadas (0,2%), código de saída 0. A métrica de erros Redis
da Consulta permaneceu em 494 durante esse teste isolado enquanto os hits
aumentaram; não houve novos erros de cache observados nesse intervalo.

Na janela que inclui a execução conjunta, os logs da Ingestão registraram 619
timeouts nas confirmações de publicação do RabbitMQ, e a Consulta registrou
494 timeouts de conexão/leitura Redis. Não houve registro de fechamento
prematuro de upstream do Kong nessa janela e a métrica de respostas 502 estava
em zero. As contagens de logs e métricas abrangem a janela de observação e não
devem ser atribuídas integralmente a uma única execução de carga.

### Repetição isolada de T1 — 08/12/2026

Executada sem T7, após verificar que as filas RabbitMQ estavam vazias. O
patamar de 120 s registrou 57.058 requisições (475,48 req/s), 56.924 respostas
aceitas (474,37/s), p95 de 868,08 ms e 99,765% de checks. O limite de 60.000
aceitas no patamar não foi atingido; o limite de p95 <200 ms também falhou.
Na execução completa: 126.773 requisições, 126.529 aceitas, 244 falhas
(0,19%), 8.514 iterações descartadas e código de saída 99.

Durante a janela, os logs da Ingestão registraram 134 `TimeoutError` ao
aguardar confirmações de publicação do RabbitMQ. Uma consulta Prometheus
ancorada ao período estimou p95 de 694 ms para
`alertasus_publicacao_duracao_segundos`; as métricas do Kong estimaram
aproximadamente 143 respostas 503 e 15 respostas 502, sem 429. O k6 registrou
96 falhas de transporte (`EOF`/conexão ociosa fechada). O valor p95 do
confirmador está próximo do p95 HTTP, indicando que a espera pelo broker é o
principal componente observado da latência; a origem do atraso dentro do
broker/ambiente ainda não foi isolada.

Após a execução, as filas chegaram a 56.477 mensagens prontas em `alertas` e
37.449 em `agregacao`; as medições seguintes confirmaram que as filas
esvaziaram naturalmente (`rabbitmq_queue_messages` voltou a zero). Não foi
feito purge. `rabbitmq-diagnostics -q check_local_alarms` informou que não
havia alarmes locais após a carga; isso não comprova ausência de pressão
durante o teste. A saída bruta do k6 registra código 99 e é a fonte de verdade
para os limiares: os campos `thresholds` do arquivo JSON exportado são
inconsistentes com esses valores e não foram usados para declarar aprovação.

## Testes existentes de outras equipes

Saídas brutas já versionadas:

- T3: `docs/testes/dados/t3-zero-perda-alertas.txt`
- T3: `docs/testes/dados/t3-zero-perda-broker.txt`
- T5 e T9: `docs/testes/dados/t5-t9-integracao.txt`
- T6: `docs/testes/dados/t6-isolamento.txt`,
  `docs/testes/dados/t6-isolamento.json`,
  `docs/testes/dados/t6-linha-de-base.txt`,
  `docs/testes/dados/t6-linha-de-base.json`,
  `docs/testes/dados/t6-kong-metrics-429.txt`
- T8: `docs/testes/dados/t8-autenticacao.txt`
- T9: `docs/testes/dados/t9-surto-simulador.txt`

Testes sem confirmação oficial nesta alteração: T1 já possui execução não
aprovada registrada nesta auditoria. T2, T4 no banco, T7 e T10 têm execuções
registradas abaixo; T11 tem resultado da Frente 3.

## Consolidação da frente de testes

| Teste | Meta | Situação nesta auditoria | Evidência |
|---|---|---|---|
| T1 | ≥500 req/s e p95 <200 ms | **Não aprovado**: repetição isolada após drenagem entregou 474,37 aceitas/s e p95 868,08 ms no patamar; 99,765% checks. Houve 134 timeouts de confirmação RabbitMQ na janela | `docs/testes/dados/t1-isolado-apos-drenagem.txt` |
| T2 | p95 do atraso ≤10 s | **Aprovado**: p95 de 5,74 s (SQL: 5,60 s), 120018 casos durante a carga do T1 | `docs/testes/dados/t2-atraso-fim-a-fim.txt`, `t2-carga-k6.json` |
| T3 | contagem gravada igual ao total aceito | **Aprovado para Alertas e Agregação**: 12000 aceitas e 12000 gravadas em cada | `docs/testes/dados/t3-zero-perda-alertas-atual.txt`, `t3-zero-perda-agregacao.txt` |
| T4 | reenvio não duplica | **Aprovado** no broker e no banco (modos direto e Gateway) | `docs/testes/dados/t4-t5-agregacao-integracao.txt` |
| T5 | inválidas 100% na DLQ | Evidência existente para as duas DLQs | `docs/testes/dados/t5-t9-integracao.txt` (Alertas) e `t4-t5-agregacao-integracao.txt` (Agregação) |
| T6 | unidade abusiva recebe 429 sem degradar normais | Evidência existente | `docs/testes/dados/t6-*` |
| T7 | 100 req/s e p95 <100 ms | **Aprovado isoladamente via Gateway** (99,81 req/s; p95 8,45 ms; 12 descartadas); **não aprovado em simultâneo com T1** (65,02 req/s; p95 9,28 s; 37 falhas) | `docs/testes/dados/t7-isolado-apos-concorrencia.txt`, `t1-t7-concorrente-otimizado-t7.txt` |
| T8 | inválidos →401 | Evidência existente | `docs/testes/dados/t8-autenticacao.txt` |
| T9 | alerta único no limiar | Evidência existente | `docs/testes/dados/t5-t9-integracao.txt` e `t9-surto-simulador.txt` |
| T10 | segunda chamada HIT; Redis sem cache não derruba | **Aprovado**: 4217 iterações; checks 100%; p95 1,54 ms; fallback PostgreSQL respondeu 200 | `docs/testes/dados/t10-cache-aside-atual.txt`, `t10-fallback-redis-atual.txt` |
| T11 | retry transitório processa após PostgreSQL voltar | **Aprovado**: 300/300 gravadas, 100 retries, 0 na DLQ | `docs/testes/dados/t11-retry-transitorio.txt` |

## Frente 3 — Agregação (João Victor)

Executados em 08/12/2026 no GitHub Actions, com o ambiente completo do Compose
(máquina em `docs/testes/dados/t2-t11-maquina.txt`: runner `ubuntu-latest`,
4 vCPU AMD EPYC, 15 GiB; k6, ambiente e scripts na mesma máquina). Workflow:
`.github/workflows/testes-agregacao.yml` (`gh workflow run testes-agregacao.yml`).

| Teste | Meta | Resultado | Passou? | Saída bruta |
|---|---|---|---|---|
| T2 | p95 do atraso fim a fim ≤ 10 s | p50 2,80 s; **p95 5,74 s**; p99 8,21 s; 100% ≤ 10 s (histograma, 120018 casos). SQL sobre `casos`: p95 5,60 s, máximo 9,85 s | Sim | [`t2-atraso-fim-a-fim.txt`](dados/t2-atraso-fim-a-fim.txt) |
| T4 (banco) | 1 linha em `casos` para 3 envios iguais | 1 linha, modos direto e Gateway | Sim | [`t4-t5-agregacao-integracao.txt`](dados/t4-t5-agregacao-integracao.txt) |
| T5 (Agregação) | 100% das inválidas em `agregacao.dlq` | JSON malformado, fora do contrato e município `9999999` na DLQ com o `x-motivo` certo | Sim | [`t4-t5-agregacao-integracao.txt`](dados/t4-t5-agregacao-integracao.txt) |
| T11 | Processadas após o PostgreSQL voltar, sem DLQ | PostgreSQL parado ~10 s: 300 aceitas, 300 gravadas, 100 passagens pelo retry, `agregacao.dlq` 0 → 0. Os Alertas também gravaram as 300 (40 retries, 0 na DLQ) | Sim | [`t11-retry-transitorio.txt`](dados/t11-retry-transitorio.txt) |

**Análise.** O T2 foi medido durante a carga do T1 (`tests/load/ingestao.js`,
patamar de 500/s): a fila da Agregação chegou a 2357 mensagens, e mesmo assim
nenhum caso levou mais de 10 s para aparecer nas views. O atraso típico (~3 s)
corresponde ao intervalo de refresh (3 s) mais a espera na fila; reduzir
`REFRESH_INTERVALO_S` diminuiria a mediana ao custo de mais refreshes. O T11
mostrou que 5 tentativas com TTL de 5 s cobrem com folga uma queda de 10 s do
banco.

**Observação sobre o T1.** O k6 dessa execução terminou com código 99 (limiares
do T1 não atingidos neste runner): no patamar, p95 de 758 ms, 59451
requisições em 120 s e 13477 iterações descartadas no teste todo. É a mesma
conclusão da prévia de 20/11 (Ingestão com um processo); o T1 oficial continua
com a Ana Clara, e o resumo do k6 está em [`t2-carga-k6.json`](dados/t2-carga-k6.json).

**T1 e T7 simultâneos nesta validação.** A execução conjunta também ficou abaixo
da meta: T1 terminou com código 99, 432,92 req/s, p95 de 1,78 s, 23,36% de
falhas HTTP e 16327 iterações descartadas. T7 ficou em 49,27 req/s. Assim, o
resultado isolado de T7 comprova a latência do Serviço de Consulta à taxa
planejada, mas não comprova a meta durante a carga simultânea do T1.
