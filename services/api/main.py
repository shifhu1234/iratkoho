import json
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

import structlog
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from services.api.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    JOBS_RETRIED_TOTAL,
    JOBS_SUBMITTED_TOTAL,
    QUEUE_PENDING_GAUGE,
)
from services.shared.config import get_settings
from services.shared.database import check_db_health, get_db
from services.shared.logging_config import configure_logging, get_logger
from services.shared.models import Job, JobEvent, JobStatus, JobType, ReportTemplate, utcnow
from services.shared.queue import QueueClient, get_queue_client
from services.shared.schemas import (
    HealthComponent,
    JobDetailResponse,
    JobListResponse,
    JobResponse,
    PDFJobCreate,
    ReadinessResponse,
    ReportTemplateResponse,
    StatsResponse,
)
from services.shared.storage import StorageClient, get_storage_client

settings = get_settings()
configure_logging(log_level=settings.log_level, service_name="iratkoho-api")
logger = get_logger("iratkoho.api")

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"}
FILENAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_filename(name: str, fallback: str = "file") -> str:
    cleaned = FILENAME_SAFE_RE.sub("_", (name or "").strip()).strip("._")
    return cleaned[:180] if cleaned else fallback


def record_event(
    db: Session,
    job: Job,
    event_type: str,
    message: str,
    status_from: str | None = None,
    status_to: str | None = None,
    details: dict | None = None,
) -> JobEvent:
    event = JobEvent(
        job_id=job.id,
        event_type=event_type,
        status_from=status_from,
        status_to=status_to,
        message=message,
        details=details or {},
    )
    db.add(event)
    return event


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("api_starting", app_env=settings.app_env, version=settings.app_version)
    yield
    logger.info("api_stopping")


