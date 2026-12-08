# Plano de testes da entrega

Este documento consolida os testes previstos no Projeto 03 sem atribuir
resultados aos testes ainda não executados.

## Testes da Frente 4

| Teste | Meta | Como executar | Status |
|---|---|---|---|
| T7 — leitura sob carga | p95 < 100 ms | `k6 run --summary-export docs/testes/dados/t7-leitura.json tests/load/consulta.js` | Bloqueado pela ausência da tabela `casos` da Frente 3 |
| T10 — cache-aside | segunda chamada `HIT`; Redis fora do ar não derruba a consulta | Unitários e `k6 run tests/load/cache-aside.js` | Aprovado em carga de 10 s; fallback Redis também verificado |

T7 usa `ALVO_URL` e `TAXA`/`DURACAO`. A execução oficial deve registrar máquina,
commit, comando, saída bruta e captura do Grafana.

T10 exige uma primeira resposta `MISS` seguida de uma resposta `HIT` dentro de
5 segundos e uma execução com Redis indisponível retornando dados pelo
PostgreSQL. Os testes unitários cobrem os estados do cache.

## Testes dos demais integrantes

T1–T6 e T8–T11 permanecem sob a responsabilidade definida na especificação.
Os resultados já existentes estão em `docs/testes/dados/`. Este arquivo não
substitui nem atribui resultados que ainda não foram executados.
