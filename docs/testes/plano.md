# Plano de testes da entrega

Este documento reúne as metas de T1 a T11 e detalha como executar os testes
da Frente 4 (T7, T10 e Grafana → Kong → Consulta). Os comandos de todos os
testes estão em [`tests/README.md`](../../tests/README.md) e os resultados, com
análise, em [`resultados.md`](resultados.md).

## Visão geral T1–T11

| Teste | Critério | Meta | Ferramenta e arquivo | Responsável |
|---|---|---|---|---|
| T1 | Vazão de ingestão | ≥ 500 notif/s com p95 < 200 ms | k6, `tests/load/ingestao.js` | Ana Clara |
| T2 | Atraso fim a fim | p95 ≤ 10 s | Python e k6, `tests/resilience/t2_atraso_fim_a_fim.py` e GitHub Actions (`testes-agregacao.yml`) | João Victor |
| T3 | Zero perda | Contagem gravada = total aceito | Python, `tests/resilience/t3_zero_perda.py` | Mateus |
| T4 | Idempotência | Reenvio não duplica | pytest, `tests/integration/` | Ana Clara |
| T5 | Inválidas na DLQ | 100% na DLQ | pytest, `tests/integration/` | Mateus |
| T6 | Isolamento por unidade | Abusiva recebe 429; demais mantêm p95 | k6, `tests/load/isolamento.js` | Icaro |
| T7 | Leitura do painel | 100 req/s e p95 < 100 ms | k6, `tests/load/consulta.js` | Gleice |
| T8 | Autenticação | Sem token ou token inválido → 401 | pytest, `tests/integration/` | Icaro |
| T9 | Alerta de surto | Alerta único ao atingir o limiar | pytest e simulador, `tests/integration/` | Mateus |
| T10 | Cache-aside | 2ª chamada `HIT`; sem Redis ainda `200` | k6, `tests/load/cache-aside.js` | Gleice |
| T11 | Retry transitório | Processada após o PostgreSQL voltar, sem ir à DLQ | Python, `tests/resilience/t11_retry_transitorio.py` e GitHub Actions (`testes-agregacao.yml`) | João Victor |

As metas e os responsáveis seguem a [seção 7.2 do entrega-3](../entrega-3/entrega-3.md). O detalhamento a seguir cobre só os testes da Frente 4.

## Testes da Frente 4

| Teste | Meta | Como executar | Status |
|---|---|---|---|
| T7 — leitura sob carga | 100 req/s, p95 < 100 ms, >99% checks e >99 req/s efetivos | `ALVO_URL=http://kong:8000`, token `painel`, taxa 100/s por 60 s com `tests/load/consulta.js` | Isolado aprovado: 99,81 req/s e p95 8,45 ms; simultâneo com T1 não aprovado: 65,02 req/s e p95 9,28 s |
| T10 — cache-aside | segunda chamada `HIT`; Redis fora do ar não derruba a consulta | Unitários e `k6 run tests/load/cache-aside.js` | Aprovado em 10 s; fallback PostgreSQL verificado com HTTP 200 |
| T1 — vazão de ingestão | ≥500 req/s e p95 <200 ms conforme seção do projeto | k6 `tests/load/ingestao.js` pelo Kong | Não aprovado isoladamente após drenar as filas: 474,37 aceitas/s, p95 868,08 ms, 134 timeouts de confirmação RabbitMQ; código 99 |
| T3 — zero perda | contagem gravada igual ao total aceito com consumidor parado | `tests/resilience/t3_zero_perda.py` para Alertas e Agregação | Aprovado: 12000 aceitas e 12000 gravadas em cada consumidor |
| Grafana → Kong → Consulta | painéis de vigilância usam as APIs autenticadas de Consulta | Datasource Infinity provisionado e `POST /api/ds/query` para semanal, ranking e alertas | Aprovado; 3 consultas retornaram data frame |

T7 usa `ALVO_URL`, `TAXA`/`DURACAO` e `TOKENS_ARQUIVO` (ou `TOKEN_PAINEL`) para
passar pelo Gateway com o consumer `painel`. Na execução simultânea, inicie o
k6 de T7 60 s depois do T1 para que seus 60 s ativos coincidam com o patamar.
Não use `startTime` dentro do teste de T7: a taxa do k6 seria calculada também
durante o período ocioso anterior. O script verifica p95 <100 ms, mais de 99%
de checks bem-sucedidos e taxa efetiva acima de 99 req/s. As saídas T7 isoladas
estão em `docs/testes/dados/t7-leitura-gateway.txt` e
`docs/testes/dados/t7-isolado-apos-concorrencia.txt`; a saída simultânea está
em `docs/testes/dados/t1-t7-concorrente-otimizado-t7.txt`, com a execução T1
correspondente em `docs/testes/dados/t1-t7-concorrente-otimizado-t1.txt`.
A repetição isolada do T1, após confirmar que as filas estavam vazias, terminou
com código 99 e está registrada em
`docs/testes/dados/t1-isolado-apos-drenagem.txt`. A janela apresentou aumento
de latência nas confirmações do RabbitMQ e backlog; não se deve declarar T1
aprovado nem purgar as filas para limpar a evidência.

T10 exige uma primeira resposta `MISS` seguida de uma resposta `HIT` dentro de
5 segundos e uma execução com Redis indisponível retornando dados pelo
PostgreSQL. Os testes unitários cobrem os estados do cache, inclusive expiração
e serialização de `datetime` no fallback. Os resultados atuais estão em
`docs/testes/dados/t10-cache-aside-atual.txt` e
`docs/testes/dados/t10-fallback-redis-atual.txt`.

Capturas dos dashboards observados em 08/12/2026:
[`Vigilância`](dados/grafana-vigilancia.png) e
[`Técnico`](dados/grafana-tecnico.png). Os painéis de alertas e DLQ aparecem
sem dados quando não há eventos correspondentes no período selecionado.

## Testes dos demais integrantes

Os demais testes (T2 a T6, T8, T9 e T11) têm os comandos em
[`tests/README.md`](../../tests/README.md). Os resultados estão em
[`resultados.md`](resultados.md) e as saídas brutas em `docs/testes/dados/`.