app = FastAPI(
    title="Iratkohó API",
    description="Aszinkron Dokumentum- & Riportgeneráló és Képoptimalizáló Motor",
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context_and_metrics_middleware(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    request.state.correlation_id = correlation_id
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(correlation_id=correlation_id)

    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Correlation-ID"] = correlation_id
        return response
    finally:
        duration = time.perf_counter() - start
        route = request.scope.get("route")
        route_path = route.path if route else request.url.path
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            path=route_path,
            status_code=str(status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            path=route_path,
        ).observe(duration)
        if route_path not in ("/health/live", "/metrics"):
            logger.info(
                "http_request",
                method=request.method,
                path=route_path,
                status_code=status_code,
                duration_ms=round(duration * 1000, 2),
            )


@app.get("/health/live", tags=["Health"])
def health_live():
    return {"status": "alive", "service": "iratkoho-api", "version": settings.app_version}


@app.get("/health/ready", response_model=ReadinessResponse, tags=["Health"])
def health_ready(
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    db_ok, db_detail = check_db_health()
    redis_ok, redis_detail = queue.health_check()
    minio_ok, minio_detail = storage.health_check()

    checks = {
        "database": HealthComponent(status="ok" if db_ok else "error", detail=db_detail),
        "redis": HealthComponent(status="ok" if redis_ok else "error", detail=redis_detail),
        "minio": HealthComponent(status="ok" if minio_ok else "error", detail=minio_detail),
    }
    all_ok = db_ok and redis_ok and minio_ok
    payload = ReadinessResponse(status="ready" if all_ok else "degraded", checks=checks)
    if not all_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
        )
    return payload


@app.get("/metrics", tags=["Observability"])
def metrics(queue: QueueClient = Depends(get_queue_client)):
    try:
        QUEUE_PENDING_GAUGE.set(queue.queue_length())
    except Exception:
        pass
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/v1/templates", response_model=list[ReportTemplateResponse], tags=["Templates"])
def list_templates(db: Session = Depends(get_db)):
    templates = db.scalars(select(ReportTemplate).order_by(ReportTemplate.id)).all()
    return list(templates)


@app.post(
    "/api/v1/jobs/pdf",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Jobs"],
)
def create_pdf_job(
    payload: PDFJobCreate,
    request: Request,
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    if payload.simulate_failure and not settings.simulate_failure_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A simulate_failure mód ebben a környezetben le van tiltva.",
        )

    if payload.template_slug:
        template = db.scalar(
            select(ReportTemplate).where(ReportTemplate.slug == payload.template_slug)
        )
        if not template:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Nem található riport sablon: {payload.template_slug}",
            )

    job_id = str(uuid.uuid4())
    ext = "md" if payload.content_format == "markdown" else "html"
    safe_title = sanitize_filename(payload.title, fallback="riport")
    original_filename = f"{safe_title}.{ext}"
    input_key = f"pdf/{job_id}/{original_filename}"
    raw_bytes = payload.content.encode("utf-8")

    storage.upload_bytes(
        bucket=storage.uploads_bucket,
        key=input_key,
        data=raw_bytes,
        content_type="text/markdown" if ext == "md" else "text/html",
    )

    job = Job(
        id=job_id,
        job_type=JobType.PDF.value,
        status=JobStatus.PENDING.value,
        title=payload.title,
        original_filename=original_filename,
        content_type="application/pdf",
        input_bucket=storage.uploads_bucket,
        input_key=input_key,
        original_size_bytes=len(raw_bytes),
        params={
            "content_format": payload.content_format,
            "template_slug": payload.template_slug,
            "optimization_profile": payload.optimization_profile,
        },
        max_retries=settings.default_max_retries,
        correlation_id=getattr(request.state, "correlation_id", None),
        simulate_failure=payload.simulate_failure,
    )
    db.add(job)
    record_event(
        db,
        job,
        event_type="JOB_CREATED",
        status_to=JobStatus.PENDING.value,
        message="PDF riport feladat létrehozva és várólistára helyezve.",
        details={"optimization_profile": payload.optimization_profile, "template_slug": payload.template_slug},
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_SUBMITTED_TOTAL.labels(job_type=JobType.PDF.value).inc()
    logger.info("job_enqueued", job_id=job.id, job_type="pdf", size_bytes=len(raw_bytes))
    return job


async def _read_and_validate_pdf_upload(file: UploadFile) -> tuple[str, bytes]:
    raw_bytes = await file.read()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Üres PDF fájl nem tölthető fel.",
        )
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"A fájl mérete meghaladja a limitet ({settings.max_upload_size_mb} MB).",
        )

    safe_name = sanitize_filename(file.filename or "document.pdf", fallback="document.pdf")
    ext = "." + safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext != ".pdf":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Csak .pdf kiterjesztésű fájl tölthető fel erre a végpontra.",
        )
    if not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A feltöltött fájl nem érvényes PDF dokumentum (hiányzó %PDF fejléc).",
        )
    return safe_name, raw_bytes


