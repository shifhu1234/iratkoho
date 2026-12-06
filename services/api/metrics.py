from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "iratkoho_http_requests_total",
    "Összes beérkező HTTP kérés száma",
    ["method", "path", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "iratkoho_http_request_duration_seconds",
    "HTTP kérések válaszideje másodpercben",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

JOBS_SUBMITTED_TOTAL = Counter(
    "iratkoho_jobs_submitted_total",
    "Sorba állított feladatok száma típusonként",
    ["job_type"],
)

JOBS_RETRIED_TOTAL = Counter(
    "iratkoho_jobs_retried_total",
    "Manuálisan újrapróbált feladatok száma",
)

QUEUE_PENDING_GAUGE = Gauge(
    "iratkoho_queue_pending_jobs",
    "Aktuálisan várakozó feladatok száma a Redis sorban",
)
