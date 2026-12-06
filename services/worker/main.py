import json
import os
import signal
import socket
import threading
import time
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.shared.config import get_settings
from services.shared.database import get_session_factory
from services.shared.logging_config import configure_logging, get_logger
from services.shared.models import Job, JobEvent, JobStatus, JobType, ReportTemplate, utcnow
from services.shared.queue import (
    DLQ_QUEUE_KEY,
    HEARTBEAT_KEY_PREFIX,
    PENDING_QUEUE_KEY,
    PROCESSING_QUEUE_KEY,
    QueueClient,
    get_queue_client,
)
from services.shared.storage import StorageClient, get_storage_client
from services.worker.metrics import (
    WORKER_ACTIVE_JOBS,
    WORKER_BYTES_SAVED_TOTAL,
    WORKER_JOB_DURATION_SECONDS,
    WORKER_JOBS_TOTAL,
    WORKER_RETRIES_TOTAL,
    WORKER_STUCK_RECOVERED_TOTAL,
    start_metrics_server,
)
from services.worker.processors.batch_engine import process_batch_items
from services.worker.processors.image_engine import optimize_image_bytes
from services.worker.processors.pdf_engine import (
    extract_markdown_from_pdf,
    generate_and_optimize_pdf,
    optimize_pdf_bytes,
)
from services.worker.state_machine import decide_failure_transition

settings = get_settings()
configure_logging(log_level=settings.log_level, service_name="iratkoho-worker")
logger = get_logger("iratkoho.worker")

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
HEARTBEAT_TTL_SECONDS = int(os.getenv("WORKER_HEARTBEAT_TTL_SECONDS", "20"))
REAPER_INTERVAL_SECONDS = int(os.getenv("WORKER_REAPER_INTERVAL_SECONDS", "10"))
METRICS_PORT = int(os.getenv("WORKER_METRICS_PORT", "9101"))


def record_event(
    db: Session,
    job: Job,
    event_type: str,
    message: str,
    status_from: str | None = None,
    status_to: str | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        JobEvent(
            job_id=job.id,
            event_type=event_type,
            status_from=status_from,
            status_to=status_to,
            message=message,
            details=details or {},
        )
    )


class HeartbeatManager:
    """Háttérszál, amely feldolgozás közben életben tartja a job Redis heartbeat kulcsát."""

    def __init__(self, queue: QueueClient, job_id: str, ttl: int = HEARTBEAT_TTL_SECONDS) -> None:
        self.queue = queue
        self.job_id = job_id
        self.ttl = ttl
        self.key = f"{HEARTBEAT_KEY_PREFIX}{job_id}"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.queue.client.set(self.key, WORKER_ID, ex=self.ttl)
        self._thread.start()

    def _run(self) -> None:
        interval = max(2.0, self.ttl / 3.0)
        while not self._stop.wait(interval):
            try:
                self.queue.client.set(self.key, WORKER_ID, ex=self.ttl)
            except Exception as exc:
                logger.warning("heartbeat_refresh_failed", job_id=self.job_id, error=str(exc))

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        try:
            self.queue.client.delete(self.key)
        except Exception:
            pass


