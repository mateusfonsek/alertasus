# Bloco 5 — Resultados e lições (Gleice)

Tempo previsto: 3 minutos.

## Roteiro

1. Apresentar o estado da leitura: três endpoints, cache Redis TTL de 5 s e
   degradação graciosa sem Redis.
2. Mostrar o Grafana com Prometheus e o fallback PostgreSQL da vigilância.
3. Registrar os testes unitários da Consulta: 17 testes passaram.
4. Mostrar T10 real: 100% dos checks, p95 HTTP de 2,05 ms e ausência de falhas.
5. Explicar honestamente que T7 não pôde ser aprovado porque a tabela `casos`
   da Frente 3 não existia na execução.
6. Apresentar lições:
   - validar a disponibilidade real das tabelas antes de medir T7;
   - o cache funciona com fallback, mas não substitui PostgreSQL;
   - o Grafana deve consumir a API pelo Kong quando o datasource HTTP estiver ativo.

## Evidências

- `docs/testes/resultados.md`
- `docs/testes/dados/t10-cache-aside.txt`
- `docs/testes/dados/t7-leitura.txt`
- dashboards em `infra/grafana/provisioning/dashboards/json/`
