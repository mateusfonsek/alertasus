### ADR 0009 — Banco compartilhado com tabelas de dono único

**Status:** Aceito — implementado no Projeto 03 (decisão D3) para Alertas e Agregação; leitura das views pela Consulta pendente (Frente 4).

**Contexto e problema:** O [ADR 0001](0001-microsservicos-cqrs.md) separa o sistema em microsserviços com CQRS, e o [ADR 0003](0003-postgresql-redis-materialized-views.md) escolheu o PostgreSQL como fonte persistente. Faltava decidir como os serviços dividem o banco:

- se cada serviço tem o próprio PostgreSQL (*database-per-service*) ou se todos usam um só;
- quem pode escrever em cada tabela;
- quem cria tabelas e views, e em que momento;
- como a Consulta chega aos dados produzidos pela Agregação e pelos Alertas.

O plano original da Frente 3 previa scripts SQL em `infra/postgres/init/`, montados em `docker-entrypoint-initdb.d` do contêiner do PostgreSQL.

**Forças que influenciaram a decisão:**

- a Consulta precisa juntar casos (da Agregação) e alertas (dos Alertas) nas mesmas respostas;
- o ambiente roda inteiro no Docker Compose, na máquina de cada integrante e no CI, com memória limitada;
- cada serviço deve poder evoluir seu modelo sem quebrar os outros, e cada integrante é dono de uma fatia do sistema;
- a falha de um consumidor não pode impedir o outro de gravar;
- o esquema deve ser reproduzível e revisável por pull request;
- o banco deve ficar correto também quando o volume `pg_data` já existe de uma execução anterior.

**Decisão:** Um único PostgreSQL, com **tabelas de dono único**: cada objeto do banco tem um serviço dono, e só ele escreve ali.

| Objeto | Dono (único que escreve) | Quem lê |
|---|---|---|
| `alertas_processadas` | Alertas | Alertas |
| `alertas_contagem` | Alertas | Alertas |
| `alertas` | Alertas | Consulta, Grafana |
| `municipios` (seed com os 8 municípios da seção 4 do contrato) | Agregação | Agregação |
| `casos` | Agregação | Agregação; hoje também Consulta e Grafana (ver abaixo) |
| `mv_casos_bairro_semana` | Agregação (refresh, [ADR 0008](0008-refresh-materialized-views.md)) | Consulta (pendente) |
| `mv_casos_municipio_semana` | Agregação (refresh) | Consulta (pendente) |

1. **Esquema por serviço, aplicado na partida.** Cada serviço versiona o próprio `esquema.sql` junto do seu código ([`services/alerts/app/esquema.sql`](../../services/alerts/app/esquema.sql) e [`services/aggregation/app/esquema.sql`](../../services/aggregation/app/esquema.sql)) e o aplica ao subir, com `CREATE ... IF NOT EXISTS` e seed com `ON CONFLICT DO NOTHING`. A aplicação roda sob `pg_advisory_xact_lock`, com uma chave por serviço, para que duas réplicas subindo juntas não criem o mesmo objeto ao mesmo tempo.
2. **Consulta e Grafana só leem.** Nenhum dos dois cria ou altera objetos no banco.
3. **Os Alertas não leem as tabelas da Agregação.** Eles mantêm contagem própria (`alertas_contagem`), então continuam funcionando com a Agregação fora do ar.

**Desvio em relação ao plano original.** O plano previa scripts em `infra/postgres/init/` executados pelo `docker-entrypoint-initdb.d`. A equipe preferiu o esquema por serviço aplicado na partida porque:

- o `initdb` só roda quando o volume está vazio. Com o volume `pg_data` já criado, uma tabela nova nunca seria criada sem `docker compose down -v`, o que apaga os dados;
- cada esquema fica versionado junto do código do serviço dono, e uma mudança de modelo vai no mesmo pull request que a mudança de código;
- é o padrão que o Serviço de Alertas já tinha adotado, e manter um único padrão simplifica a revisão.

Por isso a pasta `infra/postgres/init/` não foi criada.

**Alternativas consideradas:**