def run_stuck_job_reaper(stop_event: threading.Event, queue: QueueClient) -> None:
    """
    Stuck-Job Reaper: figyeli a `processing` listát. Ha egy jobhoz lejárt/hiányzik
    a heartbeat kulcs (pl. worker pod crash miatt), automatikusan visszaállítja
    a `pending` sorba vagy `DEAD_LETTER`-be helyezi, és naplózza a DB-be.
    """
    session_factory = get_session_factory()
    logger.info("reaper_started", interval_seconds=REAPER_INTERVAL_SECONDS, worker_id=WORKER_ID)

    while not stop_event.wait(REAPER_INTERVAL_SECONDS):
        try:
            in_flight_ids = queue.client.lrange(PROCESSING_QUEUE_KEY, 0, -1)
            for job_id in in_flight_ids:
                hb_key = f"{HEARTBEAT_KEY_PREFIX}{job_id}"
                if queue.client.exists(hb_key):
                    continue

                # Nincs élő heartbeat -> valószínűleg lehalt a worker
                with session_factory() as db:
                    job = db.get(Job, job_id)
                    if not job:
                        queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                        continue
                    if job.status != JobStatus.PROCESSING.value:
                        queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                        continue

                    transition = decide_failure_transition(job.retry_count, job.max_retries)
                    prev_status = job.status
                    job.retry_count = transition.new_retry_count
                    job.status = transition.next_status.value
                    job.error_message = "Worker heartbeat lejárt (beragadt feladat helyreállítva)."
                    job.updated_at = utcnow()

                    if transition.should_requeue:
                        record_event(
                            db,
                            job,
                            event_type="STUCK_JOB_RECOVERED",
                            status_from=prev_status,
                            status_to=job.status,
                            message=(
                                f"Stuck-Job Reaper visszatette a sorba "
                                f"({job.retry_count}/{job.max_retries}. próbálkozás)."
                            ),
                            details={"reaper_worker_id": WORKER_ID},
                        )
                        db.commit()
                        queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                        queue.enqueue_job(job_id)
                        WORKER_STUCK_RECOVERED_TOTAL.labels(action="requeued").inc()
                        logger.warning("stuck_job_requeued", job_id=job_id, retry_count=job.retry_count)
                    else:
                        job.finished_at = utcnow()
                        record_event(
                            db,
                            job,
                            event_type="STUCK_JOB_DEAD_LETTER",
                            status_from=prev_status,
                            status_to=job.status,
                            message="Stuck-Job Reaper: max újrapróbálás elérve -> DEAD_LETTER.",
                            details={"reaper_worker_id": WORKER_ID},
                        )
                        db.commit()
                        queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                        queue.client.lpush(DLQ_QUEUE_KEY, job_id)
                        WORKER_STUCK_RECOVERED_TOTAL.labels(action="dead_letter").inc()
                        logger.error("stuck_job_dead_letter", job_id=job_id)
        except Exception as exc:
            logger.error("reaper_cycle_error", error=str(exc))


