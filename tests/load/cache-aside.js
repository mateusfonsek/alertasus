import http from "k6/http";
import { check } from "k6";

const alvo = __ENV.ALVO_URL || "http://localhost:8004";
const duracao = __ENV.DURACAO || "30s";

export const options = {
  vus: 1,
  duration: duracao,
  thresholds: {
    checks: ["rate>0.99"],
  },
};

export default function () {
  const url = `${alvo}/api/v1/alertas?agravo=dengue&municipio=2507507`;
  const miss = http.get(url);
  check(miss, {
    "T10 primeira resposta 200": (r) => r.status === 200,
  });
  const hit = http.get(url);
  check(hit, {
    "T10 segunda resposta 200": (r) => r.status === 200,
    "T10 segunda resposta HIT": (r) => r.headers["X-Cache"] === "HIT",
  });
}