@app.post(
    "/api/v1/jobs/pdf/optimize",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Jobs"],
)
async def create_pdf_optimize_job(
    request: Request,
    file: UploadFile = File(...),
    optimization_profile: Literal["balanced", "aggressive"] = Form(default="balanced"),
    title: str | None = Form(default=None, max_length=200),
    simulate_failure: bool = Form(default=False),
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    if simulate_failure and not settings.simulate_failure_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A simulate_failure mód ebben a környezetben le van tiltva.",
        )

    safe_name, raw_bytes = await _read_and_validate_pdf_upload(file)
    job_id = str(uuid.uuid4())
    input_key = f"pdf/{job_id}/{safe_name}"
    storage.upload_bytes(
        bucket=storage.uploads_bucket,
        key=input_key,
        data=raw_bytes,
        content_type="application/pdf",
    )

    clean_title = (title or "").strip() or f"PDF tömörítés: {safe_name}"
    job = Job(
        id=job_id,
        job_type=JobType.PDF.value,
        status=JobStatus.PENDING.value,
        title=clean_title,
        original_filename=safe_name,
        content_type="application/pdf",
        input_bucket=storage.uploads_bucket,
        input_key=input_key,
        original_size_bytes=len(raw_bytes),
        params={
            "mode": "optimize_upload",
            "optimization_profile": optimization_profile,
        },
        max_retries=settings.default_max_retries,
        correlation_id=getattr(request.state, "correlation_id", None),
        simulate_failure=simulate_failure,
    )
    db.add(job)
    record_event(
        db,
        job,
        event_type="JOB_CREATED",
        status_to=JobStatus.PENDING.value,
        message="PDF tömörítési feladat létrehozva és várólistára helyezve.",
        details={"mode": "optimize_upload", "optimization_profile": optimization_profile},
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_SUBMITTED_TOTAL.labels(job_type=JobType.PDF.value).inc()
    logger.info("job_enqueued", job_id=job.id, job_type="pdf", mode="optimize_upload", size_bytes=len(raw_bytes))
    return job


@app.post(
    "/api/v1/jobs/pdf/to-markdown",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Jobs"],
)
async def create_pdf_to_markdown_job(
    request: Request,
    file: UploadFile = File(...),
    include_page_headers: bool = Form(default=True),
    simulate_failure: bool = Form(default=False),
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    if simulate_failure and not settings.simulate_failure_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A simulate_failure mód ebben a környezetben le van tiltva.",
        )

    safe_name, raw_bytes = await _read_and_validate_pdf_upload(file)
    job_id = str(uuid.uuid4())
    input_key = f"pdf/{job_id}/{safe_name}"
    storage.upload_bytes(
        bucket=storage.uploads_bucket,
        key=input_key,
        data=raw_bytes,
        content_type="application/pdf",
    )

    job = Job(
        id=job_id,
        job_type=JobType.PDF.value,
        status=JobStatus.PENDING.value,
        title=f"PDF → Markdown: {safe_name}",
        original_filename=safe_name,
        content_type="text/markdown; charset=utf-8",
        input_bucket=storage.uploads_bucket,
        input_key=input_key,
        original_size_bytes=len(raw_bytes),
        params={
            "mode": "pdf_to_markdown",
            "include_page_headers": include_page_headers,
        },
        max_retries=settings.default_max_retries,
        correlation_id=getattr(request.state, "correlation_id", None),
        simulate_failure=simulate_failure,
    )
    db.add(job)
    record_event(
        db,
        job,
        event_type="JOB_CREATED",
        status_to=JobStatus.PENDING.value,
        message="PDF → Markdown konvertálási feladat létrehozva és várólistára helyezve.",
        details={"mode": "pdf_to_markdown", "include_page_headers": include_page_headers},
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_SUBMITTED_TOTAL.labels(job_type=JobType.PDF.value).inc()
    logger.info("job_enqueued", job_id=job.id, job_type="pdf", mode="pdf_to_markdown", size_bytes=len(raw_bytes))
    return job


@app.post(
    "/api/v1/jobs/image",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Jobs"],
)
async def create_image_job(
    request: Request,
    file: UploadFile = File(...),
    target_size_kb: int = Form(default=150, ge=10, le=10240),
    output_format: Literal["webp", "jpeg", "png"] = Form(default="webp"),
    watermark_text: str | None = Form(default=None, max_length=120),
    simulate_failure: bool = Form(default=False),
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    if simulate_failure and not settings.simulate_failure_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A simulate_failure mód ebben a környezetben le van tiltva.",
        )

    raw_bytes = await file.read()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Üres fájl nem tölthető fel.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"A fájl mérete meghaladja a limitet ({settings.max_upload_size_mb} MB).",
        )

    safe_name = sanitize_filename(file.filename or "image.png", fallback="image.png")
    ext = "." + safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Nem támogatott képformátum ({ext or 'ismeretlen'}). Támogatott: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}",
        )

    job_id = str(uuid.uuid4())
    input_key = f"image/{job_id}/{safe_name}"
    storage.upload_bytes(
        bucket=storage.uploads_bucket,
        key=input_key,
        data=raw_bytes,
        content_type=file.content_type or "application/octet-stream",
    )

    job = Job(
        id=job_id,
        job_type=JobType.IMAGE.value,
        status=JobStatus.PENDING.value,
        title=f"Képoptimalizálás: {safe_name}",
        original_filename=safe_name,
        content_type=f"image/{output_format}",
        input_bucket=storage.uploads_bucket,
        input_key=input_key,
        original_size_bytes=len(raw_bytes),
        params={
            "target_size_kb": target_size_kb,
            "output_format": output_format,
            "watermark_text": (watermark_text or "").strip() or None,
        },
        max_retries=settings.default_max_retries,
        correlation_id=getattr(request.state, "correlation_id", None),
        simulate_failure=simulate_failure,
    )
    db.add(job)
    record_event(
        db,
        job,
        event_type="JOB_CREATED",
        status_to=JobStatus.PENDING.value,
        message="Képoptimalizálási feladat létrehozva és várólistára helyezve.",
        details={"target_size_kb": target_size_kb, "output_format": output_format},
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_SUBMITTED_TOTAL.labels(job_type=JobType.IMAGE.value).inc()
    logger.info("job_enqueued", job_id=job.id, job_type="image", size_bytes=len(raw_bytes))
    return job


@app.post(
    "/api/v1/jobs/batch",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Jobs"],
)
async def create_batch_job(
    request: Request,
    files: list[UploadFile] = File(...),
    title: str = Form(default="Kötegelt Export"),
    optimization_profile: Literal["balanced", "aggressive"] = Form(default="balanced"),
    target_size_kb: int = Form(default=150, ge=10, le=10240),
    output_format: Literal["webp", "jpeg", "png"] = Form(default="webp"),
    watermark_text: str | None = Form(default=None, max_length=120),
    simulate_failure: bool = Form(default=False),
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
    queue: QueueClient = Depends(get_queue_client),
):
    if simulate_failure and not settings.simulate_failure_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A simulate_failure mód ebben a környezetben le van tiltva.",
        )
    if not files or len(files) > 20:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Legalább 1 és legfeljebb 20 fájl tölthető fel egy kötegelt feladatban.",
        )

    job_id = str(uuid.uuid4())
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    total_size = 0
    manifest_items = []

    for idx, upload in enumerate(files):
        data = await upload.read()
        if not data:
            continue
        total_size += len(data)
        if total_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"A kötegelt feltöltés összmérete meghaladja a limitet ({settings.max_upload_size_mb} MB).",
            )
        safe_name = sanitize_filename(upload.filename or f"item_{idx}", fallback=f"item_{idx}")
        key = f"batch/{job_id}/items/{idx}_{safe_name}"
        storage.upload_bytes(
            bucket=storage.uploads_bucket,
            key=key,
            data=data,
            content_type=upload.content_type or "application/octet-stream",
        )
        manifest_items.append(
            {
                "filename": safe_name,
                "key": key,
                "size_bytes": len(data),
                "content_type": upload.content_type or "application/octet-stream",
            }
        )

    if not manifest_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nem érkezett feldolgozható, nem üres fájl.",
        )

    manifest_key = f"batch/{job_id}/manifest.json"
    manifest_bytes = json.dumps({"items": manifest_items}, ensure_ascii=False).encode("utf-8")
    storage.upload_bytes(
        bucket=storage.uploads_bucket,
        key=manifest_key,
        data=manifest_bytes,
        content_type="application/json",
    )

    job = Job(
        id=job_id,
        job_type=JobType.BATCH.value,
        status=JobStatus.PENDING.value,
        title=title,
        original_filename=f"{sanitize_filename(title, 'batch')}_{len(manifest_items)}_fajl.zip",
        content_type="application/zip",
        input_bucket=storage.uploads_bucket,
        input_key=manifest_key,
        original_size_bytes=total_size,
        params={
            "item_count": len(manifest_items),
            "optimization_profile": optimization_profile,
            "target_size_kb": target_size_kb,
            "output_format": output_format,
            "watermark_text": (watermark_text or "").strip() or None,
        },
        max_retries=settings.default_max_retries,
        correlation_id=getattr(request.state, "correlation_id", None),
        simulate_failure=simulate_failure,
    )
    db.add(job)
    record_event(
        db,
        job,
        event_type="JOB_CREATED",
        status_to=JobStatus.PENDING.value,
        message=f"Kötegelt feladat ({len(manifest_items)} fájl) létrehozva és várólistára helyezve.",
        details={"item_count": len(manifest_items)},
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_SUBMITTED_TOTAL.labels(job_type=JobType.BATCH.value).inc()
    logger.info("job_enqueued", job_id=job.id, job_type="batch", items=len(manifest_items))
    return job


@app.get("/api/v1/jobs", response_model=JobListResponse, tags=["Jobs"])
def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    job_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Job)
    count_stmt = select(func.count(Job.id))

    if status_filter:
        stmt = stmt.where(Job.status == status_filter)
        count_stmt = count_stmt.where(Job.status == status_filter)
    if job_type:
        stmt = stmt.where(Job.job_type == job_type)
        count_stmt = count_stmt.where(Job.job_type == job_type)

    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.order_by(Job.created_at.desc()).offset(offset).limit(limit)).all()
    return JobListResponse(total=total, items=list(items))


