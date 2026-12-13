# Iratkohó – Aszinkron Dokumentum- & Képoptimalizáló Motor

[![CI & DevSecOps](https://github.com/shifhu1234/iratkoho/actions/workflows/ci.yml/badge.svg)](https://github.com/shifhu1234/iratkoho/actions/workflows/ci.yml)

**Kurzus:** Felhő és DevOps alapok gyak. (IMN244L – SZTE) – Egyéni projektmunka  
**Repository:** https://github.com/shifhu1234/iratkoho

---

## 1. Mi ez a projekt és mit tud?

Az **Iratkohó** egy egy főre méretezett, nem triviális, aszinkron háttérfeldolgozó rendszer, amely **Markdown/HTML alapú PDF riportokat generál és optimalizál**, valamint **képeket tömörít megadott célméret (KB) alá kontrasztérzékeny vízjelezéssel**, illetve **kötegelt (Batch ZIP)** feldolgozást is támogat.

### Főbb képességek és működési elv
- **PDF Riport Generátor, Közvetlen PDF Optimalizáló & PDF → Markdown Konverter:** Beépített magyar nyelvű sablonokból (`Számla`, `Heti DevOps Riport`, `Projekt Jegyzőkönyv`) + Markdownból WeasyPrint segítségével PDF-et készít, illetve közvetlenül feltöltött PDF-eket optimalizál (`pikepdf` + `Pillow` metaadat-tisztítás, képek újramintavételezése `balanced` / `aggressive` profillal, objektum-stream tömörítés) vagy `pypdf` segítségével strukturált Markdownná alakít.
- **Adaptív Képoptimalizáló & Kontrasztérzékeny Vízjelező:** A jobb alsó sarok átlagos relatív fényereje alapján automatikusan sötét vagy világos félig átlátszó vízjelet helyez el, majd saját bináris kereséses algoritmussal (`quality = 15..95`) és adaptív LANCZOS átméretezéssel a felhasználó által kért célméret (KB) alá szorítja a képet (WebP / JPEG / PNG).
- **Megbízható aszinkron feldolgozás & hibatűrés:**
  - A Web UI / FastAPI nem blokkolja a felhasználót: a bemenet **MinIO S3**-ba, a metaadat **PostgreSQL 16**-ba, a feladat ID pedig **Redis 7** várólistába kerül (`202 Accepted`).
  - A külön skálázható **Worker** `BLMOVE` művelettel veszi ki a feladatot (`pending → processing`), Redis TTL heartbeat-et tart fenn, hiba esetén exponenciális backoff-fal max. 3× újrapróbálja, kimerüléskor `DEAD_LETTER` sorba teszi (ahonnan a felületről egy kattintással `/retry`-olható).
  - Worker leállás (pod crash) esetén a **Stuck-Job Reaper** háttérszál automatikusan visszateszi a beragadt feladatokat a sorba.

---

## 2. Telepítendő programok (Előfeltételek – Windows & Linux/macOS)

A teljes rendszer **helyi környezetben, fizetős felhőszolgáltatás nélkül** reprodukálható.

| Eszköz | Mihez kell? | Windows (`winget`) | Linux (Ubuntu/Debian `apt` / hivatalos) |
| :--- | :--- | :--- | :--- |
| **Git** | Repository klónozás | `winget install Git.Git` | `sudo apt update && sudo apt install -y git` |
| **Docker + Docker Compose v2** | Teljes alkalmazás, tesztkonténer, monitoring, biztonsági szkennerek, Ansible | `winget install Docker.DockerDesktop` | [Docker Engine + Compose plugin](https://docs.docker.com/engine/install/) (`docker compose version`) |
| **kubectl** *(opcionális – K8s)* | Kubernetes klaszter kezelés | `winget install Kubernetes.kubectl` | `sudo snap install kubectl --classic` (vagy hivatalos bináris) |
| **Helm** *(opcionális – K8s)* | Deklaratív telepítés, `dev`/`prod`, rollback | `winget install Helm.Helm` | `sudo snap install helm --classic` (vagy [helm.sh](https://helm.sh/docs/intro/install/)) |
| **kind** *(opcionális – K8s)* | Lokális Kubernetes klaszter | `winget install Kubernetes.kind` | `curl -Lo ./kind https://kind.sigs.k8s.io/dl/latest/kind-linux-amd64 && chmod +x ./kind && sudo mv ./kind /usr/local/bin/kind` |
| **OpenTofu** *(opcionális – IaC)* | Infrastruktúra mint kód (`infra/opentofu/`) | `winget install OpenTofu.Tofu` | [opentofu.org/docs/intro/install](https://opentofu.org/docs/intro/install/) |

> **Megjegyzés:** A `pytest`, `ruff`, `Gitleaks`, `Trivy`, `Syft`, `Ansible` és `k6` mind **konténerizáltan futnak Dockerből**, így ezeket egyik operációs rendszeren sem szükséges külön telepíteni a host gépre! Az alkalmazás és a 20 teszt futtatásához **kizárólag Git és Docker** szükséges.

---

## 3. Gyors indítás tiszta környezetben (Docker Compose)

### Windows (PowerShell)
```powershell
# 1. Klónozás
git clone https://github.com/shifhu1234/iratkoho.git
cd iratkoho

# 2. Környezeti fájl létrehozása a sablonból (valódi titkok nélkül, .env a .gitignore-ban)
Copy-Item .env.example .env

# 3. Alkalmazás stack indítása (PostgreSQL, Redis, MinIO, API, Worker, Nginx Web UI)
docker compose up -d --build --wait

# Opcionális: Prometheus + Grafana monitoring stack indítása is
docker compose --profile monitoring up -d
```

### Linux / macOS (Bash)
```bash
# 1. Klónozás
git clone https://github.com/shifhu1234/iratkoho.git
cd iratkoho

# 2. Környezeti fájl létrehozása a sablonból (valódi titkok nélkül, .env a .gitignore-ban)
cp .env.example .env

# 3. Alkalmazás stack indítása (PostgreSQL, Redis, MinIO, API, Worker, Nginx Web UI)
docker compose up -d --build --wait

# Opcionális: Prometheus + Grafana monitoring stack indítása is
docker compose --profile monitoring up -d
```

### Elérhető felületek lokálisan
| Felület | URL | Megjegyzés |
| :--- | :--- | :--- |
| **Iratkohó Web UI** | http://localhost:8080 | Fő felhasználói felület (PDF, Kép, Batch, Job Monitor, Retry, Napló) |
| **Swagger API Docs** | http://localhost:8080/docs | Interaktív OpenAPI dokumentáció (vagy `http://localhost:8000/docs`) |
| **Health Readiness** | http://localhost:8080/health/ready | DB + Redis + MinIO valós állapotellenőrzés |
| **MinIO Console** | http://localhost:9001 | Belépés a `.env`-ben megadott `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` adatokkal |
| **Grafana Dashboard** | http://localhost:3000 | `--profile monitoring` esetén (`admin` / `.env` jelszó), *Iratkohó* dashboard előre betöltve |
| **Prometheus** | http://localhost:9090 | `--profile monitoring` esetén (`iratkoho-api` és `iratkoho-worker` targetek) |

---

## 4. Automatizált tesztek, biztonsági vizsgálat és terhelésvizsgálat

### Windows (PowerShell)
```powershell
# 1. Ruff linter + 20 pytest teszt (10 unit, 5 integrációs, 5 E2E – mind a 4 felhasználói folyamat)
.\scripts\run-tests.ps1

# 2. DevSecOps ellenőrzés lokálisan (Gitleaks + Trivy + Syft SPDX SBOM)
.\scripts\security-check.ps1

# 3. k6 terhelésvizsgálat (40s, 10 VU)
docker run --rm --network iratkoho_iratkoho-net `
  -v "${PWD}/tests/load:/scripts:ro" -e BASE_URL=http://web:8080 `
  grafana/k6:latest run /scripts/k6-load-test.js
```

### Linux / macOS (Bash – minden Dockerből fut)
```bash
# 1. Ruff linter + 20 pytest teszt (mind a 4 E2E felhasználói folyamattal)
docker build -f tests/Dockerfile.test -t iratkoho-test:local .
docker run --rm iratkoho-test:local ruff check services tests
docker run --rm --network iratkoho_iratkoho-net \
  -e IRATKOHO_BASE_URL=http://web:8080 \
  iratkoho-test:local pytest -v

# 2. DevSecOps ellenőrzés lokálisan (Gitleaks + Trivy + Syft SPDX SBOM)
docker run --rm -v "$(pwd):/repo" ghcr.io/gitleaks/gitleaks:latest detect --source /repo --redact
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:latest image --severity HIGH,CRITICAL --ignore-unfixed iratkoho-api:local
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock anchore/syft:latest docker:iratkoho-api:local -o spdx-json > /tmp/sbom-api.spdx.json

# 3. k6 terhelésvizsgálat (40s, 10 VU)
docker run --rm --network iratkoho_iratkoho-net \
  -v "$(pwd)/tests/load:/scripts:ro" -e BASE_URL=http://web:8080 \
  grafana/k6:latest run /scripts/k6-load-test.js
```

---

## 5. Kubernetes, Helm, ArgoCD (GitOps), OpenTofu & Ansible reprodukálása

```bash
# 1. Lokális Kubernetes klaszter létrehozása (Windows & Linux/macOS azonos)
kind create cluster --config infra/kind-cluster.yaml

# 2. Helm telepítés elkülönített dev és prod környezetekbe
helm upgrade --install iratkoho-dev charts/iratkoho -n iratkoho-dev --create-namespace -f charts/iratkoho/values-dev.yaml --wait
helm upgrade --install iratkoho-prod charts/iratkoho -n iratkoho-prod --create-namespace -f charts/iratkoho/values-prod.yaml --wait

# 3. ArgoCD GitOps telepítés és Application-ök aktiválása
# Windows: .\scripts\setup-argocd.ps1
# Linux/macOS:
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side --force-conflicts -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl wait --for=condition=Available deployment/argocd-server -n argocd --timeout=240s
kubectl apply -f gitops/apps/iratkoho-dev-app.yaml
kubectl apply -f gitops/apps/iratkoho-prod-app.yaml

# 4. OpenTofu IaC (monitoring namespace, ResourceQuota, LimitRange, NetworkPolicy)
cd infra/opentofu
tofu init
tofu apply -auto-approve
tofu plan -detailed-exitcode   # 0 = No changes (idempotencia)
cd ../..

# 5. Ansible konfigurációmenedzsment (Dockerből, OS-függetlenül)
docker build -f infra/ansible/Dockerfile -t iratkoho-ansible:local infra/ansible
# Windows PowerShell: docker run --rm -v "${PWD}:/repo" iratkoho-ansible:local
# Linux/macOS Bash:   docker run --rm -v "$(pwd):/repo" iratkoho-ansible:local
```

---

## 6. Leállítás és teljes takarítás (Cleanup)

Az alábbi lépések leállítják az összes futó szolgáltatást és **eltávolítanak minden projekthez tartozó konténert, volume-ot, hálózatot, lokális image-et, kind klasztert és fájlt** a gépről, a telepített programok (Docker, Git, kubectl, Helm, kind, OpenTofu) érintetlenül hagyásával.

### Windows (PowerShell)
```powershell
# 1. Docker Compose stack, volume-ok, hálózat és lokálisan buildelt image-ek törlése
docker compose --profile monitoring down -v --rmi local --remove-orphans

# 2. Segéd teszt- és Ansible-image-ek törlése (ha futottak)
docker rmi iratkoho-test:local iratkoho-ansible:local 2>$null

# 3. Lokális Kubernetes (kind) klaszter törlése (ha létre lett hozva)
kind delete cluster --name iratkoho

# 4. Klónozott projektmappa teljes eltávolítása
cd ..
Remove-Item -Recurse -Force .\iratkoho
```

### Linux / macOS (Bash)
```bash
# 1. Docker Compose stack, volume-ok, hálózat és lokálisan buildelt image-ek törlése
docker compose --profile monitoring down -v --rmi local --remove-orphans

# 2. Segéd teszt- és Ansible-image-ek törlése (ha futottak)
docker rmi iratkoho-test:local iratkoho-ansible:local 2>/dev/null || true

# 3. Lokális Kubernetes (kind) klaszter törlése (ha létre lett hozva)
kind delete cluster --name iratkoho

# 4. Klónozott projektmappa teljes eltávolítása
cd ..
rm -rf ./iratkoho
```

---

## 7. Követelmény-lefedettségi térkép (60/60 pont)

| # | Értékelési terület | Max. pont | Hol teljesül a repóban és mi a bizonyíték? |
| :-: | :--- | :-: | :--- |
| 1 | **Egy főre méretezett, érdemi rendszer & indokolt architektúra** | **5** | `services/api/`, `services/worker/processors/` (PDF/Image/Batch motorok), `frontend/`, [`docs/architecture.md`](docs/architecture.md) (Mermaid + 3 folyamat + indoklások) |
| 2 | **Reprodukálható lokális környezet & áttekinthető repo** | **5** | `docker-compose.yml`, `.env.example`, `.gitignore`, `README.md`, `tests/Dockerfile.test` |
| 3 | **Automatizált tesztek & CI** | **9** | `tests/{unit,integration,e2e}/` (20 teszt, 4 E2E felhasználói folyamat), `.github/workflows/ci.yml` (zöld futások), [`docs/evidence/pytest-report.txt`](docs/evidence/pytest-report.txt) |
| 4 | **Artifact-kezelés, biztonsági vizsgálat, SBOM & titokkezelés** | **7** | GHCR push, **Gitleaks**, **Trivy**, **Syft SPDX SBOM**, **Cosign** keyless aláírás (`.github/workflows/ci.yml`), [`docs/security-and-ci.md`](docs/security-and-ci.md), [`docs/evidence/gitleaks-report.txt`](docs/evidence/gitleaks-report.txt), [`trivy-report.txt`](docs/evidence/trivy-report.txt), `sbom-*.spdx.json` |
| 5 | **Deklaratív telepítés, környezetek, verzióváltás & rollback** | **9** | `charts/iratkoho/` (`values-dev.yaml`, `values-prod.yaml`, PVC-k, HPA, non-root), `infra/kind-cluster.yaml`, [`docs/evidence/helm-rollback.txt`](docs/evidence/helm-rollback.txt) |
| 6 | **CD / GitOps: kívánt állapot Gitben & automatizált kiadás** | **5** | `gitops/` (App-of-Apps, `dev` auto-sync + `selfHeal`, `prod` kontrollált), `.github/workflows/cd-gitops.yml`, [`docs/evidence/gitops-sync.txt`](docs/evidence/gitops-sync.txt) |
| 7 | **IaC & konfigurációmenedzsment, reprodukálhatóság** | **5** | `infra/opentofu/` (ResourceQuota, LimitRange, NetworkPolicy), `infra/ansible/` (`bootstrap` role), [`docs/iac-and-config.md`](docs/iac-and-config.md), [`opentofu-idempotency.txt`](docs/evidence/opentofu-idempotency.txt), [`ansible-idempotency.txt`](docs/evidence/ansible-idempotency.txt) |
| 8 | **Metrikák, naplózás, dashboard & SLI/SLO** | **7** | `structlog` JSON (`correlation_id`), `/metrics` (API + Worker), `monitoring/prometheus/`, `monitoring/grafana/dashboards/iratkoho-overview.json`, [`docs/evidence/observability-snapshot.txt`](docs/evidence/observability-snapshot.txt) |
| 9 | **Megbízhatósági & helyreállítási bizonyítékok** | **4** | `tests/load/k6-load-test.js`, [`docs/recovery.md`](docs/recovery.md), [`docs/evidence/k6-results.txt`](docs/evidence/k6-results.txt), [`docs/evidence/recovery-drill.txt`](docs/evidence/recovery-drill.txt) |
| 10 | **AI-támogatott munkafolyamat szakmai ellenőrzése** | **4** | [`docs/ai-usage.md`](docs/ai-usage.md) (6 elutasított + 3 elfogadott AI-javaslat konkrét technikai bizonyítékkal) |
| | **Összesen** | **60** | **Mind a 4 kötelező minimumfeltétel és mind a 10 kategória igazoltan teljesítve.** |
