# Resultados dos testes

Este registro preserva apenas resultados reais já disponíveis no repositório.
Não são inferidos resultados para testes não executados.

## Frente 4

Máquina desta execução: Linux Mint 22.3, kernel 6.8.0-110-generic, Docker Engine
29.1.3. Commit testado: `93517c3` (antes dos ajustes finais desta auditoria).

| Teste | Resultado | Evidência |
|---|---|---|
| Testes unitários da Consulta | 17 testes passaram em 2026-12-08 | Execução local com pytest em ambiente virtual temporário |
| T7 — leitura sob carga | Não aprovado nesta execução | Execução real bloqueada pela ausência da tabela `casos` da Frente 3 |
| T10 — cache-aside | Aprovado nesta execução de 10 s | 100% dos checks; p95 HTTP 2,05 ms |

### Execução do dia

Comando executado:

```text
PYTHONPATH=services/query python -m pytest -q services/query/tests
```

Resultado real:

```text
17 passed, 1 warning
```

O ambiente unitário foi um `venv` temporário criado fora do repositório.
O Docker Compose também foi iniciado com os serviços de infraestrutura e
Consulta; o ambiente real confirmou:

- consulta de alertas: primeira resposta `MISS`, segunda `HIT`;
- rota pelo Kong com o token do consumer `painel`: `200`;
- Redis parado: a consulta continuou `200` pelo PostgreSQL;
- Redis restaurado: `/ready` mostrou PostgreSQL e Redis prontos;
- T10: 3.418 iterações em 10 s, 100% dos checks, p95 HTTP 2,05 ms;
- T7: 201 respostas `503` em 10 s porque a tabela `casos` da Frente 3 não existe.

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

Testes sem confirmação nesta alteração: T1 oficial, T2, T4 bancário completo,
T7, T10, T11. (T2, T4 no banco e T11 foram executados depois; ver a seção
"Frente 3" abaixo.)

## Consolidação da frente de testes

| Teste | Meta | Situação nesta auditoria | Evidência |
|---|---|---|---|
| T1 | ≥500 req/s e p95 <200 ms | Não confirmado oficialmente neste repositório | Prévia em `status-projeto-03-sd.md`; responsabilidade da Ana Clara |
| T2 | p95 do atraso ≤10 s | **Aprovado**: p95 de 5,74 s (SQL: 5,60 s), 120018 casos durante a carga do T1 | `docs/testes/dados/t2-atraso-fim-a-fim.txt`, `t2-carga-k6.json` |
| T3 | contagem gravada igual ao total aceito | Evidência existente para os Alertas | `docs/testes/dados/t3-*` |
| T4 | reenvio não duplica | **Aprovado** no broker e no banco (modos direto e Gateway) | `docs/testes/dados/t4-t5-agregacao-integracao.txt` |
| T5 | inválidas 100% na DLQ | Evidência existente para as duas DLQs | `docs/testes/dados/t5-t9-integracao.txt` (Alertas) e `t4-t5-agregacao-integracao.txt` (Agregação) |
| T6 | unidade abusiva recebe 429 sem degradar normais | Evidência existente | `docs/testes/dados/t6-*` |
| T7 | p95 <100 ms | Não aprovado nesta execução | Bloqueado pela tabela `casos` ausente |
| T8 | inválidos →401 | Evidência existente | `docs/testes/dados/t8-autenticacao.txt` |
| T9 | alerta único no limiar | Evidência existente | `docs/testes/dados/t5-t9-integracao.txt` e `t9-surto-simulador.txt` |
| T10 | segunda chamada HIT; Redis sem cache não derruba | Aprovado em execução real de 10 s | `docs/testes/dados/t10-cache-aside.txt` |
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