@app.get("/api/v1/jobs/{job_id}", response_model=JobDetailResponse, tags=["Jobs"])
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.scalar(
        select(Job).options(selectinload(Job.events)).where(Job.id == job_id)
    )
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A keresett feladat nem található.")
    return job


@app.get("/api/v1/jobs/{job_id}/download", tags=["Jobs"])
def download_job_output(
    job_id: str,
    db: Session = Depends(get_db),
    storage: StorageClient = Depends(get_storage_client),
):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A keresett feladat nem található.")
    if job.status != JobStatus.DONE.value or not job.output_bucket or not job.output_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A feladat még nem tölthető le (aktuális állapot: {job.status}).",
        )

    data = storage.download_bytes(job.output_bucket, job.output_key)
    filename = job.output_filename or f"{job.id}.bin"
    return Response(
        content=data,
        media_type=job.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/v1/jobs/{job_id}/retry", response_model=JobResponse, tags=["Jobs"])
def retry_job(
    job_id: str,
    db: Session = Depends(get_db),
    queue: QueueClient = Depends(get_queue_client),
):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="A keresett feladat nem található.")
    if job.status not in (JobStatus.FAILED.value, JobStatus.DEAD_LETTER.value):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Csak FAILED vagy DEAD_LETTER állapotú feladat próbálható újra (aktuális: {job.status}).",
        )

    previous_status = job.status
    job.status = JobStatus.PENDING.value
    job.retry_count = 0
    job.error_message = None
    job.simulate_failure = False
    job.started_at = None
    job.finished_at = None
    job.updated_at = utcnow()

    record_event(
        db,
        job,
        event_type="JOB_MANUAL_RETRY",
        status_from=previous_status,
        status_to=JobStatus.PENDING.value,
        message="Feladat manuálisan újrapróbálva (hibaszimuláció kikapcsolva, visszatéve a sorba).",
    )
    db.commit()
    db.refresh(job)

    queue.enqueue_job(job.id)
    JOBS_RETRIED_TOTAL.inc()
    logger.info("job_retried", job_id=job.id, previous_status=previous_status)
    return job


