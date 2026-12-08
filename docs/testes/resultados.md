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
T7, T10, T11.

## Consolidação da frente de testes

| Teste | Meta | Situação nesta auditoria | Evidência |
|---|---|---|---|
| T1 | ≥500 req/s e p95 <200 ms | Não confirmado oficialmente neste repositório | Prévia em `status-projeto-03-sd.md`; responsabilidade da Ana Clara |
| T2 | p95 do atraso ≤10 s | Pendente da métrica da Agregação | Responsabilidade do João Victor |
| T3 | contagem gravada igual ao total aceito | Evidência existente para os Alertas | `docs/testes/dados/t3-*` |
| T4 | reenvio não duplica | Parte de banco pendente da tabela `casos` | T4 broker existe; banco pendente |
| T5 | inválidas 100% na DLQ | Evidência existente | `docs/testes/dados/t5-t9-integracao.txt` |
| T6 | unidade abusiva recebe 429 sem degradar normais | Evidência existente | `docs/testes/dados/t6-*` |
| T7 | p95 <100 ms | Não aprovado nesta execução | Bloqueado pela tabela `casos` ausente |
| T8 | inválidos →401 | Evidência existente | `docs/testes/dados/t8-autenticacao.txt` |
| T9 | alerta único no limiar | Evidência existente | `docs/testes/dados/t5-t9-integracao.txt` e `t9-surto-simulador.txt` |
| T10 | segunda chamada HIT; Redis sem cache não derruba | Aprovado em execução real de 10 s | `docs/testes/dados/t10-cache-aside.txt` |
| T11 | retry transitório processa após PostgreSQL voltar | Pendente da implementação da Agregação | Responsabilidade do João Victor |