def _execute_pdf_job(db: Session, job: Job, storage: StorageClient) -> dict:
    raw_bytes = storage.download_bytes(job.input_bucket, job.input_key)
    params = job.params or {}
    mode = params.get("mode", "generate")
    stem = job.original_filename.rsplit(".", 1)[0]

    if mode == "optimize_upload":
        result = optimize_pdf_bytes(
            raw_pdf=raw_bytes,
            profile=str(params.get("optimization_profile", "balanced")),
            title=job.title or stem,
        )
        output_filename = f"{stem}_opt.pdf"
        output_key = f"pdf/{job.id}/{output_filename}"
        storage.upload_bytes(
            bucket=storage.outputs_bucket,
            key=output_key,
            data=result.pdf_bytes,
            content_type="application/pdf",
        )

        job.output_bucket = storage.outputs_bucket
        job.output_key = output_key
        job.output_filename = output_filename
        job.content_type = "application/pdf"
        job.original_size_bytes = result.raw_pdf_bytes_len
        job.optimized_size_bytes = result.optimized_bytes_len
        job.compression_ratio_pct = result.compression_ratio_pct

        return {
            "mode": "optimize_upload",
            "raw_pdf_bytes": result.raw_pdf_bytes_len,
            "optimized_bytes": result.optimized_bytes_len,
            "compression_ratio_pct": result.compression_ratio_pct,
            "pages": result.page_count,
            "images_resampled": result.images_resampled,
        }

    if mode == "pdf_to_markdown":
        md_res = extract_markdown_from_pdf(
            raw_pdf=raw_bytes,
            title=stem,
            include_page_headers=bool(params.get("include_page_headers", True)),
        )
        output_filename = f"{stem}.md"
        output_key = f"pdf/{job.id}/{output_filename}"
        storage.upload_bytes(
            bucket=storage.outputs_bucket,
            key=output_key,
            data=md_res.markdown_bytes,
            content_type="text/markdown; charset=utf-8",
        )

        job.output_bucket = storage.outputs_bucket
        job.output_key = output_key
        job.output_filename = output_filename
        job.content_type = "text/markdown; charset=utf-8"
        job.original_size_bytes = md_res.original_pdf_bytes_len
        job.optimized_size_bytes = md_res.markdown_bytes_len
        job.compression_ratio_pct = md_res.compression_ratio_pct

        return {
            "mode": "pdf_to_markdown",
            "original_pdf_bytes": md_res.original_pdf_bytes_len,
            "markdown_bytes": md_res.markdown_bytes_len,
            "pages": md_res.page_count,
            "extracted_chars": md_res.extracted_chars,
        }

    raw_input = raw_bytes.decode("utf-8")
    template_slug = params.get("template_slug")
    html_wrapper = None
    if template_slug:
        template = db.scalar(select(ReportTemplate).where(ReportTemplate.slug == template_slug))
        if template:
            html_wrapper = template.html_wrapper

    result = generate_and_optimize_pdf(
        content=raw_input,
        content_format=params.get("content_format", "markdown"),
        title=job.title or "Iratkohó Riport",
        html_wrapper=html_wrapper,
        optimization_profile=params.get("optimization_profile", "balanced"),
    )

    output_filename = f"{stem}.pdf"
    output_key = f"pdf/{job.id}/{output_filename}"
    storage.upload_bytes(
        bucket=storage.outputs_bucket,
        key=output_key,
        data=result.pdf_bytes,
        content_type="application/pdf",
    )

    job.output_bucket = storage.outputs_bucket
    job.output_key = output_key
    job.output_filename = output_filename
    job.content_type = "application/pdf"
    job.original_size_bytes = result.raw_pdf_bytes_len
    job.optimized_size_bytes = result.optimized_bytes_len
    job.compression_ratio_pct = result.compression_ratio_pct

    return {
        "mode": "generate",
        "raw_pdf_bytes": result.raw_pdf_bytes_len,
        "optimized_bytes": result.optimized_bytes_len,
        "compression_ratio_pct": result.compression_ratio_pct,
        "pages": result.page_count,
        "images_resampled": result.images_resampled,
    }


def _execute_image_job(job: Job, storage: StorageClient) -> dict:
    raw_bytes = storage.download_bytes(job.input_bucket, job.input_key)
    params = job.params or {}
    result = optimize_image_bytes(
        raw_bytes=raw_bytes,
        target_size_kb=int(params.get("target_size_kb", 150)),
        output_format=str(params.get("output_format", "webp")),
        watermark_text=params.get("watermark_text"),
    )

    stem = job.original_filename.rsplit(".", 1)[0]
    output_filename = f"{stem}_opt.{result.output_format}"
    output_key = f"image/{job.id}/{output_filename}"
    storage.upload_bytes(
        bucket=storage.outputs_bucket,
        key=output_key,
        data=result.image_bytes,
        content_type=result.content_type,
    )

    job.output_bucket = storage.outputs_bucket
    job.output_key = output_key
    job.output_filename = output_filename
    job.content_type = result.content_type
    job.original_size_bytes = result.original_size_bytes
    job.optimized_size_bytes = result.optimized_size_bytes
    job.compression_ratio_pct = result.compression_ratio_pct

    return {
        "original_bytes": result.original_size_bytes,
        "optimized_bytes": result.optimized_size_bytes,
        "compression_ratio_pct": result.compression_ratio_pct,
        "final_quality": result.final_quality,
        "final_dimensions": list(result.final_dimensions),
        "watermark_applied": result.watermark_applied,
        "watermark_tone": result.watermark_tone,
    }