1. ***Database-per-service* (um PostgreSQL por serviço):** daria o isolamento mais forte, mas seriam três contêineres de banco a mais no Compose, com mais memória, volumes e healthchecks. A Consulta também não poderia mais ler casos e alertas com SQL: precisaria de outro mecanismo para juntar os dados, como consumir os eventos e manter um banco de leitura próprio ou chamar APIs dos outros serviços, o que é desproporcional para o escopo do projeto.
2. **Schemas separados por serviço, com usuários e `GRANT`s** (por exemplo, `agregacao.casos` e um usuário da Consulta só com `SELECT`): o próprio banco impediria a escrita fora do dono, mantendo um único contêiner. Fica registrado como **evolução**: hoje todos os serviços e o Grafana usam o mesmo usuário do `.env`, então o "dono único" é uma convenção garantida pela revisão de pull request, e não uma permissão do banco.
3. **Scripts em `docker-entrypoint-initdb.d`:** é o plano original. Centraliza o esquema em um lugar só, mas não roda com volume existente e separa o esquema do código que depende dele.
4. **Ferramenta de migração (Alembic, Flyway):** daria histórico de versões e migrações reversíveis, mas acrescenta uma dependência e um passo de execução. Com tabelas novas e sem dados de produção, o `IF NOT EXISTS` atende; uma alteração de coluna já existente exigiria adotar uma ferramenta assim.

**Consequências positivas:**

- um único contêiner de banco, compatível com o Compose e o CI;
- a Consulta lê dados de serviços diferentes com SQL simples;
- cada tabela tem um responsável claro, o que facilita revisar mudanças e investigar dados incorretos;
- o banco se corrige sozinho na partida: um volume antigo recebe as tabelas que faltam, sem `down -v`;
- cada serviço sobe e cria seus objetos de forma independente, e a falha de um consumidor não afeta as gravações do outro.

**Consequências negativas e riscos:**

- **acoplamento pelo esquema:** a Consulta conhece os nomes das tabelas e views da Agregação e dos Alertas. Renomear uma coluna exige mudar os dois lados juntos; as views funcionam como a interface pública de leitura da Agregação e devem mudar com cuidado;
- **ponto único de falha:** com o PostgreSQL fora do ar, Agregação, Alertas e Consulta param juntos. As mensagens ficam retidas nas filas e voltam pelo retry ([ADR 0007](0007-topologia-retry-dlq.md)), mas a leitura fica indisponível, exceto o que estiver no cache;
- **sem isolamento de permissões:** como todos usam o mesmo usuário, nada no banco impede um serviço de escrever na tabela de outro por engano;
- o `IF NOT EXISTS` não altera um objeto que já existe. Mudar a definição de uma tabela ou view existente exige um passo manual (ou recriar o volume) até que exista uma ferramenta de migração;
- **concorrência entre serviços:** o refresh das views da Agregação e as escritas dos Alertas disputam CPU e disco do mesmo banco.

**Relação com a implementação:**

- **Alertas:** [`services/alerts/app/esquema.sql`](../../services/alerts/app/esquema.sql), aplicado em [`services/alerts/app/repositorio.py`](../../services/alerts/app/repositorio.py) sob `pg_advisory_xact_lock`.
- **Agregação:** [`services/aggregation/app/esquema.sql`](../../services/aggregation/app/esquema.sql) (`municipios` com o seed do contrato, `casos` e as duas Materialized Views), aplicado em `RepositorioAgregacao.aplicar_esquema` ([`repositorio.py`](../../services/aggregation/app/repositorio.py)) com uma chave de trava própria e novas tentativas enquanto o PostgreSQL não está pronto.
- **Usuário do banco:** todos os serviços e o datasource PostgreSQL do Grafana usam `POSTGRES_USER` do `.env` ([`docker-compose.yml`](../../docker-compose.yml)).
- **Pendente (Frente 4):** a Consulta passa a ler `mv_casos_bairro_semana` e `mv_casos_municipio_semana`. Hoje [`services/query/app/repositorio.py`](../../services/query/app/repositorio.py) (`casos_semanais` e `ranking`) e o painel Vigilância do Grafana ([`infra/grafana/provisioning/dashboards/json/vigilancia.json`](../../infra/grafana/provisioning/dashboards/json/vigilancia.json)) ainda agregam a tabela `casos` diretamente, com `count(*)` a cada leitura. O resultado é o mesmo, mas sem o ganho de desempenho das views e com a Consulta acoplada à tabela interna da Agregação.
