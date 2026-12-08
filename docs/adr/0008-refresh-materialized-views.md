### ADR 0008 — Atualização das Materialized Views

**Status:** Aceito — implementado no Serviço de Agregação no Projeto 03 (decisão D5).

**Contexto e problema:** O [ADR 0003](0003-postgresql-redis-materialized-views.md) decidiu que a Consulta lê contagens pré-agregadas em Materialized Views (`mv_casos_bairro_semana` e `mv_casos_municipio_semana`), calculadas a partir da tabela `casos`. Uma Materialized View guarda o resultado da consulta no momento em que foi atualizada; casos gravados depois só aparecem no próximo `REFRESH`. Faltava decidir:

- quem dispara o refresh e com que frequência;
- como atualizar sem bloquear a Consulta e o Grafana enquanto leem;
- como evitar que várias réplicas da Agregação façam o mesmo refresh ao mesmo tempo;
- como medir o atraso fim a fim, da unidade de saúde até o caso aparecer no painel, que é o critério do T2 (p95 ≤ 10 s).

**Forças que influenciaram a decisão:**

- a meta de latência da Consulta (p95 abaixo de 100 ms) exige ler resultados prontos, sem agregar `casos` a cada requisição;
- a meta do T2 limita a defasagem aceitável a poucos segundos;
- a carga de pico (500 notificações/s) não pode transformar cada evento em um recálculo das views;
- a leitura do painel não pode ser bloqueada pela atualização;
- o cache da Consulta já tem TTL de 5 s, então uma defasagem da mesma ordem não piora o que o usuário vê;
- a solução deve usar só recursos do PostgreSQL 16 da imagem oficial e do próprio serviço;
- a medição do atraso deve refletir o momento em que o caso fica de fato visível nas views, e não o momento em que foi gravado.

**Decisão:** O próprio Serviço de Agregação atualiza as views periodicamente com `REFRESH MATERIALIZED VIEW CONCURRENTLY`.

1. **Tarefa periódica:** uma tarefa assíncrona do serviço ([`refresh.py`](../../services/aggregation/app/refresh.py)) executa um ciclo a cada `REFRESH_INTERVALO_S` segundos (padrão 3 s). O intervalo conta a partir do fim do ciclo anterior, então dois refreshes nunca se sobrepõem na mesma réplica.
2. **Refresh concorrente:** cada view tem um **índice único** (`mv_casos_bairro_semana_uk` e `mv_casos_municipio_semana_uk`), exigência do `CONCURRENTLY`. Com ele, o PostgreSQL calcula o novo resultado e aplica só as diferenças, sem bloquear quem está lendo a view.
3. **Conexão dedicada em autocommit:** o refresh usa uma conexão própria, fora do pool do consumidor. O `REFRESH ... CONCURRENTLY` não pode rodar dentro de um bloco de transação, e a trava de refresh é de sessão: uma conexão do pool poderia voltar ao pool ainda com a trava. Se a conexão cair, ela é descartada e o ciclo seguinte abre outra.
4. **Uma réplica por vez:** antes do refresh, o serviço tenta `pg_try_advisory_lock` com uma chave fixa. Se outra réplica já tem a trava, o ciclo é ignorado (métrica `alertasus_refresh_views_total{resultado="ignorado"}`) sem esperar. A trava é liberada ao fim do ciclo, mesmo em caso de erro.
5. **Medição do atraso fim a fim:** a tabela `casos` tem a coluna `visivel_em`, nula até o caso aparecer nas views. A cada ciclo:
   - **antes** do refresh, o serviço lê os casos com `visivel_em IS NULL` (até `REFRESH_LOTE_MAX`, padrão 50 000). Esses casos já estão commitados, então entram obrigatoriamente no snapshot do refresh que vem em seguida;
   - **depois** do refresh das duas views, marca `visivel_em = clock_timestamp()` nesses casos e observa `visivel_em − enviado_em` de cada um no histograma `atraso_fim_a_fim_segundos`.

   Um índice parcial (`WHERE visivel_em IS NULL`) mantém essa leitura barata mesmo com muitos casos na tabela.
6. **Falhas não derrubam o serviço:** um erro no ciclo (banco fora do ar, conexão perdida) é registrado em log e na métrica `alertasus_refresh_views_total{resultado="erro"}`, e o ciclo seguinte tenta de novo.

**Alternativas consideradas:**

