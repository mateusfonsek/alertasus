# Testes de integração e de carga

Os testes unitários ficam dentro de cada serviço (`services/*/tests`) e rodam no CI. Esta pasta reúne os testes que precisam do ambiente completo no ar.

| Pasta | Tipo | Ferramenta |
|---|---|---|
| [`integration/`](integration/) | Integração, contra o Docker Compose em execução | pytest |
| [`load/`](load/) | Carga | k6 |
| [`resilience/`](resilience/) | Resiliência: derruba contêineres durante a carga | Python (httpx, psycopg) + `docker compose` |

Os resultados de cada execução vão para `docs/testes/dados/` (saídas brutas) e são consolidados em `docs/testes/resultados.md`.

## Integração

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d --wait
pip install -r tests/integration/requirements.txt
set -a; . ./.env; set +a
export RABBITMQ_URL="amqp://${RABBITMQ_USER}:${RABBITMQ_PASS}@localhost:5672/"
export DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@localhost:5432/${POSTGRES_DB}"
pytest -q tests/integration
```

O modo direto usa as portas que só o `docker-compose.dev.yml` publica (8001, 5672 e 5432). Os padrões do `conftest.py` (`alertasus:alertasus`) só valem se o `.env` mantiver essa senha; por isso as variáveis acima.

Sem o ambiente no ar, os testes são **pulados** (não falham) e informam o motivo.

| Teste | Critério | O que verifica |
|---|---|---|
| `test_t4_reenvio_nao_gera_novo_evento` | T4 | 3 envios iguais: `202`, `200`, `200` e um único evento no broker |
| `test_evento_publicado_segue_o_contrato` | Contrato | Campos, semana epidemiológica, unidade e propriedades AMQP do evento |
| `test_corpo_fora_do_contrato_nao_e_publicado` | Contrato | `422` e nenhum evento |
| `test_requisicao_sem_identificacao_da_unidade_e_recusada` | Segurança | `401` |
| `test_t4_caso_contado_uma_unica_vez_no_banco` | T4 | Uma linha em `casos`; pulado até a tabela existir (Frente 3) |

### Serviço de Alertas: T5 (inválidas na DLQ) e T9 (alerta de surto)

[`integration/test_alertas.py`](integration/test_alertas.py) publica os eventos direto na exchange `notificacoes`, como a Ingestão faria. Assim, roda igual nos modos direto e Gateway e pode publicar mensagens que a Ingestão recusaria. Exige o Serviço de Alertas no ar (o `docker-compose.dev.yml` publica a prontidão dele em `localhost:8003`) e o `DATABASE_URL` com a senha do `.env`, como no bloco acima. O CI falha se algum desses testes for pulado, exceto o da DLQ da Agregação.

| Teste | Critério | O que verifica |
|---|---|---|
| `test_t5_invalidas_terminam_na_dlq_dos_alertas` | T5 | JSON malformado, `tipo` errado, `versao` 2, campos ausentes e município `9999999`: 100% em `alertas.dlq`, com o `x-motivo` certo e nenhuma contada |
| `test_t5_municipio_inexistente_aceito_pela_ingestao_vai_para_a_dlq` | T5 | Ponta a ponta: `9999999` recebe `202` na Ingestão (formato válido) e termina na DLQ (domínio inválido) |
| `test_t5_invalidas_terminam_na_dlq_da_agregacao` | T5 | Mesma regra em `agregacao.dlq`; pulado enquanto a Agregação (Frente 3) não consome a fila |
| `test_t9_alerta_unico_ao_atingir_o_limiar` | T9 | Limiar + 5 casos numa região, com 3 reenvios: contagem exata, um único alerta, com `total_no_disparo` igual ao limiar |
| `test_t9_abaixo_do_limiar_nao_dispara` | T9 | Limiar − 1 casos: nenhum alerta |

Variáveis: `ALERTAS_PRONTIDAO_URL` (padrão `http://localhost:8003/ready`) e `LIMIARES` (os mesmos do serviço; o padrão é igual ao dele).

