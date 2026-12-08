-- Tabelas e Materialized Views do Serviço de Agregação (lado de escrita do CQRS).
-- Só este serviço escreve aqui; a Consulta e o Grafana apenas leem (ADR 0009).
-- Aplicado na partida do serviço, sob trava consultiva; é idempotente.

-- Tabela de referência: municípios da seção 4 do contrato. Um evento com
-- município fora dela é falha definitiva (DLQ sem retry).
CREATE TABLE IF NOT EXISTS municipios (
    codigo_ibge CHAR(7) PRIMARY KEY,
    nome        TEXT    NOT NULL,
    uf          CHAR(2) NOT NULL DEFAULT 'PB'
);

INSERT INTO municipios (codigo_ibge, nome) VALUES
    ('2507507', 'João Pessoa'),
    ('2504009', 'Campina Grande'),
    ('2513703', 'Santa Rita'),
    ('2501807', 'Bayeux'),
    ('2503209', 'Cabedelo'),
    ('2510808', 'Patos'),
    ('2516201', 'Sousa'),
    ('2503704', 'Cajazeiras')
ON CONFLICT (codigo_ibge) DO NOTHING;

-- Uma linha por notificação. A PK em notificacao_id é a segunda camada da
-- idempotência (ADR 0006): o reenvio ou a reentrega vira ON CONFLICT DO NOTHING.
CREATE TABLE IF NOT EXISTS casos (
    notificacao_id        UUID        PRIMARY KEY,
    evento_id             UUID        NOT NULL,
    unidade_id            TEXT        NOT NULL,
    agravo                TEXT        NOT NULL,
    municipio_ibge        CHAR(7)     NOT NULL REFERENCES municipios (codigo_ibge),
    bairro                TEXT        NOT NULL,
    semana_epidemiologica CHAR(7)     NOT NULL,
    data_inicio_sintomas  DATE        NOT NULL,
    data_notificacao      DATE        NOT NULL,
    enviado_em            TIMESTAMPTZ NOT NULL,
    recebido_em           TIMESTAMPTZ NOT NULL,
    processado_em         TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Fim do primeiro refresh em que o caso apareceu nas views; NULL até lá.
    -- Usado para medir o atraso fim a fim (visivel_em - enviado_em).
    visivel_em            TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS casos_regiao_semana_idx
    ON casos (agravo, municipio_ibge, bairro, semana_epidemiologica);
-- Índice parcial: só os casos que ainda não apareceram nas views.
CREATE INDEX IF NOT EXISTS casos_pendentes_visibilidade_idx
    ON casos (processado_em) WHERE visivel_em IS NULL;

-- Modelos de leitura. O índice único é exigido por REFRESH ... CONCURRENTLY,
-- que atualiza a view sem bloquear quem está lendo (ADR 0008).
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_casos_bairro_semana AS
    SELECT agravo,
           municipio_ibge,
           bairro,
           semana_epidemiologica AS semana,
           count(*)::integer     AS total
    FROM casos
    GROUP BY agravo, municipio_ibge, bairro, semana_epidemiologica;

CREATE UNIQUE INDEX IF NOT EXISTS mv_casos_bairro_semana_uk
    ON mv_casos_bairro_semana (agravo, municipio_ibge, bairro, semana);
CREATE INDEX IF NOT EXISTS mv_casos_bairro_semana_semana_idx
    ON mv_casos_bairro_semana (semana, total DESC);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_casos_municipio_semana AS
    SELECT agravo,
           municipio_ibge,
           semana_epidemiologica AS semana,
           count(*)::integer     AS total
    FROM casos
    GROUP BY agravo, municipio_ibge, semana_epidemiologica;

CREATE UNIQUE INDEX IF NOT EXISTS mv_casos_municipio_semana_uk
    ON mv_casos_municipio_semana (agravo, municipio_ibge, semana);