1. **Refresh a cada evento consumido:** daria a menor defasagem, mas cada refresh recalcula a view inteira. A 500 eventos/s seriam centenas de recálculos por segundo, e os refreshes da mesma view se serializam, então o consumidor passaria a ser limitado pelo refresh.
2. **Trigger em `casos` que dispara o refresh:** tem o mesmo custo da alternativa anterior e, além disso, colocaria o recálculo dentro da transação do `INSERT`, aumentando o tempo de cada gravação e o risco de contenção.
3. **Refresh não concorrente (`REFRESH MATERIALIZED VIEW` simples):** é mais rápido e dispensa o índice único, mas toma uma trava exclusiva na view durante o recálculo. A Consulta e o Grafana ficariam bloqueados a cada ciclo, o que contraria a meta de latência.
4. **Agendar com a extensão `pg_cron`:** tiraria a tarefa do código do serviço, mas a extensão não vem na imagem oficial do PostgreSQL, exige configuração extra (`shared_preload_libraries`) e esconde a lógica de medição do atraso, que precisa saber quais casos apareceram em cada refresh.
5. **Tabela de agregados incremental, mantida pelo consumidor** (`INSERT ... ON CONFLICT DO UPDATE SET total = total + 1`): a contagem ficaria atualizada na mesma transação do caso, sem defasagem. Em compensação, todos os eventos de um mesmo bairro e semana disputam a mesma linha (linha quente), o que serializa as gravações sob carga, e a correção da contagem passa a depender de cada incremento ser aplicado exatamente uma vez. É o desenho que o Serviço de Alertas adotou para a própria contagem (`alertas_contagem`), onde a contagem exata no momento do evento é necessária para disparar o alerta; para o painel, uma defasagem de poucos segundos é aceitável.
6. **Views normais (sem materialização):** nunca ficariam defasadas e não precisariam de refresh, mas cada leitura agregaria a tabela `casos` inteira. É o custo que o ADR 0003 quis evitar, e ele cresce com o volume de casos.

**Consequências positivas:**

- a Consulta lê contagens prontas, com custo independente do número de casos por região;
- a leitura nunca é bloqueada pelo refresh;
- o custo do refresh é fixo por ciclo, e não proporcional à taxa de eventos;
- o consumo de `agregacao.notificacoes` não depende do refresh: uma gravação em `casos` não espera pelas views;
- várias réplicas da Agregação podem rodar ao mesmo tempo sem refreshes duplicados;
- o atraso fim a fim é medido no ponto em que o caso fica visível, como pede o T2, e o histograma pode ser lido pelo Prometheus;
- a duração do refresh e o momento do último sucesso também são expostos (`alertasus_refresh_views_duracao_segundos` e `alertasus_refresh_views_ultimo_sucesso_timestamp`), então uma view parada é detectável.

**Consequências negativas e riscos:**

- **defasagem:** um caso leva até cerca de um intervalo mais a duração do refresh para aparecer nas views. Somado ao TTL de 5 s do cache da Consulta, o painel pode mostrar um dado com cerca de 8 s de atraso em operação normal, ainda dentro da meta do T2;
- **custo crescente:** o refresh recalcula as views a partir de todos os casos, então sua duração cresce com o volume da tabela `casos`. Se a duração se aproximar do intervalo, o atraso aumenta; a métrica de duração permite acompanhar isso, e a saída seria agregar só as semanas recentes ou particionar `casos`;
- o `CONCURRENTLY` é mais lento que o refresh simples e exige o índice único em cada view, que precisa acompanhar qualquer mudança nas colunas de agrupamento;
- a medição é conservadora: um caso gravado entre a leitura dos pendentes e o início do refresh já aparece nas views, mas só é marcado no ciclo seguinte, e seu atraso é registrado com até um intervalo a mais;
- a marcação de `visivel_em` é uma escrita extra em `casos` a cada ciclo; o limite `REFRESH_LOTE_MAX` evita um `UPDATE` grande demais depois de um acúmulo, e o restante é marcado nos ciclos seguintes;
- **com a Agregação fora do ar, as views ficam congeladas** no último refresh. As mensagens ficam retidas em `agregacao.notificacoes` e são processadas quando o serviço volta. Os alertas não são afetados, porque o Serviço de Alertas consome sua própria fila do fanout e mantém contagem própria.

**Relação com a implementação:**

- **Views e índices:** [`services/aggregation/app/esquema.sql`](../../services/aggregation/app/esquema.sql), aplicado pelo próprio serviço na partida ([ADR 0009](0009-banco-compartilhado-dono-unico.md)).
- **Refresh e medição:** `RepositorioAgregacao.atualizar_views` em [`services/aggregation/app/repositorio.py`](../../services/aggregation/app/repositorio.py) (trava, leitura dos pendentes, refresh das duas views e marcação de `visivel_em`) e a tarefa periódica em [`services/aggregation/app/refresh.py`](../../services/aggregation/app/refresh.py).
- **Métricas:** [`services/aggregation/app/metricas.py`](../../services/aggregation/app/metricas.py) define `atraso_fim_a_fim_segundos`, `alertasus_refresh_views_duracao_segundos`, `alertasus_refresh_views_total{resultado}` e `alertasus_refresh_views_ultimo_sucesso_timestamp`.
- **Configuração:** `REFRESH_INTERVALO_S` (3) e `REFRESH_LOTE_MAX` (50 000) são variáveis de ambiente do serviço ([`config.py`](../../services/aggregation/app/config.py)).
- **Leitura:** a Consulta (`casos_semanais` e `ranking`) e o painel Vigilância leem as duas views, não a tabela `casos`.
- **T2 (08/12/2026):** durante a carga do T1 (k6, patamar de 500/s), 120018 casos tiveram p95 de 5,74 s e máximo abaixo de 10 s entre o envio e o caso aparecer nas views; a fila chegou a 2357 mensagens. Saída em [`docs/testes/dados/t2-atraso-fim-a-fim.txt`](../testes/dados/t2-atraso-fim-a-fim.txt) e análise em [`docs/testes/resultados.md`](../testes/resultados.md).
