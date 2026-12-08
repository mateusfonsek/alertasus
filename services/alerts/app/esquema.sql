-- Tabelas do Serviço de Alertas. Só este serviço escreve nelas; a Consulta
-- apenas lê a tabela alertas. Aplicado na partida do serviço (idempotente).

-- Inbox do consumidor: segunda camada da idempotência (ADR 0006).
CREATE TABLE IF NOT EXISTS alertas_processadas (
    notificacao_id UUID PRIMARY KEY,
    processado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Contagem própria por região e semana. Não depende das views da Agregação,
-- então os alertas continuam funcionando com a Agregação fora do ar.
CREATE TABLE IF NOT EXISTS alertas_contagem (
    agravo         TEXT        NOT NULL,
    municipio_ibge CHAR(7)     NOT NULL,
    bairro         TEXT        NOT NULL,
    semana         CHAR(7)     NOT NULL,
    total          INTEGER     NOT NULL CHECK (total > 0),
    atualizado_em  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (agravo, municipio_ibge, bairro, semana)
);

-- Um alerta por agravo, região e semana: o UNIQUE impede o disparo repetido.
CREATE TABLE IF NOT EXISTS alertas (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    agravo           TEXT        NOT NULL,
    municipio_ibge   CHAR(7)     NOT NULL,
    bairro           TEXT        NOT NULL,
    semana           CHAR(7)     NOT NULL,
    total_no_disparo INTEGER     NOT NULL,
    limiar           INTEGER     NOT NULL,
    disparado_em     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (agravo, municipio_ibge, bairro, semana)
);

CREATE INDEX IF NOT EXISTS alertas_disparado_em_idx ON alertas (disparado_em DESC);
