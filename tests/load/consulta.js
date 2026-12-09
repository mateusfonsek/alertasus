import http from "k6/http";
import { check } from "k6";

const alvo = __ENV.ALVO_URL || "http://localhost:8004";
const taxa = Number(__ENV.TAXA || "100");
const duracao = __ENV.DURACAO || "60s";
const tokens = __ENV.TOKENS_ARQUIVO
  ? JSON.parse(open(__ENV.TOKENS_ARQUIVO))
  : null;
const tokenPainel = __ENV.TOKEN_PAINEL || (tokens && tokens.painel);

export const options = {
  discardResponseBodies: true,
  scenarios: {
    leitura: {
      executor: "constant-arrival-rate",
      rate: taxa,
      timeUnit: "1s",
      duration: duracao,
      preAllocatedVUs: 20,
      maxVUs: 200,
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<100"],
    checks: ["rate>0.99"],
    http_reqs: ["rate>99"],
  },
};

export default function () {
  const headers = tokenPainel
    ? { Authorization: `Bearer ${tokenPainel}` }
    : {};
  const resposta = http.get(
    `${alvo}/api/v1/casos/semanal?agravo=dengue&municipio=2507507&se_de=2026-40&se_ate=2026-52`,
    { headers },
  );
  check(resposta, {
    "T7 status 200": (r) => r.status === 200,
  });
}
