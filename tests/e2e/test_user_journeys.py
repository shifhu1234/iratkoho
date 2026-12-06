import io
import os
import random
import time

import httpx
import pikepdf
import pytest
from PIL import Image

BASE_URL = os.getenv("IRATKOHO_BASE_URL", "http://localhost:8080")


def _wait_for_status(client: httpx.Client, job_id: str, targets: set[str], timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    last_job = None
    while time.monotonic() < deadline:
        res = client.get(f"{BASE_URL}/api/v1/jobs/{job_id}")
        assert res.status_code == 200
        last_job = res.json()
        if last_job["status"] in targets:
            return last_job
        time.sleep(0.5)
    raise TimeoutError(f"Job {job_id} nem érte el a(z) {targets} állapotot {timeout}s alatt; utolsó: {last_job}")


def _generate_high_res_test_png(width: int = 800, height: int = 600) -> bytes:
    rng = random.Random(12345)
    img = Image.new("RGB", (width, height))
    pixels = [(rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)) for _ in range(width * height)]
    img.putdata(pixels)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.e2e
def test_journey_1_pdf_report_generation_and_optimization():
    """1. felhasználói folyamat: Markdown + sablon -> aszinkron PDF generálás & optimalizálás -> letöltés."""
    with httpx.Client(timeout=20.0) as client:
        res = client.post(
            f"{BASE_URL}/api/v1/jobs/pdf",
            json={
                "title": "E2E Heti DevOps Riport",
                "content": (
                    "## E2E Ellenőrzés\n\n"
                    "Ez a dokumentum automatizált E2E tesztből készült.\n\n"
                    "| Szolgáltatás | Állapot |\n"
                    "| --- | --- |\n"
                    "| API | OK |\n"
                    "| Worker | OK |\n"
                ),
                "content_format": "markdown",
                "template_slug": "heti-devops-riport",
                "optimization_profile": "aggressive",
            },
        )
        assert res.status_code == 202
        job_id = res.json()["id"]

        done_job = _wait_for_status(client, job_id, {"DONE", "DEAD_LETTER"})
        assert done_job["status"] == "DONE"
        assert done_job["optimized_size_bytes"] <= done_job["original_size_bytes"]

        dl = client.get(f"{BASE_URL}/api/v1/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert dl.content.startswith(b"%PDF-")

        with pikepdf.open(io.BytesIO(dl.content)) as pdf:
            assert len(pdf.pages) >= 1


@pytest.mark.e2e
def test_journey_2_image_optimization_and_watermark():
    """2. felhasználói folyamat: Nagy kép feltöltése célmérettel + kontrasztérzékeny vízjellel -> WebP letöltés."""
    raw_png = _generate_high_res_test_png(800, 600)
    assert len(raw_png) > 100 * 1024

    with httpx.Client(timeout=20.0) as client:
        res = client.post(
            f"{BASE_URL}/api/v1/jobs/image",
            files={"file": ("e2e_sample.png", raw_png, "image/png")},
            data={
                "target_size_kb": "40",
                "output_format": "webp",
                "watermark_text": "Iratkoho E2E 2026",
            },
        )
        assert res.status_code == 202
        job_id = res.json()["id"]

        done_job = _wait_for_status(client, job_id, {"DONE", "DEAD_LETTER"})
        assert done_job["status"] == "DONE"
        assert done_job["compression_ratio_pct"] > 50.0

        dl = client.get(f"{BASE_URL}/api/v1/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert dl.content[:4] == b"RIFF"
        assert dl.content[8:12] == b"WEBP"
        assert len(dl.content) <= 40 * 1024


@pytest.mark.e2e
def test_journey_3_failure_dlq_and_recovery():
    """3. felhasználói folyamat (Hiba- és helyreállítási útvonal): hiba -> retry -> DEAD_LETTER -> /retry -> DONE."""
    with httpx.Client(timeout=20.0) as client:
        res = client.post(
            f"{BASE_URL}/api/v1/jobs/pdf",
            json={
                "title": "E2E Helyreállítási Próba",
                "content": "# Helyreállítás\n\nSzimulált hiba után sikeres újrapróbálás.",
                "content_format": "markdown",
                "simulate_failure": True,
            },
        )
        assert res.status_code == 202
        job_id = res.json()["id"]

        dlq_job = _wait_for_status(client, job_id, {"DEAD_LETTER"}, timeout=30.0)
        assert dlq_job["status"] == "DEAD_LETTER"
        assert dlq_job["retry_count"] == dlq_job["max_retries"]
        event_types = [ev["event_type"] for ev in dlq_job["events"]]
        assert "JOB_CREATED" in event_types
        assert "JOB_RETRY_SCHEDULED" in event_types
        assert "JOB_DEAD_LETTER" in event_types

        retry_res = client.post(f"{BASE_URL}/api/v1/jobs/{job_id}/retry")
        assert retry_res.status_code == 200
        assert retry_res.json()["status"] == "PENDING"

        recovered_job = _wait_for_status(client, job_id, {"DONE", "DEAD_LETTER"}, timeout=30.0)
        assert recovered_job["status"] == "DONE"
        recovered_events = [ev["event_type"] for ev in recovered_job["events"]]
        assert "JOB_MANUAL_RETRY" in recovered_events
        assert "JOB_COMPLETED" in recovered_events

        dl = client.get(f"{BASE_URL}/api/v1/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert dl.content.startswith(b"%PDF-")


@pytest.mark.e2e
def test_web_ui_readiness_and_stats_through_nginx():
    """Ellenőrzi a Web UI-t, a /health/ready és /api/v1/stats végpontokat az Nginx reverse proxy-n át."""
    with httpx.Client(timeout=10.0) as client:
        ui = client.get(f"{BASE_URL}/")
        assert ui.status_code == 200
        assert "Iratkoh" in ui.text

        ready = client.get(f"{BASE_URL}/health/ready")
        assert ready.status_code == 200
        data = ready.json()
        assert data["status"] == "ready"
        assert all(c["status"] == "ok" for c in data["checks"].values())

        stats = client.get(f"{BASE_URL}/api/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["done_jobs"] >= 3
