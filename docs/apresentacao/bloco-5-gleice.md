# Bloco 5 — Resultados e lições (Gleice)

Tempo previsto: 3 minutos.

## Roteiro

1. Apresentar o estado da leitura: três endpoints, cache Redis TTL de 5 s e
   degradação graciosa sem Redis.
2. Mostrar o Grafana: Vigilância pelo Infinity → Kong → Consulta e Técnico pelo Prometheus.
3. Registrar os testes unitários da Consulta: 21 testes passaram após a auditoria.
4. Mostrar T10 real: 4217 iterações, 100% dos checks e p95 HTTP de 1,54 ms; o fallback sem Redis respondeu 200.
5. Explicar T7 isolado aprovado (99,81 req/s e p95 de 5,01 ms) e T7 simultâneo com T1 não aprovado (49,27 req/s), sem esconder a falha da carga conjunta.
6. Mostrar o T1 após a otimização: p95 de 165,92 ms passou, mas a vazão de 497,43 req/s ainda não atinge os 500 req/s.
7. Apresentar lições:
   - validar a disponibilidade real das tabelas antes de medir T7;
   - o cache funciona com fallback, mas não substitui PostgreSQL;
   - o Grafana deve consumir a API pelo Kong quando o datasource HTTP estiver ativo.

## Evidências

- `docs/testes/resultados.md`
- `docs/testes/dados/t10-cache-aside-atual.txt`
- `docs/testes/dados/t10-fallback-redis-atual.txt`
- `docs/testes/dados/t7-leitura-gateway.txt`
- `docs/testes/dados/t7-leitura-concurrent.txt`
- `docs/testes/dados/grafana-infinity-kong.txt`
- dashboards em `infra/grafana/provisioning/dashboards/json/`
