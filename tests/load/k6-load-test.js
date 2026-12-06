import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "10s", target: 5 },
    { duration: "20s", target: 10 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<1500"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://web:8080";

export default function () {
  // 1. PDF riport job beküldése
  const pdfPayload = JSON.stringify({
    title: `k6 Terheléses Riport VU-${__VU}-IT-${__ITER}`,
    content: `# k6 Load Test\n\nVU=${__VU}, iter=${__ITER}\n\n| Metrika | Cél |\n| --- | --- |\n| API | < 1.5s |\n`,
    content_format: "markdown",
    template_slug: "heti-devops-riport",
    optimization_profile: "balanced",
  });

  const postRes = http.post(`${BASE_URL}/api/v1/jobs/pdf`, pdfPayload, {
    headers: { "Content-Type": "application/json" },
  });

  check(postRes, {
    "PDF job accepted (202)": (r) => r.status === 202,
    "Job ID returned": (r) => Boolean(r.json("id")),
  });

  // 2. Statisztika és health lekérdezése
  const statsRes = http.get(`${BASE_URL}/api/v1/stats`);
  check(statsRes, {
    "Stats OK (200)": (r) => r.status === 200,
  });

  const readyRes = http.get(`${BASE_URL}/health/ready`);
  check(readyRes, {
    "Ready OK (200)": (r) => r.status === 200,
  });

  sleep(0.5);
}