def _execute_batch_job(job: Job, storage: StorageClient) -> dict:
    manifest_bytes = storage.download_bytes(job.input_bucket, job.input_key)
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    items_data: list[tuple[str, bytes]] = []
    for item in manifest.get("items", []):
        data = storage.download_bytes(job.input_bucket, item["key"])
        items_data.append((item["filename"], data))

    params = job.params or {}
    result = process_batch_items(
        items=items_data,
        optimization_profile=str(params.get("optimization_profile", "balanced")),
        target_size_kb=int(params.get("target_size_kb", 150)),
        output_format=str(params.get("output_format", "webp")),
        watermark_text=params.get("watermark_text"),
    )

    output_filename = job.original_filename if job.original_filename.endswith(".zip") else f"{job.id}.zip"
    output_key = f"batch/{job.id}/{output_filename}"
    storage.upload_bytes(
        bucket=storage.outputs_bucket,
        key=output_key,
        data=result.zip_bytes,
        content_type="application/zip",
    )

    job.output_bucket = storage.outputs_bucket
    job.output_key = output_key
    job.output_filename = output_filename
    job.content_type = "application/zip"
    job.original_size_bytes = result.original_total_bytes
    job.optimized_size_bytes = result.optimized_total_bytes
    job.compression_ratio_pct = result.compression_ratio_pct

    return {
        "item_count": len(result.processed_items),
        "original_bytes": result.original_total_bytes,
        "optimized_bytes": result.optimized_total_bytes,
        "compression_ratio_pct": result.compression_ratio_pct,
    }


