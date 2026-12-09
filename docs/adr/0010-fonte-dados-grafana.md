# ADR 0010 — Fonte de dados do Grafana

- **Status:** Aceito; Infinity consulta o Serviço de Consulta pelo Kong. PostgreSQL
  permanece provisionado como fallback operacional.
- **Data:** 2026-12-08
- **Decisão responsável:** Gleice Heloise

## Contexto

O painel deve preservar a separação CQRS: leitura pelo Serviço de Consulta, não por
consulta direta a tabelas operacionais. O Kong já publica a rota autenticada para
o consumer `painel`; a configuração foi comprovada pela execução T7.

## Decisão

A arquitetura adotada é Grafana → Infinity → Kong → Serviço de Consulta. O
Infinity é provisionado com allowlist do host Kong e o header Bearer recebido
por `GRAFANA_QUERY_TOKEN`, variável local não versionada. O Compose fixa Grafana
11.6.11 e Infinity 4.1.8, combinação compatível segundo os metadados do plugin.

O token `painel` deve ser copiado do arquivo local `gateway/tokens.json` para
`GRAFANA_QUERY_TOKEN` no `.env`, após executar `scripts/gerar_tokens.py`. O JWT
expira conforme `--validade-dias` (30 dias por padrão) e precisa ser renovado
quando os tokens forem regenerados. O datasource PostgreSQL permanece
provisionado para diagnóstico/fallback, mas os painéis de Vigilância usam as
APIs de Consulta.

## Consequências

- Vantagem: dashboards respeitam CQRS, autenticação e rate limiting do Gateway.
- Custo: o token do painel precisa ser renovado periodicamente; PostgreSQL fica
  provisionado para diagnóstico, não como fonte principal da vigilância.
- Dependência: a primeira subida após esta alteração exige
  `GRAFANA_QUERY_TOKEN` preenchido no `.env`.
