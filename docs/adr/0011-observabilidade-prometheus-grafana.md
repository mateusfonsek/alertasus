# ADR 0011 — Observabilidade com Prometheus e Grafana

- **Status:** Aceito; implementado. Os painéis podem mostrar menos dados temporariamente
  quando uma fonte ainda não publicou amostras.
- **Data:** 2026-12-08
- **Decisão responsável:** Gleice Heloise

## Contexto

O sistema precisa medir vazão, latência, filas/DLQs, atraso fim a fim, cache e
respostas 429. Os serviços já expõem `GET /metrics` com a biblioteca
`prometheus_client`; Kong e RabbitMQ expõem métricas próprias.

## Decisão

Adotar Prometheus para coleta e Grafana provisionado por arquivos para painéis.
Os targets são os nomes Docker reais dos serviços:

- Ingestão: `ingestion:8000`
- Agregação: `aggregation:8000`
- Alertas: `alerts:8000`
- Consulta: `query:8000`
- RabbitMQ: `rabbitmq:15692`
- Kong: `kong:8100`

O Serviço de Consulta expõe o histograma
`http_request_duration_seconds{method,route,status}` e o contador
`alertasus_consulta_cache_total{resultado=hit|miss|erro}`.

## Consequências

- Métricas e dashboards podem ser verificados pelo Compose.
- Métricas individuais da Agregação dependem da implementação da Frente 3.
- Painéis que usam nomes não confirmados não devem ser tratados como prova até
  o serviço correspondente implementar sua métrica.