@app.get("/api/v1/stats", response_model=StatsResponse, tags=["Stats"])
def get_stats(
    db: Session = Depends(get_db),
    queue: QueueClient = Depends(get_queue_client),
):
    status_counts = dict(
        db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status)).all()
    )
    done_totals = db.execute(
        select(
            func.coalesce(func.sum(Job.original_size_bytes), 0),
            func.coalesce(func.sum(Job.optimized_size_bytes), 0),
            func.coalesce(func.avg(Job.compression_ratio_pct), 0.0),
        ).where(Job.status == JobStatus.DONE.value, Job.optimized_size_bytes.is_not(None))
    ).one()

    total_orig = int(done_totals[0] or 0)
    total_opt = int(done_totals[1] or 0)
    avg_ratio = round(float(done_totals[2] or 0.0), 2)
    saved_bytes = max(0, total_orig - total_opt)

    try:
        q_len = queue.queue_length()
    except Exception:
        q_len = 0

    return StatsResponse(
        total_jobs=sum(status_counts.values()),
        pending_jobs=status_counts.get(JobStatus.PENDING.value, 0),
        processing_jobs=status_counts.get(JobStatus.PROCESSING.value, 0),
        done_jobs=status_counts.get(JobStatus.DONE.value, 0),
        failed_jobs=status_counts.get(JobStatus.FAILED.value, 0),
        dead_letter_jobs=status_counts.get(JobStatus.DEAD_LETTER.value, 0),
        queue_length=q_len,
        total_original_bytes=total_orig,
        total_optimized_bytes=total_opt,
        total_saved_bytes=saved_bytes,
        total_saved_mb=round(saved_bytes / (1024 * 1024), 3),
        avg_compression_ratio_pct=avg_ratio,
    )
