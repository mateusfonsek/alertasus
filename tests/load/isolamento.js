// T6 — Isolamento por unidade: uma unidade abusiva (200 req/s) não pode degradar as demais.
//
// Dois cenários simultâneos, ambos constant-arrival-rate:
//   normais   unidade-002..050 em rodízio, TAXA_NORMAIS no total (~5/s por unidade, abaixo do limite de 20/s)
//   abusiva   unidade-001 a TAXA_ABUSIVA; o Gateway deve responder 429 ao excedente
//
// Linha de base: SEM_ABUSIVA=1 desliga a unidade abusiva.
// Uso (ver tests/README.md):
//   k6 run --summary-export ../../docs/testes/dados/t6-isolamento.json isolamento.js
import http from 'k6/http';
import { check } from 'k6';
import { Counter, Rate } from 'k6/metrics';
import exec from 'k6/execution';
import { cabecalhos, novaNotificacao, URL_NOTIFICACOES } from './lib/notificacao.js';

const TAXA_NORMAIS = Number(__ENV.TAXA_NORMAIS || 245);
const TAXA_ABUSIVA = Number(__ENV.TAXA_ABUSIVA || 200);
const DURACAO = __ENV.DURACAO || '60s';
const SEM_ABUSIVA = __ENV.SEM_ABUSIVA === '1';
const VUS_NORMAIS = Number(__ENV.VUS_NORMAIS || 400);
const VUS_ABUSIVA = Number(__ENV.VUS_ABUSIVA || 400);
const TOKENS = JSON.parse(open(__ENV.TOKENS_ARQUIVO || '../../gateway/tokens.json'));

const ABUSIVA = 'unidade-001';
const NORMAIS = [];
for (let i = 2; i <= 50; i++) NORMAIS.push(`unidade-${String(i).padStart(3, '0')}`);

const normais429 = new Rate('normais_429');           // fração de 429 entre os normais
const abusiva429 = new Counter('abusiva_429');        // 429 recebidos pela abusiva
const abusiva202 = new Counter('abusiva_202');        // 202 obtidos pela abusiva
const outrosStatus = new Counter('outros_status');     // qualquer status fora do esperado, com tag do código

const cenarios = {
  normais: {
    executor: 'constant-arrival-rate',
    exec: 'normais',
    rate: TAXA_NORMAIS,
    timeUnit: '1s',
    duration: DURACAO,
    preAllocatedVUs: 100,
    maxVUs: VUS_NORMAIS,
  },
};
if (!SEM_ABUSIVA) {
  cenarios.abusiva = {
    executor: 'constant-arrival-rate',
    exec: 'abusiva',
    rate: TAXA_ABUSIVA,
    timeUnit: '1s',
    duration: DURACAO,
    preAllocatedVUs: 100,
    maxVUs: VUS_ABUSIVA,
  };
}

const thresholds = {
  'http_req_duration{scenario:normais}': ['p(95)<200'],
  'normais_429': ['rate==0'],
  'checks{scenario:normais}': ['rate==1'],
  'dropped_iterations{scenario:normais}': [],
};
if (!SEM_ABUSIVA) {
  thresholds['abusiva_429'] = ['count>0'];
  thresholds['http_req_duration{scenario:abusiva}'] = [];
  thresholds['checks{scenario:abusiva}'] = ['rate==1'];
  thresholds['dropped_iterations{scenario:abusiva}'] = [];
}

export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  scenarios: cenarios,
  thresholds,
};

function enviar(unidade) {
  return http.post(URL_NOTIFICACOES, JSON.stringify(novaNotificacao()), {
    headers: cabecalhos(unidade, TOKENS),
    tags: { name: 'POST /api/v1/notificacoes' },
  });
}

export function normais() {
  const unidade = NORMAIS[exec.scenario.iterationInTest % NORMAIS.length];
  const r = enviar(unidade);
  check(r, { 'normais: status 202': (x) => x.status === 202 });
  normais429.add(r.status === 429);
  if (r.status !== 202) outrosStatus.add(1, { cenario: 'normais', status: String(r.status), erro: r.error || '' });
}

export function abusiva() {
  const r = enviar(ABUSIVA);
  check(r, { 'abusiva: status 202 ou 429': (x) => x.status === 202 || x.status === 429 });
  if (r.status === 429) abusiva429.add(1);
  if (r.status === 202) abusiva202.add(1);
  if (r.status !== 202 && r.status !== 429) outrosStatus.add(1, { cenario: 'abusiva', status: String(r.status), erro: r.error || '' });
}