**T9 com o simulador** (demonstração, pelo Gateway): o cenário `surto` concentra os casos de dengue em Mangabeira. Com o limiar padrão (50), dispara um único alerta:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile demo run --rm simulator \
  --tokens /gateway/tokens.json --cenario surto --taxa 20 --duracao 30
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT * FROM alertas"'
```

Use os mesmos arquivos `-f` com que o ambiente subiu. Um `docker compose run` sem o `docker-compose.dev.yml` recria RabbitMQ e Ingestão, porque as portas mudam, e o Kong pode continuar usando o IP antigo da Ingestão por alguns instantes.

Saída de referência: [`t9-surto-simulador.txt`](../docs/testes/dados/t9-surto-simulador.txt).

### Modo Gateway e T8 (autenticação)

Os testes de `test_t8_autenticacao.py` só rodam com `GATEWAY_URL` definido; sem ele são pulados. Eles exigem o Kong no ar e os tokens gerados. A porta 8001 (Ingestão direta) vem do compose de desenvolvimento e é usada só para checar a prontidão, pois o Kong não expõe `/ready`.

```bash
cp .env.example .env            # e troque os segredos
python scripts/gerar_tokens.py
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait rabbitmq redis ingestion kong

set -a; . ./.env; set +a
export RABBITMQ_URL="amqp://${RABBITMQ_USER}:${RABBITMQ_PASS}@localhost:5672/"
export INGESTAO_URL=http://localhost:8000 GATEWAY_URL=http://localhost:8000
export INGESTAO_PRONTIDAO_URL=http://localhost:8001/ready
export TOKENS_ARQUIVO=gateway/tokens.json UNIDADE_ESPERADA=unidade-010
export TOKEN_UNIDADE=$(python -c "import json; print(json.load(open('gateway/tokens.json'))['unidade-010'])")
pytest -v -rs tests/integration
```

`JWT_SEGREDO_MESTRE` (do `.env`) permite forjar tokens; sem ele, os casos de token forjado ou expirado são pulados. O CI roda os dois modos (direto e Gateway) e falha se algum teste do T8 for pulado.

| Teste | Critério | O que verifica |
|---|---|---|
| `test_t8_sem_authorization_e_recusado` | T8 | Sem credencial: `401` |
| `test_t8_bearer_malformado_e_recusado` | T8 | `Bearer abc` (não é JWT): `401` |
| `test_t8_assinatura_com_outro_segredo_e_recusada` | T8 | JWT assinado com segredo alheio: `401` |
| `test_t8_token_expirado_e_recusado` | T8 | Assinatura correta e `exp` no passado: `401` |
| `test_t8_consumer_inexistente_e_recusado` | T8 | `iss` de unidade não cadastrada: `401` |
| `test_t8_token_valido_de_unidade_e_aceito` | T8 | JWT de unidade válido: `202` |
| `test_t8_token_do_painel_nao_pode_notificar` | T8 | Token do painel em `POST`: `403` (ACL) |
| `test_t8_cabecalho_falso_de_consumer_e_sobrescrito` | T8 | `X-Consumer-Username` falso é ignorado: o evento sai com a unidade do JWT |

Os eventos são observados por uma **fila espiã**: uma fila temporária ligada à exchange `notificacoes`. Como a exchange é fanout, ela recebe uma cópia sem interferir nas filas dos consumidores.

Variáveis de ambiente: `INGESTAO_URL` (padrão `http://localhost:8001`), `RABBITMQ_URL`, `DATABASE_URL`. No modo Gateway, defina `INGESTAO_URL` com a URL do Kong, `TOKEN_UNIDADE` com o JWT de uma unidade, `UNIDADE_ESPERADA` com o nome dela e `INGESTAO_PRONTIDAO_URL` com a prontidão direta (padrão: `INGESTAO_URL` + `/ready`).

## Resiliência

### T3 — Zero perda

