### ADR 0005 — API Gateway com Kong em modo DB-less

**Status:** Aceito — implementado no Projeto 03.

**Contexto e problema:** O AlertaSUS recebe notificações de várias unidades de saúde e expõe uma API de leitura para o painel. A proposta prevê um ponto único de entrada que autentique cada unidade com seu próprio token e limite o volume de envios de cada uma, para que uma unidade com excesso de requisições não degrade as demais (critério de sucesso "isolamento por unidade": a unidade abusiva recebe HTTP 429 e as outras mantêm o p95). Até o Projeto 02, a escolha entre Kong e Traefik estava em aberto. Os dois requisitos centrais, autenticação e limite, são **por unidade**: o Gateway precisa saber qual unidade fez a requisição antes de aplicar o limite e precisa repassar essa identidade aos serviços.

**Forças que influenciaram a decisão:**

- validação de JWT no Gateway, sem duplicar essa lógica em cada microsserviço;
- rate limiting contado por unidade autenticada, e não por IP ou por um cabeçalho que a própria unidade poderia falsificar;
- repasse da identidade da unidade à Ingestão, para que uma unidade não se passe por outra no corpo da notificação;
- exposição de métricas ao Prometheus, para medir requisições, respostas 401 e 429 por unidade;
- configuração reproduzível com o Docker Compose a partir de um script versionado;
- poucas rotas fixas (notificações e consultas), sem necessidade de descoberta dinâmica de serviços.

**Decisão:** Adotar o **Kong Gateway em modo DB-less**, com a configuração declarada em um arquivo (`gateway/kong.yml`; na implementação ele é gerado por script e não versionado, ver "Relação com a implementação") e sem banco de dados próprio. Cada unidade de saúde será um *consumer* do Kong com credencial JWT própria; o painel (Grafana) terá um *consumer* dedicado. Serão usados três plugins nativos:

- `jwt` nas rotas de notificação e de consulta, para validar o token de cada unidade;
- `rate-limiting` com contagem por consumidor, devolvendo HTTP 429 quando a unidade excede o próprio limite;
- `prometheus`, para expor as métricas do Gateway.

O roteamento será `POST /api/v1/notificacoes` → Serviço de Ingestão e `GET /api/v1/casos*` e `GET /api/v1/alertas*` → Serviço de Consulta. Depois de validar o token, o Kong injeta o cabeçalho `X-Consumer-Username` na requisição; a Ingestão usa esse valor como identificador da unidade, em vez de confiar em um campo enviado no corpo.

**Alternativas consideradas:**

1. **Traefik:** é mais leve e descobre serviços automaticamente pelas labels do Docker, mas a versão gratuita não valida JWT nativamente. Seria necessário usar `forwardAuth` apontando para um serviço de autenticação escrito pela equipe ou um plugin da comunidade. Seu middleware de rate limiting conta por IP ou por cabeçalho; sem autenticação resolvida antes, a unidade poderia informar outro identificador. A descoberta automática, seu principal ponto forte, traz pouco ganho com apenas duas rotas fixas.
2. **Autenticação e limite dentro de cada serviço FastAPI:** dispensaria um container a mais, porém duplicaria a lógica de segurança na Ingestão e na Consulta, misturaria responsabilidades de borda com regras de negócio e deixaria o limite por unidade sem um ponto central de controle.
3. **NGINX ou Envoy configurados manualmente:** são proxies robustos, mas a validação de JWT e o limite por consumidor exigiriam módulos adicionais ou scripts próprios, com mais configuração e menos recursos prontos do que o Kong.
4. **Kong com banco de dados (PostgreSQL):** permitiria alterar consumidores pela Admin API em tempo de execução, mas adicionaria um banco e migrações ao ambiente. No projeto, os consumidores são conhecidos de antemão e podem ser gerados por script.

**Consequências positivas:**