def process_single_job(job_id: str, queue: QueueClient, storage: StorageClient) -> None:
    session_factory = get_session_factory()
    heartbeat = HeartbeatManager(queue, job_id)
    heartbeat.start()
    WORKER_ACTIVE_JOBS.inc()
    start = time.perf_counter()

    try:
        with session_factory() as db:
            job = db.get(Job, job_id)
            if not job:
                logger.warning("job_not_found", job_id=job_id)
                queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                return

            structlog.contextvars.clear_contextvars()
            structlog.contextvars.bind_contextvars(
                job_id=job.id,
                correlation_id=job.correlation_id,
                worker_id=WORKER_ID,
            )

            prev_status = job.status
            job.status = JobStatus.PROCESSING.value
            job.worker_id = WORKER_ID
            job.started_at = utcnow()
            job.updated_at = utcnow()
            record_event(
                db,
                job,
                event_type="JOB_STARTED",
                status_from=prev_status,
                status_to=JobStatus.PROCESSING.value,
                message=f"Feldolgozás elindítva ({job.retry_count + 1}/{job.max_retries}. kísérlet).",
                details={"worker_id": WORKER_ID},
            )
            db.commit()

            try:
                if job.simulate_failure:
                    raise RuntimeError("Szimulált feldolgozási hiba (simulate_failure=True).")

                if job.job_type == JobType.PDF.value:
                    details = _execute_pdf_job(db, job, storage)
                elif job.job_type == JobType.IMAGE.value:
                    details = _execute_image_job(job, storage)
                elif job.job_type == JobType.BATCH.value:
                    details = _execute_batch_job(job, storage)
                else:
                    raise ValueError(f"Ismeretlen job_type: {job.job_type}")

                duration = time.perf_counter() - start
                job.status = JobStatus.DONE.value
                job.error_message = None
                job.finished_at = utcnow()
                job.updated_at = utcnow()
                record_event(
                    db,
                    job,
                    event_type="JOB_COMPLETED",
                    status_from=JobStatus.PROCESSING.value,
                    status_to=JobStatus.DONE.value,
                    message=f"Feldolgozás sikeres ({duration:.2f}s).",
                    details=details,
                )
                db.commit()
                queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)

                WORKER_JOBS_TOTAL.labels(job_type=job.job_type, outcome="done").inc()
                WORKER_JOB_DURATION_SECONDS.labels(job_type=job.job_type).observe(duration)
                saved = max(0, (job.original_size_bytes or 0) - (job.optimized_size_bytes or 0))
                if saved > 0:
                    WORKER_BYTES_SAVED_TOTAL.labels(job_type=job.job_type).inc(saved)

                logger.info(
                    "job_completed",
                    job_type=job.job_type,
                    duration_s=round(duration, 3),
                    saved_bytes=saved,
                    compression_ratio_pct=job.compression_ratio_pct,
                )
            except Exception as exc:
                duration = time.perf_counter() - start
                transition = decide_failure_transition(job.retry_count, job.max_retries)
                job.retry_count = transition.new_retry_count
                job.status = transition.next_status.value
                job.error_message = str(exc)
                job.updated_at = utcnow()

                if transition.should_requeue:
                    record_event(
                        db,
                        job,
                        event_type="JOB_RETRY_SCHEDULED",
                        status_from=JobStatus.PROCESSING.value,
                        status_to=JobStatus.PENDING.value,
                        message=(
                            f"Hiba ({exc}); újrapróbálás ütemezve "
                            f"({job.retry_count}/{job.max_retries}) {transition.backoff_seconds:.1f}s múlva."
                        ),
                        details={"backoff_seconds": transition.backoff_seconds},
                    )
                    db.commit()
                    WORKER_RETRIES_TOTAL.labels(job_type=job.job_type).inc()
                    WORKER_JOBS_TOTAL.labels(job_type=job.job_type, outcome="failed").inc()
                    logger.warning(
                        "job_failed_retrying",
                        job_type=job.job_type,
                        retry_count=job.retry_count,
                        backoff_seconds=transition.backoff_seconds,
                        error=str(exc),
                    )
                    # Backoff várakozás, majd visszatétel a pending sorba
                    time.sleep(transition.backoff_seconds)
                    queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                    queue.enqueue_job(job_id)
                else:
                    job.finished_at = utcnow()
                    record_event(
                        db,
                        job,
                        event_type="JOB_DEAD_LETTER",
                        status_from=JobStatus.PROCESSING.value,
                        status_to=JobStatus.DEAD_LETTER.value,
                        message=(
                            f"Max újrapróbálás ({job.max_retries}) kimerült; "
                            f"feladat DEAD_LETTER sorba került. Utolsó hiba: {exc}"
                        ),
                        details={"final_error": str(exc)},
                    )
                    db.commit()
                    queue.client.lrem(PROCESSING_QUEUE_KEY, 1, job_id)
                    queue.client.lpush(DLQ_QUEUE_KEY, job_id)
                    WORKER_JOBS_TOTAL.labels(job_type=job.job_type, outcome="dead_letter").inc()
                    WORKER_JOB_DURATION_SECONDS.labels(job_type=job.job_type).observe(duration)
                    logger.error(
                        "job_moved_to_dlq",
                        job_type=job.job_type,
                        retry_count=job.retry_count,
                        error=str(exc),
                    )
    finally:
        heartbeat.stop()
        WORKER_ACTIVE_JOBS.dec()


def main() -> None:
    stop_event = threading.Event()

    def _handle_signal(signum, _frame):
        logger.info("worker_shutdown_signal", signal=signum, worker_id=WORKER_ID)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    start_metrics_server(METRICS_PORT)
    logger.info("worker_started", worker_id=WORKER_ID, metrics_port=METRICS_PORT)

    queue = get_queue_client()
    storage = get_storage_client()

    reaper_thread = threading.Thread(
        target=run_stuck_job_reaper,
        args=(stop_event, queue),
        daemon=True,
    )
    reaper_thread.start()

    while not stop_event.is_set():
        try:
            job_id = queue.client.blmove(
                PENDING_QUEUE_KEY,
                PROCESSING_QUEUE_KEY,
                timeout=2,
                src="RIGHT",
                dest="LEFT",
            )
            if job_id:
                process_single_job(job_id, queue, storage)
        except Exception as exc:
            logger.error("worker_loop_error", error=str(exc))
            time.sleep(2.0)

    logger.info("worker_stopped", worker_id=WORKER_ID)


if __name__ == "__main__":
    main()
