from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.api.main import app
from services.shared.database import Base, get_db
from services.shared.models import Job, JobStatus, ReportTemplate
from services.shared.queue import get_queue_client
from services.shared.storage import get_storage_client


class FakeStorage:
    def __init__(self) -> None:
        self.uploads_bucket = "test-uploads"
        self.outputs_bucket = "test-outputs"
        self.objects: dict[tuple[str, str], bytes] = {}

    def upload_bytes(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> int:
        self.objects[(bucket, key)] = data
        return len(data)

    def download_bytes(self, bucket: str, key: str) -> bytes:
        return self.objects[(bucket, key)]

    def health_check(self) -> tuple[bool, str]:
        return True, "ok"


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[str] = []

    def enqueue_job(self, job_id: str) -> int:
        self.items.append(job_id)
        return len(self.items)

    def queue_length(self) -> int:
        return len(self.items)

    def health_check(self) -> tuple[bool, str]:
        return True, "ok"


@pytest.fixture()
def client() -> Generator[tuple[TestClient, FakeStorage, FakeQueue, sessionmaker], None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSessionLocal() as db:
        db.add(
            ReportTemplate(
                slug="heti-devops-riport",
                name="Heti DevOps Riport",
                description="Teszt sablon",
                category="operations",
                default_markdown="# Riport\n",
                html_wrapper="<html><body>{{ body }}</body></html>",
            )
        )
        db.commit()

    fake_storage = FakeStorage()
    fake_queue = FakeQueue()

    def override_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage_client] = lambda: fake_storage
    app.dependency_overrides[get_queue_client] = lambda: fake_queue

    try:
        with TestClient(app) as tc:
            yield tc, fake_storage, fake_queue, TestingSessionLocal
    finally:
        app.dependency_overrides.clear()


@pytest.mark.integration
def test_health_live_and_templates_and_stats(client):
    tc, _, _, _ = client
    res_live = tc.get("/health/live")
    assert res_live.status_code == 200
    assert res_live.json()["status"] == "alive"
    assert "X-Correlation-ID" in res_live.headers

    res_tpl = tc.get("/api/v1/templates")
    assert res_tpl.status_code == 200
    assert len(res_tpl.json()) == 1
    assert res_tpl.json()[0]["slug"] == "heti-devops-riport"

    res_stats = tc.get("/api/v1/stats")
    assert res_stats.status_code == 200
    assert res_stats.json()["total_jobs"] == 0


@pytest.mark.integration
def test_pdf_job_creation_and_validation_errors(client):
    tc, fake_storage, fake_queue, _ = client

    # Validáció: üres tartalom -> 422
    bad_res = tc.post("/api/v1/jobs/pdf", json={"title": "Üres", "content": ""})
    assert bad_res.status_code == 422

    # Nem létező sablon -> 404
    missing_tpl = tc.post(
        "/api/v1/jobs/pdf",
        json={"title": "Rossz sablon", "content": "# Hello", "template_slug": "nem-letezik"},
    )
    assert missing_tpl.status_code == 404

    # Érvényes PDF job -> 202
    ok_res = tc.post(
        "/api/v1/jobs/pdf",
        json={
            "title": "Integrációs PDF",
            "content": "# Teszt\nTartalom",
            "template_slug": "heti-devops-riport",
            "optimization_profile": "balanced",
        },
    )
    assert ok_res.status_code == 202
    job_data = ok_res.json()
    assert job_data["status"] == "PENDING"
    assert job_data["id"] in fake_queue.items
    assert len(fake_storage.objects) == 1

    # Még nem kész job letöltése -> 409
    dl_res = tc.get(f"/api/v1/jobs/{job_data['id']}/download")
    assert dl_res.status_code == 409


@pytest.mark.integration
def test_image_job_validation_and_job_not_found(client):
    tc, _, _, _ = client

    # Nem létező job -> 404
    assert tc.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000").status_code == 404

    # Tiltott fájlkiterjesztés -> 422
    bad_ext = tc.post(
        "/api/v1/jobs/image",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        data={"target_size_kb": "100", "output_format": "webp"},
    )
    assert bad_ext.status_code == 422

    # Üres fájl -> 422
    empty = tc.post(
        "/api/v1/jobs/image",
        files={"file": ("empty.png", b"", "image/png")},
        data={"target_size_kb": "100", "output_format": "webp"},
    )
    assert empty.status_code == 422


@pytest.mark.integration
def test_retry_endpoint_only_allows_failed_or_dead_letter(client):
    tc, _, fake_queue, session_factory = client

    create_res = tc.post(
        "/api/v1/jobs/pdf",
        json={"title": "Retry teszt", "content": "# Retry", "simulate_failure": True},
    )
    job_id = create_res.json()["id"]

    # PENDING állapotban 409 Conflict
    assert tc.post(f"/api/v1/jobs/{job_id}/retry").status_code == 409

    # Átállítjuk DEAD_LETTER állapotba DB-ben, majd /retry
    with session_factory() as db:
        job = db.get(Job, job_id)
        job.status = JobStatus.DEAD_LETTER.value
        job.retry_count = 3
        job.error_message = "Szimulált hiba"
        db.commit()

    retry_res = tc.post(f"/api/v1/jobs/{job_id}/retry")
    assert retry_res.status_code == 200
    body = retry_res.json()
    assert body["status"] == "PENDING"
    assert body["retry_count"] == 0
    assert body["simulate_failure"] is False
    assert fake_queue.items.count(job_id) == 2


@pytest.mark.integration
def test_pdf_upload_optimize_and_to_markdown_validation_and_creation(client):
    tc, fake_storage, fake_queue, _ = client

    # Rossz kiterjesztés -> 422
    bad_ext = tc.post(
        "/api/v1/jobs/pdf/optimize",
        files={"file": ("not_a_pdf.txt", b"%PDF-1.4\n", "text/plain")},
    )
    assert bad_ext.status_code == 422

    # Hamis PDF (hiányzó %PDF- fejléc) -> 422
    bad_magic = tc.post(
        "/api/v1/jobs/pdf/to-markdown",
        files={"file": ("fake.pdf", b"hello world", "application/pdf")},
    )
    assert bad_magic.status_code == 422

    # Érvényes PDF feltöltés tömörítésre -> 202
    opt_res = tc.post(
        "/api/v1/jobs/pdf/optimize",
        files={"file": ("big_report.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"optimization_profile": "aggressive"},
    )
    assert opt_res.status_code == 202
    opt_job = opt_res.json()
    assert opt_job["status"] == "PENDING"
    assert opt_job["id"] in fake_queue.items

    # Érvényes PDF feltöltés Markdown konverzióra -> 202
    md_res = tc.post(
        "/api/v1/jobs/pdf/to-markdown",
        files={"file": ("notes.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"include_page_headers": "true"},
    )
    assert md_res.status_code == 202
    md_job = md_res.json()
    assert md_job["status"] == "PENDING"
    assert md_job["id"] in fake_queue.items
    assert len(fake_storage.objects) == 2
