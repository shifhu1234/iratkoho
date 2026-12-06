# AI-támogatott Munkafolyamat és Kritikus Szakmai Ellenőrzés

## 1. Használt AI-eszköz és munkamódszer

A projekt fejlesztése és DevOps automatizálása során **Google Antigravity (Gemini)** AI-asszisztenst alkalmaztam kódszerkesztéshez, konfiguráció-generáláshoz és dokumentáció-előkészítéshez. Minden generált kódot, Dockerfile-t, CI/CD pipeline-t és infrastruktúra-konfigurációt **valós futtatással, tesztekkel, linterrel és biztonsági szkennerekkel ellenőriztem**, és több esetben is konkrét hibákat tártunk fel és javítottunk.

## 2. Biztonsági és adatvédelmi megfelelés

- **Valódi titkok kizárása:** Semmilyen valódi jelszó, API-kulcs, privát kulcs vagy GitHub Personal Access Token nem került átadásra AI-eszköznek, és nem került a Git repository-ba.
- **Ellenőrzés:** A teljes Git-előzményt a **Gitleaks** mind lokálisan (`docs/evidence/gitleaks-report.txt`), mind minden GitHub Actions futáson (`secret-scan` job) ellenőrzi (`no leaks found`).

## 3. Konkrét szakmai ellenőrzési és javítási esetek

| # | AI-javaslat / kiinduló állapot | Elvégzett ellenőrzés | Feltárt hiba és elfogadott javítás |
| :-: | :--- | :--- | :--- |
| 1 | `docker-compose.yml` kezdetben hivatalos `minio/minio` és `minio/mc` Docker Hub image-ekre hivatkozott | `docker compose up -d --wait` futtatása tiszta környezetben | `pull access denied` hiba történt, mert a MinIO megszüntette a publikus Docker Hub community image-eit. Utánajárás után igazolt drop-in community forkra (`pgsty/minio`, `pgsty/mc`) és `curl /minio/health/live` healthcheckre váltottunk. |
| 2 | PDF optimalizáló (`pdf_engine.py`) `pikepdf.open_metadata()` hívással írta felül az XMP mezőket | Élő PDF job futtatása és előtte/utána fájlméret mérése | A kis szöveges PDF mérete **nőtt** (`13235 B → 14053 B`, `-6.18%`), mert `open_metadata()` új XMP XML packetet ágyazott be. Kijavítottuk `del pdf.Root["/Metadata"]` törlésre és nem-regresszív méretgaranciára (`>= 0%`), majd unit és E2E teszttel igazoltuk. |
| 3 | Lokális `.venv` alapú `pytest` futtatás Windows host Python 3.14-en | `scripts/run-tests.ps1` futtatása | A `pikepdf`, `Pillow` és `pydantic-core` natív wheeljei nem álltak rendelkezésre Python 3.14-re, és a `weasyprint` top-level importja GTK/Pango függőséget kért unit teszteknél. Átálltunk reprodukálható Python 3.12 Docker tesztkonténerre (`tests/Dockerfile.test`) és lazy `weasyprint` importra; a `ruff` által talált 8 `I001` import-hibát javítottuk (`17 passed`). |
| 4 | `.github/workflows/ci.yml` kezdetben `aquasecurity/trivy-action@0.30.0` actionre hivatkozott | Valós GitHub Actions futtatás | A runner `Unable to resolve action aquasecurity/trivy-action@0.30.0` hibával elbukott. Átállítottuk a hivatalos `aquasec/trivy:latest` konténer CLI közvetlen futtatására, amellyel a teljes CI/DevSecOps mátrix zöldre futott. |
| 5 | PowerShell 5.1 biztonsági script `>` kimenet-átirányítással és `$ErrorActionPreference = "Stop"` beállítással | `scripts/security-check.ps1` futtatása Windows PowerShell 5.1-en | A `docker run` image-letöltési stderr üzenete megszakította a futást, a `>` redirect pedig UTF-16 BOM-ot írhatott volna az SPDX JSON-ba. Javítottuk `$ErrorActionPreference = "Continue"` + `$LASTEXITCODE` ellenőrzésre és Syft konténer-mountos UTF-8 kiírásra. |
