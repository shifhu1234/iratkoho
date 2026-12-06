"""Initial schema and seed report templates

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_HTML_WRAPPER = """<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="UTF-8" />
  <title>{{ title }}</title>
  <style>
    @page { size: A4; margin: 20mm 18mm; }
    body { font-family: DejaVu Sans, Arial, sans-serif; color: #1f2937; font-size: 10.5pt; line-height: 1.55; }
    header { border-bottom: 2px solid {{ accent }}; padding-bottom: 10px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: baseline; }
    header h1 { margin: 0; font-size: 18pt; color: {{ accent }}; }
    header .meta { font-size: 9pt; color: #6b7280; }
    h2 { color: {{ accent }}; border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; margin-top: 18px; }
    table { width: 100%; border-collapse: collapse; margin: 12px 0; }
    th, td { border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; }
    th { background-color: #f3f4f6; font-weight: 600; }
    code { background: #f3f4f6; padding: 2px 4px; border-radius: 3px; font-size: 9.5pt; }
    pre { background: #111827; color: #f9fafb; padding: 10px; border-radius: 6px; overflow-x: auto; }
    footer { margin-top: 28px; border-top: 1px solid #e5e7eb; padding-top: 8px; font-size: 8.5pt; color: #6b7280; text-align: right; }
  </style>
</head>
<body>
  <header>
    <h1>{{ title }}</h1>
    <span class="meta">Iratkohó &bull; {{ generated_at }}</span>
  </header>
  <main>{{ body | safe }}</main>
  <footer>Generálta: Iratkohó Dokumentum- és Riportmotor</footer>
</body>
</html>
"""


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("job_type", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("output_filename", sa.String(length=255), nullable=True),
        sa.Column("content_type", sa.String(length=120), nullable=True),
        sa.Column("input_bucket", sa.String(length=120), nullable=False),
        sa.Column("input_key", sa.String(length=512), nullable=False),
        sa.Column("output_bucket", sa.String(length=120), nullable=True),
        sa.Column("output_key", sa.String(length=512), nullable=True),
        sa.Column("original_size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("optimized_size_bytes", sa.Integer(), nullable=True),
        sa.Column("compression_ratio_pct", sa.Float(), nullable=True),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("simulate_failure", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("worker_id", sa.String(length=120), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_jobs_job_type", "jobs", ["job_type"])
    op.create_index("ix_jobs_status", "jobs", ["status"])
    op.create_index("ix_jobs_correlation_id", "jobs", ["correlation_id"])
    op.create_index("ix_jobs_created_at", "jobs", ["created_at"])

    op.create_table(
        "job_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("status_from", sa.String(length=20), nullable=True),
        sa.Column("status_to", sa.String(length=20), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_events_job_id", "job_events", ["job_id"])

    report_templates_table = op.create_table(
        "report_templates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(length=80), nullable=False, unique=True),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False),
        sa.Column("default_markdown", sa.Text(), nullable=False),
        sa.Column("html_wrapper", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_templates_slug", "report_templates", ["slug"], unique=True)

    now = datetime.now(timezone.utc)
    op.bulk_insert(
        report_templates_table,
        [
            {
                "slug": "szamla",
                "name": "Számla / Teljesítési Összesítő",
                "description": "Áttekinthető magyar nyelvű tételes számla- és teljesítési riport sablon.",
                "category": "finance",
                "default_markdown": (
                    "## Számla adatok\n\n"
                    "- **Kiállító:** Iratkohó Kft.\n"
                    "- **Vevő:** Minta Ügyfél Zrt.\n"
                    "- **Teljesítés dátuma:** 2026. december 6.\n\n"
                    "## Tételek\n\n"
                    "| Megnevezés | Mennyiség | Egységár (Ft) | Összesen (Ft) |\n"
                    "| --- | ---: | ---: | ---: |\n"
                    "| DevOps automatizálási tanácsadás | 10 óra | 25 000 | 250 000 |\n"
                    "| CI/CD és GitOps bevezetés | 1 csomag | 180 000 | 180 000 |\n\n"
                    "**Fizetendő végösszeg:** 430 000 Ft\n"
                ),
                "html_wrapper": DEFAULT_HTML_WRAPPER.replace("{{ accent }}", "#1d4ed8"),
                "created_at": now,
                "updated_at": now,
            },
            {
                "slug": "heti-devops-riport",
                "name": "Heti DevOps & SRE Riport",
                "description": "SLI/SLO mutatók, kiadások és incidensek heti összefoglaló sablonja.",
                "category": "operations",
                "default_markdown": (
                    "## Heti Összefoglaló\n\n"
                    "A héten minden tervezett kiadás sikeresen, leállás nélkül zajlott le.\n\n"
                    "## SLI / SLO Állapot\n\n"
                    "| Mutató | Cél (SLO) | Mért (SLI) | Státusz |\n"
                    "| --- | :---: | :---: | :---: |\n"
                    "| API elérhetőség | >= 99.5% | 99.92% | OK |\n"
                    "| PDF feldolgozás p95 | < 5.0s | 1.84s | OK |\n"
                    "| Job sikerességi arány | >= 99.0% | 99.60% | OK |\n\n"
                    "## Főbb események\n\n"
                    "- Automatikus worker skálázás (HPA) ellenőrizve.\n"
                    "- Trivy és Gitleaks biztonsági vizsgálat zöld.\n"
                ),
                "html_wrapper": DEFAULT_HTML_WRAPPER.replace("{{ accent }}", "#0f766e"),
                "created_at": now,
                "updated_at": now,
            },
            {
                "slug": "projekt-jegyzokonyv",
                "name": "Projekt Jegyzőkönyv",
                "description": "Döntések, feladatok és felelősök dokumentálására szolgáló jegyzőkönyv sablon.",
                "category": "project",
                "default_markdown": (
                    "## Találkozó adatai\n\n"
                    "- **Projekt:** Iratkohó\n"
                    "- **Téma:** Architektúra és kiadási terv egyeztetés\n\n"
                    "## Meghozott döntések\n\n"
                    "1. Aszinkron feldolgozás Redis megbízható sorral és Stuck-Job Reaperrel.\n"
                    "2. Deklaratív Kubernetes telepítés Helm charttal és ArgoCD GitOps-szal.\n\n"
                    "## Következő lépések\n\n"
                    "| Feladat | Határidő | Állapot |\n"
                    "| --- | :---: | :---: |\n"
                    "| Worker feldolgozó motor | 2026-12-08 | Folyamatban |\n"
                    "| E2E tesztkészlet + CI | 2026-12-10 | Tervezett |\n"
                ),
                "html_wrapper": DEFAULT_HTML_WRAPPER.replace("{{ accent }}", "#7c3aed"),
                "created_at": now,
                "updated_at": now,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_report_templates_slug", table_name="report_templates")
    op.drop_table("report_templates")
    op.drop_index("ix_job_events_job_id", table_name="job_events")
    op.drop_table("job_events")
    op.drop_index("ix_jobs_created_at", table_name="jobs")
    op.drop_index("ix_jobs_correlation_id", table_name="jobs")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_index("ix_jobs_job_type", table_name="jobs")
    op.drop_table("jobs")
