# Iratkohó – Rendszerarchitektúra, Felhasználói Folyamatok és Technológiai Döntések

## 1. Architektúra áttekintés

Az **Iratkohó** egy aszinkron dokumentum- és képoptimalizáló feldolgozó motor. A CPU-igényes PDF-renderelést, PDF-újratömörítést és adaptív képoptimalizálást leválasztja a HTTP kérés-válasz útvonalról egy megbízható Redis-alapú várólistával és horizontálisan skálázható Worker poollal.

```mermaid
flowchart LR
    User["Felhasználó / Böngésző"] --> Nginx["Nginx Reverse Proxy\n(non-root, :8080)\nWeb UI + API Proxy"]
    Nginx --> API["FastAPI Backend\n(non-root, :8000)\nREST API + /metrics"]
    API --> PG[("PostgreSQL 16\nJobs, JobEvents,\nReportTemplates")]
    API --> Redis[("Redis 7 (AOF)\npending / processing /\ndlq / heartbeat")]
    API --> MinIO[("MinIO S3\niratkoho-uploads\niratkoho-outputs")]
    Redis -->|BLMOVE| Worker["Async Worker\n(non-root, :9101)\nPDF / Image / Batch +\nStuck-Job Reaper"]
    Worker --> PG
    Worker --> MinIO
    Worker --> Redis
    Prom["Prometheus (:9090)"] -->|scrape /metrics| API
    Prom -->|scrape /metrics| Worker
    Grafana["Grafana (:3000)\nSLI/SLO Dashboard"] --> Prom
```

---

## 2. Dokumentált felhasználói folyamatok (4 db)

### 1. folyamat: Markdown → PDF riport generálás és optimalizálás
1. A felhasználó a Web UI (`PDF Riport Generátor` fül) vagy a `POST /api/v1/jobs/pdf` API segítségével kiválaszt egy riport sablont (`szamla`, `heti-devops-riport`, `projekt-jegyzokonyv`), megadja a Markdown tartalmat és az optimalizálási profilt (`balanced` / `aggressive`).
2. A FastAPI backend validálja a kérést (Pydantic v2), elmenti a forrásfájlt a MinIO `iratkoho-uploads` bucketjébe, létrehozza a `Job` (`PENDING`) és `JobEvent` (`JOB_CREATED`) rekordokat PostgreSQL-ben, majd a job ID-t `LPUSH`-sal beteszi az `iratkoho:jobs:pending` Redis sorba (`202 Accepted`).
3. A Worker `BLMOVE` művelettel atomikusan átemeli a feladatot a `processing` listába, elindítja a Redis heartbeat-et, Markdown → Jinja2 → WeasyPrint útvonalon legenerálja a PDF-et, majd saját `pikepdf` + `Pillow` optimalizáló pipeline-nal megtisztítja a metaadatokat (`/Metadata`, felesleges `docinfo`), újramintavételezi a nagy beágyazott képeket, és objektum-stream tömörítést alkalmaz (nem-regresszív méretgaranciával).
4. A kész PDF a MinIO `iratkoho-outputs` bucketbe kerül, a státusz `DONE`-ra vált, és a felhasználó letöltheti (`GET /api/v1/jobs/{id}/download`).
- **Automatizált igazolás:** `tests/e2e/test_user_journeys.py::test_journey_1_pdf_report_generation_and_optimization`

### 2. folyamat: Adaptív képoptimalizálás célméretre és kontrasztérzékeny vízjelezés
1. A felhasználó a Web UI (`Képoptimalizáló & Vízjel` fül) drag-and-drop felületén vagy `POST /api/v1/jobs/image` hívással feltölt egy nagy felbontású képet, megad egy célméretet (pl. `40 KB`), kimeneti formátumot (`webp` / `jpeg` / `png`) és opcionális vízjel szöveget.
2. Az API ellenőrzi a fájlméretet és kiterjesztést, elmenti MinIO-ba és sorba állítja a feladatot.
3. A Worker először kiszámítja a kép jobb alsó sarkának relatív fényerejét (`0.299*R + 0.587*G + 0.114*B`), és ennek alapján automatikusan sötét vagy világos félig átlátszó vízjelet helyez el. Ezután saját bináris kereséses algoritmussal (`quality = 15..95`) és szükség esetén LANCZOS felbontás-skálázással megkeresi a legnagyobb vizuális minőséget, amely még a célméret alatt marad.
4. A megtakarítási arány és a kimenet elmentődik, majd a felhasználó letöltheti a kész képet.
- **Automatizált igazolás:** `tests/e2e/test_user_journeys.py::test_journey_2_image_optimization_and_watermark`

### 3. folyamat (Hiba- és helyreállítási útvonal): Retry, Dead-Letter Queue és kézi/automatikus helyreállítás
1. **Alkalmazásszintű hiba (`DEAD_LETTER` → `/retry` → `DONE`):** Ha egy feladat feldolgozása hibára fut (pl. `simulate_failure=True` tesztmódban vagy sérült bemenet/átmeneti hiba esetén), a Worker állapotgépe exponenciális backoff-fal újrapróbálja (max. `3` alkalommal, minden lépést `JobEvent` rekordban rögzítve). A keret kimerülésekor a job `DEAD_LETTER` állapotba és az `iratkoho:jobs:dlq` sorba kerül. A felhasználó a Web UI `Újrapróbálás` gombjával (`POST /api/v1/jobs/{id}/retry`) visszaállítja `PENDING` állapotba, mire a Worker sikeresen feldolgozza (`DONE`).
2. **Worker leállás (Stuck-Job Reaper & K8s ReplicaSet):** Ha egy Worker konténer/pod feldolgozás közben váratlanul leáll, a Redis heartbeat kulcs lejár, a többi Workerben futó **Stuck-Job Reaper** pedig észleli a `processing` listában ragadt jobot és automatikusan visszateszi a `pending` sorba. Kubernetesben a ReplicaSet 12 másodpercen belül pótolja a kiesett podot.
- **Automatizált igazolás:** `tests/e2e/test_user_journeys.py::test_journey_3_failure_dlq_and_recovery` + `docs/recovery.md`