- autenticação, limite por unidade e roteamento ficam concentrados na borda, fora do código de negócio;
- o critério de isolamento por unidade passa a ser testável diretamente: o excesso de uma unidade recebe HTTP 429 sem afetar o limite das outras;
- a Ingestão recebe a identidade da unidade já validada, o que impede que uma unidade notifique em nome de outra;
- a configuração declarativa sobe junto com o Compose, e o script que a gera é revisável por pull request;
- as métricas do Gateway complementam as dos serviços no Prometheus e no painel técnico.

**Consequências negativas e riscos:**

- o Kong consome mais memória e tem mais conceitos (serviços, rotas, consumers, plugins) do que o Traefik, o que aumenta a curva de aprendizado;
- em modo DB-less, consumidores e credenciais ficam no arquivo declarativo; o arquivo precisa ser gerado por script e os segredos das credenciais não podem ser versionados em texto aberto;
- com a política `local`, os contadores de rate limiting ficam na memória de cada instância do Kong; se o Gateway for replicado, será necessário trocar para a política `redis`, aproveitando o Redis existente;
- o Gateway passa a ser um ponto único de falha da entrada e precisa de health check no Compose;
- os serviços deixam de ser acessados diretamente pela rede do host, o que exigiu ajustar as portas publicadas no Compose e os testes que chamavam as portas 8001 a 8004. Isso foi feito: só 8000 (Gateway) e 15672 (RabbitMQ) ficam no host, e os testes passam pelo Gateway. Resta o risco de usar o `docker-compose.dev.yml`, que re-publica a Ingestão em 8001 sem autenticação, só para depuração;
- ao fixar a tag da imagem, era preciso confirmar que os plugins `jwt`, `rate-limiting` e `prometheus` estavam disponíveis na edição gratuita da versão escolhida. A conferência foi feita para a `kong:3.9.5` (ver "Relação com a implementação"), e a versão ficou fixada porque a partir da 3.10 não há imagem aberta.

**Relação com a implementação:** O Gateway está implementado e é a única entrada de tráfego da API.

- **Imagem:** `kong:3.9.5`, a última versão aberta do Kong. A partir da 3.10 não há imagem OSS publicada, e o modo gratuito da imagem Enterprise foi descontinuado; por isso a versão está fixada. Os plugins `jwt`, `acl`, `rate-limiting` e `prometheus` constam na lista `BUNDLED_PLUGINS` de `kong/constants.lua` da tag 3.9.5.
- **Configuração:** `gateway/kong.yml` é **gerado** por `scripts/gerar_tokens.py` a partir de `JWT_SEGREDO_MESTRE`, do `.env`. O segredo de cada unidade é o HMAC-SHA256 do mestre com o nome da unidade. O arquivo não é versionado porque contém os segredos; isso difere do texto original da decisão, que previa um arquivo versionado. O script gera também `gateway/tokens.json`, com o JWT de cada unidade e do painel.
- **Plugin `acl`:** foi acrescentado à decisão original. As unidades só passam na rota de notificações e o painel só nas rotas de consulta, de modo que o token do painel não consegue notificar.
- **Rate limiting:** 20 req/s por consumer, com política `local`, e 200 req/s para o painel.
- **Métricas:** expostas em `kong:8100/metrics`, só na rede interna.
- **Portas no host:** apenas 8000 (Gateway) e 15672 (RabbitMQ); a do Grafana será acrescentada quando ele entrar no compose. O `docker-compose.dev.yml` re-publica as portas internas para depuração e **não deve ser usado na demonstração**, pois expõe a Ingestão sem o Gateway.
- **Testes:** o T8 (`tests/integration/test_t8_autenticacao.py`, 9 casos) roda no CI pelo Gateway; o plugin `jwt` aceita o token só no cabeçalho `Authorization` (não na query string nem em cookie). O T6 (`tests/load/isolamento.js`) tem o resultado em `docs/testes/dados/`: o p95 das unidades normais foi de 6,46 ms na linha de base e de 16,79 ms com a unidade abusiva ativa, sem nenhuma resposta 429 para as normais. A unidade abusiva teve cerca de 20 req/s aceitas (1207 respostas 202) e 10794 respostas 429.

Se o Kong for replicado, a política do rate limiting deve passar de `local` para `redis`, aproveitando o Redis existente.