Meta: contagem gravada = total aceito, com um contêiner derrubado durante a carga. O script [`resilience/t3_zero_perda.py`](resilience/t3_zero_perda.py) envia notificações pela Ingestão em ritmo constante (100/s por 120 s), para o contêiner em t = 20 s, religa depois e espera a fila drenar. Ao final, confere se cada notificação que recebeu `202` está gravada na tabela do consumidor.

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
pip install -r tests/resilience/requirements.txt
set -a; . ./.env; set +a
export DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@localhost:5432/${POSTGRES_DB}"

python tests/resilience/t3_zero_perda.py --consumidor alerts                                   # Alertas parado 60 s
python tests/resilience/t3_zero_perda.py --consumidor alerts --parar rabbitmq --parado-por 30  # broker parado 30 s
python tests/resilience/t3_zero_perda.py --consumidor aggregation                              # Agregação (Frente 3)
```

| Opção | Padrão | Descrição |
|---|---|---|
| `--consumidor` | `alerts` | Define a fila e a tabela conferidas: `alertas_processadas` ou `casos` |
| `--parar` | o consumidor | Contêiner derrubado: o consumidor ou `rabbitmq` |
| `--taxa` / `--duracao` | `100` / `120` | Notificações por segundo e segundos de carga |
| `--parar-em` / `--parado-por` | `20` / `60` | Quando parar e por quanto tempo |
| `--drenagem` | `180` | Espera máxima, depois da carga, até todas as aceitas estarem gravadas |

Variáveis: `INGESTAO_URL` (padrão `http://localhost:8001`), `DATABASE_URL`, `RABBITMQ_USER`, `RABBITMQ_PASS`, `RABBITMQ_API_URL` (padrão `http://localhost:15672`) e `TOKENS_ARQUIVO` (opcional; passa pelo Gateway com o JWT de cada unidade, 2 req/s por unidade, abaixo do limite).

**Como ler o resultado:**

- com o consumidor parado, `retidas na fila (máximo)` precisa ser maior que zero; senão a queda não aconteceu durante a carga e o teste falha;
- com o broker parado, a Ingestão responde `503` durante a queda (a unidade reenviaria depois). Só as `202` contam: o que foi aceito antes da queda precisa sobreviver no volume do RabbitMQ;
- `perdidas` precisa ser 0.

Saídas de referência: [`t3-zero-perda-alertas.txt`](../docs/testes/dados/t3-zero-perda-alertas.txt) e [`t3-zero-perda-broker.txt`](../docs/testes/dados/t3-zero-perda-broker.txt).

## Carga (k6)

### T1 — Vazão de ingestão

Meta: ≥ 500 notificações/s com p95 da API < 200 ms. O script [`load/ingestao.js`](load/ingestao.js) tem três fases:

| Fase | Duração | Taxa | Avaliação |
|---|---|---|---|
| `aquecimento` | 60 s | 50 → 500/s | — |
| `patamar` | 120 s | 500/s constante | **p95 < 200 ms e > 99% de `202`** |
| `acima_da_meta` | 90 s | 500 → 700/s | Procura o limite; sem meta |

Antes de rodar:

1. Subir o ambiente com `LOG_LEVEL=WARNING` na Ingestão, para que o log de cada notificação não pese na medição.
2. As filas ligadas à exchange `notificacoes` são criadas pelo serviço `rabbitmq-topologia` antes de a Ingestão subir ([ADR 0007](../docs/adr/0007-topologia-retry-dlq.md)). Sem fila, a Ingestão responderia `503` de propósito, para não perder notificações. Enquanto a Agregação não consome, as mensagens se acumulam em `agregacao.notificacoes`; esvazie a fila entre execuções pela interface do RabbitMQ (*Purge*) se ela crescer demais.
3. Anotar a máquina (CPU, memória, sistema operacional). O k6 roda na mesma máquina e disputa CPU com o ambiente.

Forma recomendada: k6 em container, **na mesma rede do Compose**, acessando a Ingestão pelo nome do serviço. No Windows e no macOS, passar pelas portas publicadas no host (`localhost:8001`) acrescenta o encaminhamento de portas do Docker Desktop à latência medida.

