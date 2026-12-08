# ADR 0010 — Fonte de dados do Grafana

- **Status:** Aceito; implementação principal pelo Kong concluída na configuração existente,
  com PostgreSQL provisionado como fallback temporário para vigilância.
- **Data:** 2026-12-08
- **Decisão responsável:** Gleice Heloise

## Contexto

O painel deve preservar a separação CQRS: leitura pelo Serviço de Consulta, não por
consulta direta a tabelas operacionais. O Gateway pode aplicar autenticação e
limitação antes do painel.

## Decisão

A arquitetura alvo é Grafana → Kong → Serviço de Consulta. Foi provisionado o
Grafana, o datasource Prometheus e dashboards técnicos/vigilância. Quando o
Kong receber a rota pública ou autenticada do Serviço de Consulta, o datasource
HTTP/Infinity poderá apontar para essa rota.

Enquanto a rota pelo Gateway não estiver disponível, o datasource PostgreSQL
fica como fallback explícito para os painéis de vigilância. Ele não substitui o
Serviço de Consulta nas APIs; é somente uma fonte operacional temporária do
Grafana.

## Consequências

- Vantagem: preserva CQRS no fluxo HTTP principal e permite observar cache, p95
  e alertas.
- Custo: existe duplicidade temporária entre a visualização SQL e o endpoint HTTP.
- Bloqueio: o Gateway precisa declarar uma rota para `query:8000` e credencial
  do consumer `painel`.
- Alternativa adotada durante o bloqueio: PostgreSQL provisionado no Grafana.
