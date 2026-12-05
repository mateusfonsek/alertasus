# Testes de integração e de carga

Os testes unitários ficam dentro de cada serviço (`services/*/tests`) e rodam no CI. Esta pasta reúne os testes que precisam do ambiente completo no ar.

| Pasta | Tipo | Ferramenta |
|---|---|---|
| [`integration/`](integration/) | Integração, contra o Docker Compose em execução | pytest |
| [`load/`](load/) | Carga | k6 |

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
2. Garantir que **existe ao menos uma fila ligada à exchange** `notificacoes` (topologia da Frente 2). Sem fila, a Ingestão responde `503` de propósito, para não perder notificações.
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