```bash
docker run --rm --network alertasus_alertasus-net \
  -v "$PWD/tests/load:/scripts" -v "$PWD/docs/testes/dados:/dados" \
  -e ALVO_URL=http://ingestion:8000 grafana/k6:0.54.0 \
  run --summary-export /dados/t1-ingestao.json /scripts/ingestao.js
```

No Git Bash do Windows, prefixe o comando com `MSYS_NO_PATHCONV=1` para os caminhos `/scripts` e `/dados` não serem convertidos.

Com o k6 instalado na máquina (passa pela porta publicada):

```bash
cd tests/load
k6 run --summary-export ../../docs/testes/dados/t1-ingestao.json ingestao.js
```

Variáveis: `ALVO_URL`, `TAXA_META` (500), `TAXA_MAX` (700), `UNIDADES` (50) e `TOKENS_ARQUIVO` (JSON de tokens; ativa o modo Gateway).

**Como ler o resultado:**

- `http_req_duration{scenario:patamar}` p(95): é a meta;
- `http_reqs{scenario:patamar}`: a taxa efetiva; deve ficar perto de 500/s;
- `dropped_iterations` maior que zero: o k6 não conseguiu gerar a carga pedida, e a medição não vale para a meta. Aumente `maxVUs` ou rode o k6 em outra máquina;
- `checks{scenario:patamar}` abaixo de 99%: veja quais códigos voltaram (`503` indica broker sem fila ou fora do ar).

### T6 — Isolamento por unidade

Meta: com `unidade-001` a 200 req/s e as outras 49 unidades em ritmo normal, a abusiva recebe `429` e as demais mantêm o p95. O script [`load/isolamento.js`](load/isolamento.js) roda dois cenários `constant-arrival-rate` por 60 s: `normais` (`unidade-002..050` em rodízio, 245/s no total, cerca de 5/s por unidade, abaixo do limite de 20/s) e `abusiva` (`unidade-001`, 200/s). Passa pelo Kong, então exige o ambiente de integração no ar, os tokens gerados (`python3 scripts/gerar_tokens.py`) e uma fila temporária ligada à exchange `notificacoes` (use `x-max-length` com `x-overflow: drop-head`).

Duas execuções em sequência, na mesma máquina: a linha de base (sem a abusiva) e a execução com a abusiva. O `tokens.json` precisa ser legível pelo usuário do container (o `--user` abaixo roda o k6 com o seu uid; se o arquivo for `0600` de outro dono, copie-o para uma pasta legível).

```bash
for run in "t6-linha-de-base 1" "t6-isolamento 0"; do set -- $run
docker run --rm --user "$(id -u):$(id -g)" --network alertasus_alertasus-net \
  -v "$PWD/tests/load:/scripts" -v "$PWD/gateway:/gateway:ro" -v "$PWD/docs/testes/dados:/dados" \
  -e ALVO_URL=http://kong:8000 -e TOKENS_ARQUIVO=/gateway/tokens.json -e SEM_ABUSIVA=$2 \
  grafana/k6:0.54.0 run --quiet --summary-export /dados/$1.json /scripts/isolamento.js | tee docs/testes/dados/$1.txt
done
```

Variáveis: `TAXA_NORMAIS` (245), `TAXA_ABUSIVA` (200), `DURACAO` (60s), `SEM_ABUSIVA` (`1` desliga a abusiva), `VUS_NORMAIS` e `VUS_ABUSIVA` (400).

**O que é avaliado:**

- `http_req_duration{scenario:normais}` p(95) < 200 ms, comparado com a linha de base (p95 e p99);
- `normais_429` com taxa 0 e `checks{scenario:normais}` em 100% (`202`);
- `abusiva_429` > 0 (o limite foi aplicado) e `abusiva_202` por segundo perto de 20 (o limite do consumer);
- `dropped_iterations` maior que zero invalida a medição; aumente `VUS_*`;
- na linha de base o cenário abusivo não existe, então os thresholds dele não são avaliados.
