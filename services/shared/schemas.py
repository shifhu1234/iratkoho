from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PDFJobCreate(BaseModel):
    title: str = Field(default="Iratkohó Riport", min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=2_000_000, description="Markdown vagy HTML tartalom")
    content_format: Literal["markdown", "html"] = "markdown"
    template_slug: str | None = Field(default=None, max_length=80)
    optimization_profile: Literal["balanced", "aggressive"] = "balanced"
    simulate_failure: bool = False


class JobEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    status_from: str | None = None
    status_to: str | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_type: str
    status: str
    title: str | None = None
    original_filename: str
    output_filename: str | None = None
    content_type: str | None = None
    original_size_bytes: int
    optimized_size_bytes: int | None = None
    compression_ratio_pct: float | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    retry_count: int
    max_retries: int
    error_message: str | None = None
    correlation_id: str | None = None
    simulate_failure: bool
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class JobDetailResponse(JobResponse):
    events: list[JobEventResponse] = Field(default_factory=list)


class JobListResponse(BaseModel):
    total: int
    items: list[JobResponse]


class ReportTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    description: str
    category: str
    default_markdown: str


class StatsResponse(BaseModel):
    total_jobs: int
    pending_jobs: int
    processing_jobs: int
    done_jobs: int
    failed_jobs: int
    dead_letter_jobs: int
    queue_length: int
    total_original_bytes: int
    total_optimized_bytes: int
    total_saved_bytes: int
    total_saved_mb: float
    avg_compression_ratio_pct: float


class HealthComponent(BaseModel):
    status: Literal["ok", "error"]
    detail: str | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    checks: dict[str, HealthComponent]
