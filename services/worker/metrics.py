from prometheus_client import Counter, Gauge, Histogram, start_http_server

WORKER_JOBS_TOTAL = Counter(
    "iratkoho_worker_jobs_total",
    "Worker által feldolgozott feladatok száma típus és kimenetel szerint",
    ["job_type", "outcome"],
)

WORKER_JOB_DURATION_SECONDS = Histogram(
    "iratkoho_worker_job_duration_seconds",
    "Feladatok feldolgozási ideje másodpercben",
    ["job_type"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

WORKER_BYTES_SAVED_TOTAL = Counter(
    "iratkoho_worker_bytes_saved_total",
    "Optimalizálással megspórolt bájtok száma",
    ["job_type"],
)

WORKER_ACTIVE_JOBS = Gauge(
    "iratkoho_worker_active_jobs",
    "Aktuálisan feldolgozás alatt álló feladatok száma",
)

WORKER_RETRIES_TOTAL = Counter(
    "iratkoho_worker_retries_total",
    "Automatikus újrapróbálások száma",
    ["job_type"],
)

WORKER_STUCK_RECOVERED_TOTAL = Counter(
    "iratkoho_worker_stuck_recovered_total",
    "Stuck-Job Reaper által helyreállított feladatok száma",
    ["action"],
)


def start_metrics_server(port: int = 9101) -> None:
    start_http_server(port)
