# Plano de testes da entrega

Este documento consolida os testes previstos no Projeto 03 sem atribuir
resultados aos testes ainda não executados.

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

T1–T6 e T8–T11 permanecem sob a responsabilidade definida na especificação.
Os resultados já existentes estão em `docs/testes/dados/`. Este arquivo não
substitui nem atribui resultados que ainda não foram executados.
