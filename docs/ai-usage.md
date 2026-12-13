# AI-támogatott Munkafolyamat és Kritikus Szakmai Ellenőrzés

## 1. Használt AI-eszköz és munkamódszer

A projekt fejlesztése és DevOps automatizálása során **Google Antigravity (Gemini)** AI-asszisztenst alkalmaztam kódszerkesztéshez, konfiguráció-generáláshoz és dokumentáció-előkészítéshez. Minden generált kódot, Dockerfile-t, CI/CD pipeline-t és infrastruktúra-konfigurációt **valós futtatással, tesztekkel, linterrel és biztonsági szkennerekkel ellenőriztem**. Az alábbiakban dokumentálom mind az **elutasított**, mind az **elfogadott** AI-javaslatokat, konkrét technikai bizonyítékokkal alátámasztva.

## 2. Biztonsági és adatvédelmi megfelelés

- **Valódi titkok kizárása:** Semmilyen valódi jelszó, API-kulcs, privát kulcs vagy GitHub Personal Access Token nem került átadásra AI-eszköznek, és nem került a Git repository-ba.
- **Ellenőrzés:** A teljes Git-előzményt a **Gitleaks** mind lokálisan (`docs/evidence/gitleaks-report.txt`), mind minden GitHub Actions futáson (`secret-scan` job) ellenőrzi (`no leaks found`).

## 3. Elutasított és felülbírált AI-javaslatok (konkrét bizonyítékkal)

| # | Elutasított AI-javaslat | Elvégzett ellenőrzés és bizonyíték | Döntés (Elutasítva) és bevezetett megoldás |
| :-: | :--- | :--- | :--- |
| 1 | `docker-compose.yml`-ben hivatalos `minio/minio` és `minio/mc` Docker Hub image-ek használata | `docker compose up -d --wait` futtatása tiszta környezetben → `pull access denied` hiba (a MinIO megszüntette a publikus Docker Hub community image-eket) | **Elutasítva.** Igazolt drop-in community forkra (`pgsty/minio`, `pgsty/mc`) és `curl /minio/health/live` healthcheckre váltottunk (`docker-compose.yml`, `charts/iratkoho/values.yaml`). |
| 2 | PDF optimalizálóban (`pdf_engine.py`) `pikepdf.open_metadata()` hívás az XMP metaadatok felülírására | Élő PDF job futtatása és előtte/utána fájlméret mérése → a kis szöveges PDF mérete **nőtt** (`13235 B → 14053 B`, `-6.18%`), mert új XMP XML packetet ágyazott be | **Elutasítva.** Átálltunk `del pdf.Root["/Metadata"]` törlésre és nem-regresszív méretgaranciára (`>= 0%`), majd unit (`test_optimize_pdf_cleans_metadata_and_preserves_validity`) és E2E teszttel igazoltuk (`docs/evidence/pytest-report.txt`). |
| 3 | Host Windows Python 3.14 `.venv` alapú `pytest` futtatás és top-level `weasyprint` import | `scripts/run-tests.ps1` futtatása → `pikepdf`, `Pillow`, `pydantic-core` natív wheel hiányzott Python 3.14-re, a top-level `weasyprint` import pedig GTK/Pango függőséget kért unit teszteknél | **Elutasítva.** Reprodukálható Python 3.12 Docker tesztkonténerre (`tests/Dockerfile.test`) és lazy `weasyprint` importra váltottunk; a `ruff` által talált 8 `I001` import-hibát javítottuk (`20 passed`). |
| 4 | `.github/workflows/ci.yml`-ben `aquasecurity/trivy-action@0.30.0` action használata | Valós GitHub Actions futtatás → `Unable to resolve action aquasecurity/trivy-action@0.30.0` pipeline-hiba | **Elutasítva.** Hivatalos `aquasec/trivy:latest` konténer CLI közvetlen futtatására váltottunk, amellyel a teljes CI/DevSecOps mátrix zöldre futott. |
| 5 | PowerShell 5.1 biztonsági scriptben `>` redirect + `$ErrorActionPreference = "Stop"` | `scripts/security-check.ps1` futtatása Windows PowerShell 5.1-en → a `docker run` image-pull stderr üzenete megszakította a futást, a `>` redirect pedig UTF-16 BOM-ot írt volna az SPDX JSON-ba | **Elutasítva.** `$ErrorActionPreference = "Continue"` + `$LASTEXITCODE` ellenőrzésre és Syft konténer-mountos tiszta UTF-8 kiírásra váltottunk (`docs/evidence/sbom-*.spdx.json`). |
| 6 | `.gitignore`-ban globális `*secret*.yaml` szabály kivétel nélkül | `git status --ignored --short` + tiszta klón audit → a `*secret*.yaml` minta véletlenül kizárta a Gitből a valódi titkot nem tartalmazó Helm sablont (`charts/iratkoho/templates/secret.yaml`), így tiszta klónból a `helm install` / ArgoCD sync `CreateContainerConfigError` hibára futott volna | **Elutasítva / korrigálva.** Felvettük a `!charts/iratkoho/templates/secret.yaml` kivételt a `.gitignore`-ba, commitoltuk a sablont, és `helm lint` + Gitleaks ellenőrzéssel igazoltuk a tiszta reprodukálhatóságot és a titokmentességet. |

## 4. Elfogadott AI-javaslatok (ellenőrzéssel igazolva)

| # | Elfogadott AI-javaslat | Elvégzett ellenőrzés és bizonyíték | Indoklás |
| :-: | :--- | :--- | :--- |
| 1 | Aszinkron `BLMOVE` Redis sor + TTL heartbeat + Stuck-Job Reaper + 3× exponenciális backoff DLQ állapotgép (`services/worker/state_machine.py`) | 3 dedikált unit teszt (`tests/unit/test_state_machine.py`), E2E DLQ→`/retry`→`DONE` teszt (`tests/e2e/test_user_journeys.py`), valamint K8s pod-crash próba (`docs/evidence/recovery-drill.txt` – 12s helyreállítás, 0 adatvesztés) | Valódi megbízhatóságot és hibatűrést biztosít pod-leállás vagy hibás bemenet esetén is. |
| 2 | Multi-stage non-root Dockerfiles (`USER 10001:10001` és `nginx-unprivileged:1.27-alpine`) + K8s `allowPrivilegeEscalation: false`, `drop: ["ALL"]` | `docker compose up -d --wait`, Trivy scan (`docs/evidence/trivy-report.txt`), Helm `dev`/`prod` telepítés (`docs/evidence/helm-rollback.txt`) | Csökkenti a támadási felületet és megfelel a DevSecOps minimumkövetelményeknek. |
| 3 | Háromrétegű IaC/Config/GitOps szétválasztás (OpenTofu klaszter-governance + Ansible konténerizált bootstrap + Helm/ArgoCD alkalmazás-életciklus) | `tofu plan -detailed-exitcode` (`0 = No changes`, `docs/evidence/opentofu-idempotency.txt`), Ansible 2. futás (`changed=0`, `docs/evidence/ansible-idempotency.txt`), ArgoCD drift self-heal (`docs/evidence/gitops-sync.txt`) | Elkerüli az eszközök közötti felelősségi átfedést és garantálja az idempotens reprodukálhatóságot. |