### 4. folyamat: Feltöltött PDF közvetlen optimalizálása és PDF → Markdown konverzió
1. A felhasználó a Web UI (`PDF Optimalizáló & Markdown` fül) vagy a `POST /api/v1/jobs/pdf-optimize` illetve `POST /api/v1/jobs/pdf-to-markdown` végponton feltölt egy meglévő `.pdf` dokumentumot.
2. A FastAPI validálja a fájlméretet és kiterjesztést, elmenti MinIO-ba, létrehozza a `Job` rekordot PostgreSQL-ben és sorba állítja Redisben (`202 Accepted`).
3. A Worker optimalizálás esetén `pikepdf` + `Pillow` pipeline-nal megtisztítja és tömöríti a PDF-et, konverzió esetén `pypdf` segítségével oldalanként kinyeri a szöveget és tiszta `.md` dokumentumot ment MinIO-ba.
- **Automatizált igazolás:** `tests/e2e/test_user_journeys.py::test_journey_4_pdf_upload_optimize_and_pdf_to_markdown`

---

## 3. Technológiai döntések indoklása

| Terület | Választás | Szakmai indoklás |
| :--- | :--- | :--- |
| **API** | FastAPI + Uvicorn (Python 3.12) | Natív OpenAPI/Swagger (`/docs`), Pydantic v2 validáció, nagy teljesítményű async I/O, közös Python kódbázis a Workerrel (`services/shared/`). |
| **Perzisztencia** | PostgreSQL 16 + SQLAlchemy 2.0 + Alembic | ACID tranzakciók a `Job` állapotgéphez és `JobEvent` audit naplóhoz, verziózott séma-migrációk. |
| **Fájltárolás** | MinIO S3 (`pgsty/minio` drop-in fork) | A bináris PDF-ek és képek nem terhelik a relációs DB-t; S3-kompatibilis API felhős hordozhatósággal. A hivatalos `minio/minio` Docker Hub megszűnése miatt karbantartott `pgsty/minio` forkra váltottunk. |
| **Várólista** | Redis 7 (AOF + `BLMOVE` + TTL heartbeat) | Alacsony késleltetésű, atomikus sorátmozgatás (`pending → processing`), amely pod-crash esetén sem veszíti el az üzenetet. |
| **Reverse Proxy & UI** | `nginx-unprivileged:1.27-alpine` + Vanilla HTML/CSS/JS | Egységes belépési pont (`:8080`), non-root biztonság, nulla nehéz frontend build-lánc, környezeti változóval (`API_UPSTREAM`) K8s-kompatibilis. |
| **CI & DevSecOps** | GitHub Actions, GHCR, Gitleaks, Trivy, Syft, Cosign | Automatizált titokvédelem, lint + 20 teszt, CVE vizsgálat, SPDX SBOM és OIDC keyless aláírás minden `main` kiadásra. |
| **Deployment & GitOps** | Kubernetes (`kind`) + Helm + ArgoCD | Deklaratív környezet-elkülönítés (`dev`/`prod`), PVC perzisztencia, HPA skálázás, gyors `helm rollback` és automatikus Git drift-javítás (`selfHeal`). |
| **IaC & Config** | OpenTofu + Ansible | Tiszta rétegzés: OpenTofu kezeli a klaszter-kvótákat és `NetworkPolicy`-kat, Ansible a lokális/host bootstrapet és titokgenerálást (részletesen: `docs/iac-and-config.md`). |
| **Observability & Load** | `structlog` JSON + Prometheus + Grafana + `k6` | Korrelált JSON naplók (`correlation_id`, `job_id`), egyedi alkalmazás- és worker-metrikák, verziókezelt Grafana dashboard, reprodukálható terhelésvizsgálat. |

---

## 4. Definiált SLI / SLO mutatók és mért eredmények

Mérés forrása: `docs/evidence/observability-snapshot.txt` és `docs/evidence/k6-results.txt` (40s, 10 VU, 1245 HTTP kérés).

| # | SLI (Mért mutató) | SLO (Cél) | Mért érték | Státusz |
| :-: | :--- | :---: | :---: | :---: |
| 1 | **API Elérhetőség** (`1 - 5xx / total`) | `>= 99.5%` | **`100.00%`** (`0 / 1245` hiba) | Teljesítve |
| 2 | **Worker PDF feldolgozás p95 latencia** | `< 5.0 s` | **`0.244 s`** (API HTTP p95: `26.8 ms`) | Teljesítve |
| 3 | **Worker Job sikerességi arány** (`done / (done + dlq)`) | `>= 99.0%` | **`99.53%`** *(a 0.47% szándékos `simulate_failure` E2E teszt)* | Teljesítve |
